# NutriFi backend

FastAPI service that keeps third-party API keys off the device: recipe search and
details (Spoonacular), AI meal plans (OpenAI) and exercise demos (ExerciseDB).

## Run

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env              # fill in the values
uvicorn main:app --reload         # http://localhost:8000, docs at /docs
```

See the root README for every environment variable and the route table.

## Layout

- `main.py` – app, routes, and the Spoonacular / OpenAI / ExerciseDB clients
- `security.py` – Supabase token verification and the in-memory rate limiter
- `response.py` – Pydantic models for provider responses
- `tests/` – pytest suite

## How requests are protected

1. A per-IP limit runs first, so unauthenticated floods are throttled before
   anything calls Supabase.
2. The bearer token is verified with Supabase Auth (results cached for 30 s).
3. A per-user limit then applies per route group; `/mealPlan` is the tightest.

The rate limiter keeps its counts in memory. If you run several workers or
replicas, each keeps its own counts; move to a shared store such as Redis if you
need a global limit.

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

The tests mock Supabase and every upstream API, so they need no credentials.
