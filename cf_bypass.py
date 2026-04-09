"""
Cloudflare bypass for OpenAI OAuth and API endpoints on datacenter IPs.

Hermes Agent uses httpx to talk to auth.openai.com and chatgpt.com.
Cloudflare challenges these requests from datacenter IPs (Hetzner, AWS, etc.)
because:
  1. Datacenter IP reputation is low
  2. httpx sends a Python TLS fingerprint (not browser-like)
  3. No User-Agent header is set by default

This module fixes all three by:
  - Using curl_cffi to impersonate Chrome's TLS fingerprint
  - Sending Codex CLI User-Agent + originator headers
  - Monkey-patching httpx.Client so the OpenAI SDK also sends correct headers
"""

import logging
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

# Domains that need Cloudflare bypass
_CF_DOMAINS = {"auth.openai.com", "chatgpt.com"}

# Headers matching the official Codex CLI (openai/codex)
_CODEX_HEADERS = {
    "User-Agent": "codex_cli_rs/0.118.0 (Linux x86_64)",
    "originator": "codex_cli_rs",
    "Accept": "application/json",
}


def _needs_bypass(url: str) -> bool:
    """Check if a URL targets a Cloudflare-protected OpenAI domain."""
    from urllib.parse import urlparse
    host = urlparse(url).hostname or ""
    return host in _CF_DOMAINS


def cf_post(
    url: str,
    *,
    data: Optional[Dict[str, Any]] = None,
    json: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 30.0,
) -> Any:
    """POST with curl_cffi Chrome impersonation for CF-protected endpoints.

    Falls back to httpx with Codex headers if curl_cffi is not installed.
    """
    try:
        from curl_cffi import requests as cffi_requests
    except ImportError:
        logger.warning("curl_cffi not installed, falling back to httpx")
        return _httpx_fallback_post(url, data=data, json=json, headers=headers, timeout=timeout)

    merged_headers = dict(_CODEX_HEADERS)
    if headers:
        merged_headers.update(headers)

    kwargs: Dict[str, Any] = {
        "headers": merged_headers,
        "timeout": timeout,
        "impersonate": "chrome",
    }
    if data is not None:
        kwargs["data"] = data
    if json is not None:
        kwargs["json"] = json

    logger.debug("cf_bypass POST %s (impersonate=chrome)", url)
    return cffi_requests.post(url, **kwargs)


def _httpx_fallback_post(url, *, data=None, json=None, headers=None, timeout=30.0):
    """Fallback to httpx if curl_cffi is unavailable."""
    import httpx
    merged_headers = dict(_CODEX_HEADERS)
    if headers:
        merged_headers.update(headers)
    with httpx.Client(timeout=httpx.Timeout(timeout)) as client:
        return client.post(url, data=data, json=json, headers=merged_headers)


def patch_openai_httpx_client():
    """Monkey-patch httpx.Client/AsyncClient to inject Codex CLI headers.

    This ensures the OpenAI Python SDK (which uses httpx internally)
    sends proper User-Agent and originator headers when making requests
    to chatgpt.com/backend-api/codex, preventing Cloudflare challenges.

    Call this BEFORE importing openai or creating any OpenAI client.
    """
    try:
        import httpx as _httpx

        _OrigClient = _httpx.Client
        _OrigAsyncClient = _httpx.AsyncClient

        class PatchedClient(_OrigClient):
            def __init__(self, *args, **kwargs):
                existing = dict(kwargs.get("headers", {}) or {})
                for k, v in _CODEX_HEADERS.items():
                    if k not in existing:
                        existing[k] = v
                kwargs["headers"] = existing
                super().__init__(*args, **kwargs)

        class PatchedAsyncClient(_OrigAsyncClient):
            def __init__(self, *args, **kwargs):
                existing = dict(kwargs.get("headers", {}) or {})
                for k, v in _CODEX_HEADERS.items():
                    if k not in existing:
                        existing[k] = v
                kwargs["headers"] = existing
                super().__init__(*args, **kwargs)

        _httpx.Client = PatchedClient
        _httpx.AsyncClient = PatchedAsyncClient
        logger.info("httpx.Client/AsyncClient patched with Codex CLI headers")
    except Exception as exc:
        logger.warning("Failed to patch httpx: %s", exc)
