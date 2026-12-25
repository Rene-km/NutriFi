import os
from types import SimpleNamespace

# Must be set before `main` is imported: it validates its config at import time.
os.environ.update(
    API_KEY="test-spoonacular-key",
    SUPABASE_URL="http://supabase.test",
    SUPABASE_KEY="test-service-key",
    OPENAI_API_KEY="test-openai-key",
    RATE_LIMIT_RECIPES_PER_MINUTE="3",
    RATE_LIMIT_MEAL_PLAN_PER_HOUR="2",
    RATE_LIMIT_EXERCISES_PER_MINUTE="3",
)

import pytest
from fastapi.testclient import TestClient
from supabase_auth.errors import AuthApiError

import main

GOOD_TOKEN = "good-token"
AUTH = {"Authorization": f"Bearer {GOOD_TOKEN}"}


@pytest.fixture(autouse=True)
def fake_supabase_auth(monkeypatch):
    """Accept one known token; reject everything else like Supabase Auth does."""

    def get_user(token):
        if token == GOOD_TOKEN:
            return SimpleNamespace(user=SimpleNamespace(id="user-1", email="u@example.com"))
        raise AuthApiError("invalid JWT", 401, "bad_jwt")

    monkeypatch.setattr(main.supabase.auth, "get_user", get_user)


@pytest.fixture(autouse=True)
def fresh_limiters():
    for limiter in (
        main.ip_limiter,
        main.recipe_limiter,
        main.meal_plan_limiter,
        main.exercise_limiter,
    ):
        limiter._hits.clear()
    main._exercise_cache.clear()


@pytest.fixture(autouse=True)
def no_cache(monkeypatch):
    """Make the Supabase recipe cache behave as an empty, working table."""
    table = SimpleNamespace()
    query = SimpleNamespace()
    query.select = lambda *_: query
    query.eq = lambda *_: query
    query.limit = lambda *_: query
    query.upsert = lambda *_: query
    query.execute = lambda: SimpleNamespace(data=[])
    monkeypatch.setattr(main.supabase, "table", lambda _name: query)


@pytest.fixture
def client():
    return TestClient(main.app)
