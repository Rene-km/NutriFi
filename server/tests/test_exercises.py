from unittest.mock import MagicMock, patch

import pytest
import requests

import main
from conftest import AUTH

EXERCISE = {"exerciseId": "exr_abc123", "name": "Squat", "videoUrl": "http://v"}


@pytest.fixture(autouse=True)
def rapidapi_configured(monkeypatch):
    monkeypatch.setattr(main, "rapidapi_key", "test-rapidapi-key")


def upstream(status=200, payload=None):
    resp = MagicMock(status_code=status, ok=status < 400)
    resp.json.return_value = payload
    return resp


def test_requires_auth(client):
    assert client.get("/exercises/exr_abc123").status_code == 401


def test_proxies_with_server_side_key(client):
    with patch("main.requests.get", return_value=upstream(payload=EXERCISE)) as get:
        r = client.get("/exercises/exr_abc123", headers=AUTH)
    assert r.status_code == 200
    assert r.json() == EXERCISE
    kwargs = get.call_args.kwargs
    assert kwargs["headers"]["x-rapidapi-key"] == "test-rapidapi-key"
    assert kwargs["timeout"] == main.HTTP_TIMEOUT_SECONDS
    assert get.call_args.args[0].endswith("/api/v1/exercises/exr_abc123")
    # The key must never be echoed back to the client.
    assert "test-rapidapi-key" not in r.text


def test_successful_lookups_are_cached(client):
    with patch("main.requests.get", return_value=upstream(payload=EXERCISE)) as get:
        client.get("/exercises/exr_abc123", headers=AUTH)
        client.get("/exercises/exr_abc123", headers=AUTH)
    assert get.call_count == 1


def test_failures_are_not_cached(client):
    with patch("main.requests.get", return_value=upstream(status=500)):
        assert client.get("/exercises/exr_abc123", headers=AUTH).status_code == 502
    with patch("main.requests.get", return_value=upstream(payload=EXERCISE)):
        assert client.get("/exercises/exr_abc123", headers=AUTH).status_code == 200


@pytest.mark.parametrize("bad_id", ["a" * 41, "has space", "dots.dots", "semi;colon"])
def test_exercise_id_is_validated(client, bad_id):
    assert client.get(f"/exercises/{bad_id}", headers=AUTH).status_code in (404, 422)


def test_unconfigured_key_is_503(client, monkeypatch):
    monkeypatch.setattr(main, "rapidapi_key", "")
    with patch("main.requests.get") as get:
        assert client.get("/exercises/exr_abc123", headers=AUTH).status_code == 503
    get.assert_not_called()


@pytest.mark.parametrize("status,expected", [(404, 404), (403, 503), (429, 503), (500, 502)])
def test_maps_provider_status(client, status, expected):
    with patch("main.requests.get", return_value=upstream(status=status)):
        assert client.get("/exercises/exr_abc123", headers=AUTH).status_code == expected


@pytest.mark.parametrize(
    "exc,expected",
    [(requests.Timeout("slow"), 504), (requests.ConnectionError("down"), 502)],
)
def test_maps_network_errors(client, exc, expected):
    with patch("main.requests.get", side_effect=exc):
        assert client.get("/exercises/exr_abc123", headers=AUTH).status_code == expected


def test_malformed_provider_payload_is_502(client):
    with patch("main.requests.get", return_value=upstream(payload=["not", "an", "object"])):
        assert client.get("/exercises/exr_abc123", headers=AUTH).status_code == 502


def test_exercise_rate_limit(client):
    with patch("main.requests.get", return_value=upstream(payload=EXERCISE)):
        codes = [client.get("/exercises/exr_abc123", headers=AUTH).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
