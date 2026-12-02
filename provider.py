"""Notte's session lifecycle for Hermes' public browser-provider interface."""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

import httpx

from agent.browser_provider import BrowserProvider
from agent.secret_scope import get_secret
from agent.ssl_verify import resolve_httpx_verify

logger = logging.getLogger(__name__)

_DEFAULT_URL = "https://api.notte.cc"
_SUCCESSFUL_STOP = {200, 201, 202, 204}
_TOKEN = re.compile(r"(?:sk-notte-|notte_)[A-Za-z0-9_-]+")


def _proxy_setting() -> bool | list[dict[str, str]]:
    value = (get_secret("NOTTE_PROXIES") or "").strip().lower() or "us"
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    if re.fullmatch(r"[a-z]{2}", value):
        return [{"type": "notte", "country": value}]
    raise ValueError("NOTTE_PROXIES must be a two-letter country code or true/false.")


def _session_payload() -> dict[str, object]:
    payload: dict[str, object] = {"proxies": _proxy_setting()}
    for env_key, api_key, upper in (
        ("NOTTE_MAX_DURATION_MINUTES", "max_duration_minutes", 1440),
        ("NOTTE_IDLE_TIMEOUT_MINUTES", "idle_timeout_minutes", 30),
    ):
        value = (get_secret(env_key) or "").strip()
        if not value:
            continue
        try:
            minutes = int(value)
        except ValueError:
            minutes = 0
        if not 1 <= minutes <= upper:
            raise ValueError(f"{env_key} must be an integer between 1 and {upper}.")
        payload[api_key] = minutes
    return payload


def _deadline(data: dict) -> str | None:
    created_at = data.get("created_at")
    minutes = data.get("max_duration_minutes")
    if not isinstance(created_at, str) or type(minutes) is not int or minutes <= 0:
        return None
    try:
        created = datetime.fromisoformat(created_at.strip())
        if created.tzinfo is None:
            created = created.replace(tzinfo=UTC)
        return (created + timedelta(minutes=minutes)).isoformat()
    except (ValueError, OverflowError):
        return None


def _config() -> tuple[str, str]:
    key = get_secret("NOTTE_API_KEY")
    if not key:
        raise ValueError("Set NOTTE_API_KEY through Hermes to use the Notte browser provider.")
    if not re.fullmatch(r"[!-~]+", key):
        raise ValueError("NOTTE_API_KEY contains whitespace or invalid characters.")
    base_url = (get_secret("NOTTE_API_URL") or _DEFAULT_URL).strip().rstrip("/")
    try:
        url = urlsplit(base_url)
    except ValueError:
        raise ValueError("NOTTE_API_URL must be a valid HTTPS URL.") from None
    if url.scheme != "https" or not url.hostname or url.username is not None or url.query or url.fragment:
        raise ValueError("NOTTE_API_URL must be an HTTPS URL without credentials, a query or a fragment.")
    return base_url, key


def _error_description(response: httpx.Response, key: str) -> str:
    if response.headers.get("content-type", "").split(";", 1)[0] != "application/json":
        return response.reason_phrase
    return _TOKEN.sub("[REDACTED]", response.text.replace(key, "[REDACTED]"))[:500]


class NotteBrowserProvider(BrowserProvider):
    """Provision Notte browsers for the active Hermes profile."""

    name = "notte"
    display_name = "Notte"

    def get_setup_schema(self) -> dict:
        return {
            "name": self.display_name,
            "badge": "paid",
            "tag": "Cloud browser with CDP access",
            "env_vars": [{
                "key": "NOTTE_API_KEY",
                "prompt": "Notte API key",
                "url": "https://console.notte.cc/",
            }],
        }

    def is_available(self) -> bool:
        return bool(get_secret("NOTTE_API_KEY"))

    def create_session(self, task_id: str) -> dict[str, object]:
        base_url, key = _config()
        payload = _session_payload()
        try:
            response = httpx.post(
                f"{base_url}/sessions/start",
                headers={"Authorization": f"Bearer {key}"},
                json=payload,
                timeout=30,
                verify=resolve_httpx_verify(),
            )
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            raise RuntimeError(f"Notte API connection failed ({type(exc).__name__}).") from None
        if not response.is_success:
            raise RuntimeError(
                f"Failed to start Notte session: HTTP {response.status_code} "
                f"{_error_description(response, key)}"
            )
        try:
            data = response.json()
        except ValueError:
            raise RuntimeError("Notte returned an invalid session response.") from None
        if not isinstance(data, dict):
            raise RuntimeError("Notte returned an invalid session response.")
        session_id = data.get("session_id")
        cdp_url = data.get("cdp_url")
        if not isinstance(session_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", session_id):
            raise RuntimeError("Notte session response has no valid session ID.")
        if not isinstance(cdp_url, str) or not cdp_url.startswith("wss://"):
            self.close_session(session_id)
            raise RuntimeError("Notte session response has no secure CDP URL.")

        idle_minutes = data.get("idle_timeout_minutes")
        logger.info("Created Notte session %s", session_id)
        return {
            "session_name": session_id,
            "bb_session_id": session_id,
            "cdp_url": cdp_url,
            "expires_at": _deadline(data),
            "idle_timeout_seconds": idle_minutes * 60 if type(idle_minutes) is int and idle_minutes > 0 else None,
            "features": {"notte": True},
        }

    def _stop(self, session_id: str, *, timeout: int) -> bool:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", session_id):
            return False
        try:
            base_url, key = _config()
            response = httpx.delete(
                f"{base_url}/sessions/{session_id}/stop",
                headers={"Authorization": f"Bearer {key}"},
                timeout=timeout,
                verify=resolve_httpx_verify(),
            )
            if response.status_code in _SUCCESSFUL_STOP:
                return True
            logger.warning("Notte session stop failed: HTTP %s", response.status_code)
        except Exception as exc:
            # Cleanup may run while the profile or its TLS configuration is being torn down.
            logger.warning("Notte session stop failed (%s)", type(exc).__name__)
        return False

    def close_session(self, session_id: str) -> bool:
        return self._stop(session_id, timeout=10)

    def emergency_cleanup(self, session_id: str) -> None:
        self._stop(session_id, timeout=5)
