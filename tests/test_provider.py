"""Behavior tests for the Notte provider's public lifecycle."""

from unittest.mock import Mock

import httpx
import pytest

from agent.secret_scope import reset_secret_scope, set_secret_scope
from provider import NotteBrowserProvider


@pytest.fixture
def api(monkeypatch):
    for key in ("NOTTE_API_URL", "NOTTE_PROXIES", "NOTTE_MAX_DURATION_MINUTES", "NOTTE_IDLE_TIMEOUT_MINUTES"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("NOTTE_API_KEY", "test-key")
    post = Mock(return_value=httpx.Response(201, json={
        "session_id": "sess_123",
        "cdp_url": "wss://api.notte.cc/sessions/sess_123/cdp",
        "created_at": "2026-12-01T00:00:00Z",
        "max_duration_minutes": 15,
        "idle_timeout_minutes": 3,
    }))
    delete = Mock(return_value=httpx.Response(202))
    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setattr(httpx, "delete", delete)
    return post, delete


def test_default_session_request_and_cleanup(api):
    post, delete = api
    provider = NotteBrowserProvider()

    assert provider.is_available()
    assert provider.get_setup_schema()["env_vars"][0]["key"] == "NOTTE_API_KEY"
    post.assert_not_called()
    session = provider.create_session("task")

    assert post.call_args.args == ("https://api.notte.cc/sessions/start",)
    assert post.call_args.kwargs["json"] == {"proxies": [{"type": "notte", "country": "us"}]}
    assert post.call_args.kwargs["headers"] == {"Authorization": "Bearer test-key"}
    assert session["bb_session_id"] == "sess_123"
    assert session["cdp_url"] == "wss://api.notte.cc/sessions/sess_123/cdp"
    assert session["expires_at"] == "2026-12-01T00:15:00+00:00"
    assert session["idle_timeout_seconds"] == 180

    assert provider.close_session("sess_123")
    assert delete.call_args.args == ("https://api.notte.cc/sessions/sess_123/stop",)
    assert delete.call_args.kwargs["timeout"] == 10
    provider.emergency_cleanup("sess_123")
    assert delete.call_args.kwargs["timeout"] == 5


def test_uses_settings_from_routed_profile(api, monkeypatch, tmp_path):
    post, _ = api
    monkeypatch.setenv("NOTTE_PROXIES", "us")
    monkeypatch.setenv("NOTTE_MAX_DURATION_MINUTES", "15")
    scope = set_secret_scope({
        "NOTTE_API_KEY": "other-profile",
        "NOTTE_API_URL": "https://notte.example.test/",
        "NOTTE_PROXIES": "false",
        "NOTTE_MAX_DURATION_MINUTES": "9",
        "NOTTE_IDLE_TIMEOUT_MINUTES": "5",
    }, profile_home=str(tmp_path))
    try:
        NotteBrowserProvider().create_session("task")
    finally:
        reset_secret_scope(scope)
    assert post.call_args.args == ("https://notte.example.test/sessions/start",)
    assert post.call_args.kwargs["json"] == {"proxies": False, "max_duration_minutes": 9, "idle_timeout_minutes": 5}
    assert post.call_args.kwargs["headers"] == {"Authorization": "Bearer other-profile"}


@pytest.mark.parametrize("key,value", [
    ("NOTTE_API_URL", "http://notte.example.test"),
    ("NOTTE_API_KEY", "bad\nkey"),
    ("NOTTE_PROXIES", "invalid"),
    ("NOTTE_IDLE_TIMEOUT_MINUTES", "31"),
])
def test_invalid_configuration_stays_off_the_network(api, monkeypatch, key, value):
    post, delete = api
    monkeypatch.setenv(key, value)
    with pytest.raises(ValueError, match=key):
        NotteBrowserProvider().create_session("task")
    post.assert_not_called()
    delete.assert_not_called()


def test_start_error_is_redacted(api):
    post, _ = api
    post.return_value = httpx.Response(401, json={"detail": "test-key is invalid"})
    with pytest.raises(RuntimeError, match="401.*REDACTED") as error:
        NotteBrowserProvider().create_session("task")
    assert "test-key" not in str(error.value)


def test_releases_created_session_without_secure_cdp_url(api):
    post, delete = api
    post.return_value = httpx.Response(201, json={"session_id": "sess_123", "cdp_url": None})
    with pytest.raises(RuntimeError, match="no secure CDP URL"):
        NotteBrowserProvider().create_session("task")
    assert delete.call_args.args == ("https://api.notte.cc/sessions/sess_123/stop",)
