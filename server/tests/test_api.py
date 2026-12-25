import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
import requests
from openai import APIConnectionError

import main
from conftest import AUTH

PLAN_BODY = {"goal": "high protein", "days": "2", "mealsPerDay": "3", "anythingElse": None}


def upstream(status=200, payload=None, text=None):
    resp = MagicMock(status_code=status, ok=status < 400)
    resp.json.return_value = payload
    resp.text = text if text is not None else json.dumps(payload)
    return resp


def completed(output: dict | str, status="completed"):
    text = output if isinstance(output, str) else json.dumps(output)
    return SimpleNamespace(status=status, output_text=text)


# --- auth -------------------------------------------------------------------


def test_health_check_is_public(client):
    assert client.get("/").status_code == 200


@pytest.mark.parametrize(
    "method,path",
    [("post", "/recipes/search"), ("get", "/recipes/1/information"), ("post", "/mealPlan")],
)
def test_protected_routes_require_token(client, method, path):
    r = client.request(method.upper(), path, json={"query": "x"} if method == "post" else None)
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"


def test_invalid_token_rejected(client):
    r = client.post(
        "/recipes/search", json={"query": "x"}, headers={"Authorization": "Bearer nope"}
    )
    assert r.status_code == 401


def test_auth_outage_is_503_not_401(client, monkeypatch):
    def boom(_token):
        raise RuntimeError("connection refused")

    monkeypatch.setattr(main.supabase.auth, "get_user", boom)
    r = client.post("/recipes/search", json={"query": "x"}, headers=AUTH)
    assert r.status_code == 503


# --- recipe search ----------------------------------------------------------


def test_search_returns_results(client):
    payload = {"results": [{"id": 1, "title": "Soup", "image": None, "imageType": "jpg"}]}
    with patch("main.requests.get", return_value=upstream(payload=payload)) as get:
        r = client.post("/recipes/search", json={"query": "soup"}, headers=AUTH)
    assert r.status_code == 200
    assert r.json()[0]["title"] == "Soup"
    assert get.call_args.kwargs["timeout"] == main.HTTP_TIMEOUT_SECONDS


@pytest.mark.parametrize("body", [{"query": ""}, {"query": "x" * 101}, {}])
def test_search_validates_input(client, body):
    assert client.post("/recipes/search", json=body, headers=AUTH).status_code == 422


@pytest.mark.parametrize(
    "exc,expected",
    [(requests.Timeout("slow"), 504), (requests.ConnectionError("down"), 502)],
)
def test_search_maps_network_errors(client, exc, expected):
    with patch("main.requests.get", side_effect=exc):
        r = client.post("/recipes/search", json={"query": "x"}, headers=AUTH)
    assert r.status_code == expected


def test_errors_never_leak_the_api_key(client):
    leak = requests.ConnectionError("GET https://api.spoonacular.com/?apiKey=test-spoonacular-key")
    with patch("main.requests.get", side_effect=leak):
        r = client.post("/recipes/search", json={"query": "x"}, headers=AUTH)
    assert "test-spoonacular-key" not in r.text


@pytest.mark.parametrize("status,expected", [(402, 503), (429, 503), (500, 502)])
def test_search_maps_provider_status(client, status, expected):
    with patch("main.requests.get", return_value=upstream(status=status)):
        r = client.post("/recipes/search", json={"query": "x"}, headers=AUTH)
    assert r.status_code == expected


def test_search_malformed_provider_data_is_502(client):
    bad = {"results": [{"id": "not-an-int"}]}
    with patch("main.requests.get", return_value=upstream(payload=bad)):
        r = client.post("/recipes/search", json={"query": "x"}, headers=AUTH)
    assert r.status_code == 502


# --- recipe information -----------------------------------------------------


@pytest.mark.parametrize("recipe_id", ["abc", "1.5", "1" * 13])
def test_recipe_id_must_be_numeric(client, recipe_id):
    assert client.get(f"/recipes/{recipe_id}/information", headers=AUTH).status_code == 422


def test_recipe_not_found(client):
    with patch("main.requests.get", return_value=upstream(status=404)):
        assert client.get("/recipes/5/information", headers=AUTH).status_code == 404


def test_recipe_survives_cache_outage(client, monkeypatch):
    monkeypatch.setattr(main.supabase, "table", MagicMock(side_effect=Exception("db down")))
    with patch("main.requests.get", return_value=upstream(status=404)):
        # Cache read and write both fail; the request still reaches Spoonacular.
        assert client.get("/recipes/5/information", headers=AUTH).status_code == 404


def test_recipe_nan_values_are_sanitised():
    resp = upstream(text='{"id": 1, "healthScore": NaN}')
    with patch("main.requests.get", return_value=resp):
        data = main.get_recipe_information(1)
    assert data == {"id": 1, "healthScore": None}


# --- meal plan --------------------------------------------------------------


@pytest.mark.parametrize(
    "override",
    [{"days": "0"}, {"days": "30"}, {"mealsPerDay": "9"}, {"goal": ""}, {"goal": "x" * 201}],
)
def test_meal_plan_validates_input(client, override):
    r = client.post("/mealPlan", json={**PLAN_BODY, **override}, headers=AUTH)
    assert r.status_code == 422


def test_meal_plan_openai_failure_is_502(client):
    err = APIConnectionError(request=MagicMock())
    with patch.object(main.client.responses, "create", side_effect=err):
        assert client.post("/mealPlan", json=PLAN_BODY, headers=AUTH).status_code == 502


@pytest.mark.parametrize(
    "response",
    [
        completed('{"summary": "x", "days": [{"day": 1'),  # truncated JSON
        completed({"summary": "x"}),  # wrong shape
        completed({"summary": "x", "days": []}),  # empty plan
        completed({}, status="incomplete"),  # model ran out of tokens
    ],
)
def test_meal_plan_bad_generation_is_502(client, response):
    with patch.object(main.client.responses, "create", return_value=response):
        assert client.post("/mealPlan", json=PLAN_BODY, headers=AUTH).status_code == 502


def test_meal_plan_success_attaches_recipes(client):
    plan = {
        "summary": "s",
        "days": [{"day": 1, "meals": [{"mealType": "lunch", "searchQuery": "salad", "reason": "r"}]}],
    }
    recipe = {
        "id": 7, "title": "Salad", "image": "http://img", "servings": 1, "readyInMinutes": 5,
        "sourceUrl": "http://s", "summary": "", "instructions": "", "extendedIngredients": [],
    }
    fake_model = patch.object(main.client.responses, "create", return_value=completed(plan))
    with fake_model as create, \
         patch("main.spoonacular_complex_search", return_value=[{"id": 7}]), \
         patch("main.get_recipe_information", return_value=recipe), \
         patch("main._parse_recipe", return_value=SimpleNamespace(id=7)) as parse:
        r = client.post("/mealPlan", json=PLAN_BODY, headers=AUTH)
    assert r.status_code == 200
    assert "Goal: high protein" in create.call_args.kwargs["input"]
    assert "Days: 2" in create.call_args.kwargs["input"]
    parse.assert_called_once_with(recipe)


# --- rate limiting ----------------------------------------------------------


def test_recipe_rate_limit_returns_429_with_retry_after(client):
    with patch("main.requests.get", return_value=upstream(payload={"results": []})):
        codes = [
            client.post("/recipes/search", json={"query": "x"}, headers=AUTH).status_code
            for _ in range(4)
        ]
        blocked = client.post("/recipes/search", json={"query": "x"}, headers=AUTH)
    assert codes == [200, 200, 200, 429]
    assert int(blocked.headers["retry-after"]) >= 1


def test_meal_plan_has_its_own_tighter_limit(client):
    with patch.object(main.client.responses, "create", return_value=completed("{}")):
        codes = [client.post("/mealPlan", json=PLAN_BODY, headers=AUTH).status_code for _ in range(3)]
    assert codes == [502, 502, 429]  # generation fails, but each attempt still counts


def test_ip_limit_applies_before_auth(client, monkeypatch):
    # A client with no token is still throttled per IP, so it can't hammer Supabase Auth.
    monkeypatch.setattr(main.ip_limiter, "limit", 2)
    codes = [client.post("/recipes/search", json={"query": "x"}).status_code for _ in range(3)]
    assert codes == [401, 401, 429]


# --- CORS -------------------------------------------------------------------


def test_cors_allows_configured_origin_only(client):
    ok = client.options(
        "/mealPlan",
        headers={
            "Origin": "http://localhost:8081",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert ok.headers["access-control-allow-origin"] == "http://localhost:8081"
    assert "access-control-allow-credentials" not in ok.headers

    bad = client.options(
        "/mealPlan",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert "access-control-allow-origin" not in bad.headers
