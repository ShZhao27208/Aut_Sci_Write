"""Shared HTTP session with retry, rate limiting, and credential scrubbing.

Every outbound request in the harvester goes through here so that API keys can
never leak into an error message or a saved log.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import requests

from . import env

USER_AGENT = "sci-extract/2.0 (Aut_Sci_Write; academic research)"

DEFAULT_TIMEOUT = 40
MAX_RETRIES = 3
BACKOFF_BASE = 1.6

# A 429 means we are over a published quota; retrying in under a second just
# burns the attempt. These are seconds to wait per successive 429.
RATE_LIMIT_BACKOFF = (2.0, 6.0, 14.0)
# Longest Retry-After we will honour. Daily-quota APIs (OpenAlex bills per day
# and resets at midnight UTC) answer with tens of thousands of seconds; waiting
# is pointless, so anything beyond this fails immediately instead.
RETRY_AFTER_CEILING = 60.0

# Per-host minimum seconds between requests, to respect published rate limits.
_HOST_INTERVALS = {
    "eutils.ncbi.nlm.nih.gov": 0.35,
    "api.semanticscholar.org": 1.1,
    "api.crossref.org": 0.2,
    "api.openalex.org": 0.5,
    "export.arxiv.org": 3.0,
    "api.unpaywall.org": 0.2,
}

_last_request_at: dict[str, float] = {}


class FetchError(RuntimeError):
    """A classified request failure that callers can surface or fall back from."""

    def __init__(
        self,
        message: str,
        *,
        category: str = "request_failed",
        status: int | None = None,
        url: str = "",
        retry_after: int | None = None,
    ) -> None:
        super().__init__(message)
        self.category = category
        self.status = status
        self.url = url
        self.retry_after = retry_after

    def diagnostic(self) -> str:
        bits = [self.category]
        if self.status is not None:
            bits.append(f"HTTP {self.status}")
        if self.retry_after is not None:
            bits.append(f"retry-after={self.retry_after}s")
        detail = str(self).strip()
        if detail:
            bits.append(detail)
        return ": ".join(bits)


def _scrub(text: str) -> str:
    """Replace any configured credential appearing in text with a placeholder."""
    result = str(text)
    for names in env.SOURCE_CREDENTIALS.values():
        for name in names:
            secret = env.key(name)
            if secret and len(secret) > 6 and secret in result:
                result = result.replace(secret, f"<{name}>")
    return result


def _throttle(host: str) -> None:
    interval = _HOST_INTERVALS.get(host)
    if not interval:
        return
    elapsed = time.monotonic() - _last_request_at.get(host, 0.0)
    if elapsed < interval:
        time.sleep(interval - elapsed)
    _last_request_at[host] = time.monotonic()


def _session() -> requests.Session:
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    return session


_SHARED = _session()


def request(
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    accept: str = "",
    timeout: int = DEFAULT_TIMEOUT,
    allow_404: bool = True,
) -> requests.Response | None:
    """GET a URL with retry and throttling.

    Returns None only for 404/410 when ``allow_404`` is enabled. Authentication,
    access, quota, representation and transport failures retain a category.
    """
    host = requests.utils.urlparse(url).netloc
    merged = dict(headers or {})
    if accept:
        merged["Accept"] = accept

    last_error = ""
    for attempt in range(MAX_RETRIES):
        _throttle(host)
        try:
            response = _SHARED.get(
                url, params=params, headers=merged, timeout=timeout, allow_redirects=True
            )
        except requests.Timeout as exc:
            last_error = _scrub(str(exc))
            category = "timeout"
            time.sleep(BACKOFF_BASE**attempt)
            continue
        except requests.RequestException as exc:
            last_error = _scrub(str(exc))
            category = "network_error"
            time.sleep(BACKOFF_BASE**attempt)
            continue

        if response.status_code in (401, 403, 404, 410):
            if allow_404 and response.status_code in (404, 410):
                return None
            failure_category = {
                401: "auth_failed",
                403: "no_access",
                404: "not_found",
                410: "not_found",
            }[response.status_code]
            raise FetchError(
                f"{response.status_code} for {_scrub(url)}",
                category=failure_category,
                status=response.status_code,
                url=_scrub(response.url or url),
            )

        if response.status_code == 429 or response.status_code >= 500:
            last_error = f"HTTP {response.status_code}"
            category = "rate_limited" if response.status_code == 429 else "transient_http"
            retry_after = response.headers.get("Retry-After")
            parsed_retry_after = _parse_retry_after(retry_after)
            if parsed_retry_after is not None:
                delay = float(parsed_retry_after)
                if delay > RETRY_AFTER_CEILING:
                    # A quota that resets hours from now cannot be waited out, so
                    # sleeping the ceiling three times only delays the same
                    # failure. Report it in terms the caller can act on.
                    raise FetchError(
                        f"HTTP 429 for {_scrub(url)}: quota exhausted, "
                        f"server asks for {int(delay)}s",
                        category="rate_limited",
                        status=429,
                        url=_scrub(response.url or url),
                        retry_after=int(delay),
                    )
            elif response.status_code == 429:
                # Rate limits need real breathing room, not a sub-second retry.
                delay = RATE_LIMIT_BACKOFF[min(attempt, len(RATE_LIMIT_BACKOFF) - 1)]
            else:
                delay = BACKOFF_BASE**attempt
            time.sleep(min(delay, 30))
            continue

        if not response.ok:
            category = (
                "unsupported_representation"
                if response.status_code in (406, 415)
                else "http_error"
            )
            raise FetchError(
                f"HTTP {response.status_code} for {_scrub(url)}",
                category=category,
                status=response.status_code,
                url=_scrub(response.url or url),
            )

        return response

    raise FetchError(
        f"request failed after {MAX_RETRIES} attempts: {last_error}",
        category=locals().get("category", "request_failed"),
        url=_scrub(url),
    )


def get_json(
    url: str,
    *,
    required_keys: tuple[str, ...] = (),
    strict: bool = False,
    **kwargs,
) -> dict | None:
    """GET a JSON object, optionally requiring a stable response contract."""
    kwargs.setdefault("accept", "application/json")
    response = request(url, **kwargs)
    if response is None:
        return None
    content_type = (response.headers.get("Content-Type") or "").lower()
    if strict and content_type and "json" not in content_type:
        raise FetchError(
            f"expected JSON but received {content_type}",
            category="invalid_content_type",
            status=response.status_code,
            url=_scrub(response.url),
        )
    try:
        payload = response.json()
    except ValueError as exc:
        if not strict:
            return None
        raise FetchError(
            "response body is not valid JSON",
            category="invalid_json",
            status=response.status_code,
            url=_scrub(response.url),
        ) from exc
    if not isinstance(payload, dict):
        if not strict:
            return None
        raise FetchError(
            "JSON root is not an object",
            category="schema_mismatch",
            status=response.status_code,
            url=_scrub(response.url),
        )
    missing = [key for key in required_keys if key not in payload]
    if missing:
        raise FetchError(
            f"JSON response is missing required keys: {', '.join(missing)}",
            category="schema_mismatch",
            status=response.status_code,
            url=_scrub(response.url),
        )
    return payload


def get_text(
    url: str,
    *,
    content_types: tuple[str, ...] = (),
    strict: bool = False,
    **kwargs,
) -> str | None:
    response = request(url, **kwargs)
    if response is None:
        return None
    content_type = (response.headers.get("Content-Type") or "").lower()
    if strict and content_types and content_type and not any(
        expected in content_type for expected in content_types
    ):
        raise FetchError(
            f"unexpected content type: {content_type}",
            category="invalid_content_type",
            status=response.status_code,
            url=_scrub(response.url),
        )
    response.encoding = response.encoding or "utf-8"
    return response.text


def get_bytes(url: str, **kwargs) -> bytes | None:
    response = request(url, **kwargs)
    return response.content if response is not None else None


def scrub(text: str) -> str:
    """Public wrapper so callers can sanitize their own messages."""
    return _scrub(text)


def _parse_retry_after(value: str | None) -> int | None:
    if not value:
        return None
    normalized = value.strip()
    if not normalized:
        return None
    try:
        return max(0, int(float(normalized)))
    except ValueError:
        pass
    try:
        parsed = parsedate_to_datetime(normalized)
    except (TypeError, ValueError, IndexError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return max(0, int((parsed - datetime.now(timezone.utc)).total_seconds()))
