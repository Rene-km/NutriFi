import json
import logging
import os
import re
from typing import Any

import requests
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Path
from fastapi.middleware.cors import CORSMiddleware
from openai import OpenAI, OpenAIError
from pydantic import BaseModel, Field, ValidationError
from pydantic_core import from_json
from supabase import Client, create_client

from response import MealPlanResponse, RecipeInformation, RecipeResult
from security import (
    AuthUser,
    RateLimiter,
    ip_rate_limit,
    make_auth_dependency,
    user_rate_limit,
)

load_dotenv()

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger("nutrifi")

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

api_key = os.getenv("API_KEY")
# Optional: only needed for /exercises/{id}. Kept server-side so it never ships in the app.
rapidapi_key = os.getenv("RAPIDAPI_KEY")
supabase_url = os.getenv("SUPABASE_URL")
supabase_key = os.getenv("SUPABASE_KEY")

if not api_key:
    raise ValueError("API_KEY is not set")
if not supabase_url:
    raise ValueError("SUPABASE_URL is not set")
if not supabase_key:
    raise ValueError("SUPABASE_KEY is not set")


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        raise ValueError(f"{name} must be an integer")


# Comma-separated list of browser origins allowed to call the API (the Expo web
# build). Native iOS/Android apps are not subject to CORS.
ALLOWED_ORIGINS = [
    o.strip()
    for o in os.getenv(
        "CORS_ALLOWED_ORIGINS", "http://localhost:8081,http://localhost:19006"
    ).split(",")
    if o.strip()
]
if "*" in ALLOWED_ORIGINS:
    raise ValueError("CORS_ALLOWED_ORIGINS must list explicit origins, not '*'")

HTTP_TIMEOUT_SECONDS = _int_env("UPSTREAM_TIMEOUT_SECONDS", 10)
OPENAI_TIMEOUT_SECONDS = _int_env("OPENAI_TIMEOUT_SECONDS", 60)

client = OpenAI(timeout=OPENAI_TIMEOUT_SECONDS, max_retries=1)
supabase: Client = create_client(supabase_url, supabase_key)

# ---------------------------------------------------------------------------
# Auth + rate limiting
# ---------------------------------------------------------------------------

get_current_user = make_auth_dependency(supabase)

# Coarse per-IP limit that also covers unauthenticated/invalid-token traffic.
ip_limiter = RateLimiter(_int_env("RATE_LIMIT_IP_PER_MINUTE", 120), 60, name="ip")
# Per-user limits; meal plans call OpenAI and many Spoonacular endpoints, so they
# are much tighter than ordinary recipe lookups.
recipe_limiter = RateLimiter(
    _int_env("RATE_LIMIT_RECIPES_PER_MINUTE", 60), 60, name="recipes"
)
meal_plan_limiter = RateLimiter(
    _int_env("RATE_LIMIT_MEAL_PLAN_PER_HOUR", 10), 3600, name="mealplan"
)
exercise_limiter = RateLimiter(
    _int_env("RATE_LIMIT_EXERCISES_PER_MINUTE", 60), 60, name="exercises"
)

require_ip_limit = ip_rate_limit(ip_limiter)
require_recipe_user = user_rate_limit(recipe_limiter, get_current_user)
require_meal_plan_user = user_rate_limit(meal_plan_limiter, get_current_user)
require_exercise_user = user_rate_limit(exercise_limiter, get_current_user)

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    # Auth uses the Authorization header, not cookies, so credentials stay off.
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)

# ---------------------------------------------------------------------------
# Spoonacular helpers
# ---------------------------------------------------------------------------

SPOONACULAR_BASE = "https://api.spoonacular.com"


def _spoonacular_get(path: str, params: dict[str, Any] | None = None) -> requests.Response:
    """GET from Spoonacular, translating failures into HTTP errors.

    Exceptions from ``requests`` embed the full URL (including ``apiKey``), so they
    are never logged or returned verbatim.
    """
    try:
        response = requests.get(
            f"{SPOONACULAR_BASE}{path}",
            params={**(params or {}), "apiKey": api_key},
            timeout=HTTP_TIMEOUT_SECONDS,
        )
    except requests.Timeout:
        logger.warning("Spoonacular request timed out: %s", path)
        raise HTTPException(status_code=504, detail="Recipe provider timed out")
    except requests.RequestException as exc:
        logger.error("Spoonacular request failed: %s (%s)", path, type(exc).__name__)
        raise HTTPException(status_code=502, detail="Recipe provider unavailable")

    if response.status_code == 404:
        raise HTTPException(status_code=404, detail="Recipe not found")
    if response.status_code in (402, 429):
        logger.error("Spoonacular quota/rate limit hit (%s)", response.status_code)
        raise HTTPException(status_code=503, detail="Recipe provider is at capacity")
    if not response.ok:
        logger.error("Spoonacular returned %s for %s", response.status_code, path)
        raise HTTPException(status_code=502, detail="Recipe provider error")
    return response


def spoonacular_complex_search(query: str, number: int = 10) -> list[dict[str, Any]]:
    """Shared Spoonacular complexSearch — used by the HTTP route and meal-plan enrichment."""
    response = _spoonacular_get(
        "/recipes/complexSearch", {"query": query, "number": number}
    )
    try:
        items = response.json().get("results", [])
    except (ValueError, AttributeError):
        logger.error("Spoonacular search returned malformed JSON")
        raise HTTPException(status_code=502, detail="Recipe provider returned bad data")
    return items if isinstance(items, list) else []


def get_recipe_information(recipe_id: str | int) -> dict[str, Any]:
    """Shared recipe information JSON — used by the HTTP route and meal-plan enrichment."""
    key = str(recipe_id)

    # 1. Try the DB cache. A cache failure must never take the endpoint down.
    try:
        cached = (
            supabase.table("recipe_data")
            .select("data")
            .eq("recipe_id", key)
            .limit(1)
            .execute()
        )
        if cached.data:
            return cached.data[0]["data"]
    except Exception:
        logger.exception("Recipe cache read failed for %s", key)

    # 2. Fetch from Spoonacular.
    response = _spoonacular_get(f"/recipes/{key}/information")
    try:
        # Spoonacular occasionally emits bare NaN, which is not valid JSON.
        data = json.loads(re.sub(r"\bNaN\b", "null", response.text))
    except ValueError:
        logger.error("Spoonacular recipe %s returned malformed JSON", key)
        raise HTTPException(status_code=502, detail="Recipe provider returned bad data")

    try:
        supabase.table("recipe_data").upsert({"recipe_id": key, "data": data}).execute()
    except Exception:
        logger.exception("Recipe cache write failed for %s", key)

    return data


def _parse_recipe(data: dict[str, Any]) -> RecipeInformation:
    try:
        return RecipeInformation.model_validate(data)
    except ValidationError:
        logger.exception("Recipe data did not match the expected schema")
        raise HTTPException(status_code=502, detail="Recipe provider returned bad data")


def update_meal_plan(meal_plan: MealPlanResponse) -> None:
    meals_by_type: dict[str, list] = {}
    for day in meal_plan.days:
        for meal in day.meals:
            meals_by_type.setdefault(meal.mealType, []).append(meal)

    for meal_type, meals in meals_by_type.items():
        query = meals[0].searchQuery
        results = spoonacular_complex_search(query, number=len(meals))
        for meal, result in zip(meals, results):
            meal.recipe = _parse_recipe(get_recipe_information(result["id"]))


# ---------------------------------------------------------------------------
# ExerciseDB (RapidAPI) helper
# ---------------------------------------------------------------------------

EXERCISEDB_HOST = "edb-with-videos-and-images-by-ascendapi.p.rapidapi.com"
_exercise_cache: dict[str, dict[str, Any]] = {}
_EXERCISE_CACHE_MAX = 256


def get_exercise_details(exercise_id: str) -> dict[str, Any]:
    """Fetch exercise details from ExerciseDB. Responses are static, so cache them."""
    cached = _exercise_cache.get(exercise_id)
    if cached is not None:
        return cached

    if not rapidapi_key:
        raise HTTPException(status_code=503, detail="Exercise details are not configured")

    try:
        response = requests.get(
            f"https://{EXERCISEDB_HOST}/api/v1/exercises/{exercise_id}",
            headers={"x-rapidapi-key": rapidapi_key, "x-rapidapi-host": EXERCISEDB_HOST},
            timeout=HTTP_TIMEOUT_SECONDS,
        )
    except requests.Timeout:
        logger.warning("ExerciseDB request timed out")
        raise HTTPException(status_code=504, detail="Exercise provider timed out")
    except requests.RequestException as exc:
        logger.error("ExerciseDB request failed (%s)", type(exc).__name__)
        raise HTTPException(status_code=502, detail="Exercise provider unavailable")

    if response.status_code == 404:
        raise HTTPException(status_code=404, detail="Exercise not found")
    if response.status_code in (402, 403, 429):
        logger.error("ExerciseDB quota/auth problem (%s)", response.status_code)
        raise HTTPException(status_code=503, detail="Exercise provider is at capacity")
    if not response.ok:
        logger.error("ExerciseDB returned %s", response.status_code)
        raise HTTPException(status_code=502, detail="Exercise provider error")

    try:
        data = response.json()
    except ValueError:
        logger.error("ExerciseDB returned malformed JSON")
        raise HTTPException(status_code=502, detail="Exercise provider returned bad data")
    if not isinstance(data, dict):
        raise HTTPException(status_code=502, detail="Exercise provider returned bad data")

    if len(_exercise_cache) >= _EXERCISE_CACHE_MAX:
        _exercise_cache.clear()
    _exercise_cache[exercise_id] = data
    return data


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


class RecipeQuery(BaseModel):
    query: str = Field(min_length=1, max_length=100)


class MealPlanRequest(BaseModel):
    goal: str = Field(min_length=1, max_length=200)
    # The app sends these as strings ("3"); pydantic coerces numeric strings.
    days: int = Field(ge=1, le=7)
    mealsPerDay: int = Field(ge=1, le=5)
    anythingElse: str | None = Field(default=None, max_length=500)


@app.get("/")
def read_root():
    return {"Hello": "World"}


@app.post(
    "/recipes/search",
    dependencies=[Depends(require_ip_limit)],
)
def search_recipe(
    query: RecipeQuery, user: AuthUser = Depends(require_recipe_user)
) -> list[RecipeResult]:
    results = spoonacular_complex_search(query.query, number=10)
    try:
        return [RecipeResult.model_validate(i) for i in results]
    except ValidationError:
        logger.exception("Search results did not match the expected schema")
        raise HTTPException(status_code=502, detail="Recipe provider returned bad data")


@app.get(
    "/recipes/{recipe_id}/information",
    dependencies=[Depends(require_ip_limit)],
)
def get_recipe(
    recipe_id: str = Path(pattern=r"^\d{1,12}$"),
    user: AuthUser = Depends(require_recipe_user),
) -> RecipeInformation:
    return _parse_recipe(get_recipe_information(recipe_id))


@app.get(
    "/exercises/{exercise_id}",
    dependencies=[Depends(require_ip_limit)],
)
def get_exercise(
    exercise_id: str = Path(pattern=r"^[A-Za-z0-9_]{1,40}$"),
    user: AuthUser = Depends(require_exercise_user),
) -> dict[str, Any]:
    return get_exercise_details(exercise_id)


def build_meal_plan_prompt(req: MealPlanRequest) -> str:
    return f"""
Generate a meal plan as strict JSON only.


Important:
- The searchQuery must be easy for Spoonacular to match.
- Use short, broad, common recipe search terms.
- searchQuery should usually be 2 to 4 words.
- Prefer common dish names over descriptive phrases.
- Do not include long ingredient lists.
- Do not include brand names.
- Do not include extra adjectives unless needed.
- Do not include cooking instructions.
- Do not include recipe ids, URLs, or nutrition facts.
- Keep meals realistic and varied.
- Make the summary easy to read and understand.
Search query rules:
- Day 1's searchQuery for each meal type will be used to search for ALL days of that meal type.
- So day 1's searchQuery MUST be broad enough to return {req.days} varied results.
- Day 2+ searchQuery fields are still required in the JSON but are ignored for search — keep them descriptive for display only.
- Day 1 query examples for a high protein goal: "high protein breakfast", "chicken lunch", "beef dinner"
- Day 1 query examples for a vegan goal: "vegan breakfast", "vegan lunch", "vegan dinner"
- Day 1 query examples for weight loss: "low calorie breakfast", "light lunch", "lean dinner"
- Always factor in the user's goal when writing day 1's searchQuery.
- The summary should be easy to read and understand.
- The summary should be descriptive of the meal plan.

Bad searchQuery examples:
- high protein greek yogurt berry bowl with chia seeds
- quick healthy chicken stir fry with brown rice and broccoli
- easy low calorie roasted salmon with quinoa and vegetables

Return this exact JSON shape:
{{
  "summary": "short summary",
  "days": [
    {{
      "day": 1,
      "meals": [
        {{
          "mealType": "breakfast",
          "searchQuery": "oatmeal",
          "reason": "Simple filling breakfast."
        }},
        {{
          "mealType": "lunch",
          "searchQuery": "lentil salad",
          "reason": "Balanced lunch with protein and fiber."
        }},
        {{
          "mealType": "dinner",
          "searchQuery": "tofu stir fry",
          "reason": "Quick dinner that fits the plan."
        }}
      ]
    }}
  ]
}}

User request:
- Goal: {req.goal}
- Days: {req.days}
- Meals per day: {req.mealsPerDay}
- Extra notes: {req.anythingElse or "none"}
"""


@app.post(
    "/mealPlan",
    dependencies=[Depends(require_ip_limit)],
)
def get_meal_plan(
    req: MealPlanRequest, user: AuthUser = Depends(require_meal_plan_user)
) -> MealPlanResponse:
    try:
        plan = client.responses.create(
            model="gpt-5-mini",
            input=build_meal_plan_prompt(req),
        )
    except OpenAIError as exc:
        logger.error("OpenAI request failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="Meal plan generator unavailable")

    if getattr(plan, "status", "completed") != "completed":
        logger.error("OpenAI response was not completed: %s", plan.status)
        raise HTTPException(
            status_code=502, detail="Meal plan generator returned an incomplete result"
        )

    try:
        meal_plan = MealPlanResponse.model_validate(from_json(plan.output_text))
    except (ValueError, ValidationError):
        logger.exception("Could not parse the generated meal plan")
        raise HTTPException(
            status_code=502, detail="Meal plan generator returned an invalid result"
        )
    if not meal_plan.days:
        raise HTTPException(
            status_code=502, detail="Meal plan generator returned an empty plan"
        )

    update_meal_plan(meal_plan)
    return meal_plan
