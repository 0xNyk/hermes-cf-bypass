#!/usr/bin/env python3
"""Patch hermes_cli/auth.py to use curl_cffi for Cloudflare-protected OpenAI endpoints.

Patches 4 locations in auth.py:
  1. refresh_codex_oauth_pure — token refresh
  2. _codex_device_code_login step 1 — device code request
  3. _codex_device_code_login step 3 — polling loop (+ adds 429 backoff)
  4. _codex_device_code_login step 4 — token exchange

Each patch falls back to httpx if curl_cffi is not installed.
"""

import sys
import os

def find_auth_file():
    """Locate hermes_cli/auth.py."""
    candidates = [
        os.path.expanduser("~/.hermes/hermes-agent/hermes_cli/auth.py"),
        os.path.join(os.getcwd(), "hermes_cli/auth.py"),
    ]
    # Allow explicit path via argv
    if len(sys.argv) > 1:
        candidates.insert(0, sys.argv[1])

    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def patch():
    auth_file = find_auth_file()
    if not auth_file:
        print("ERROR: Could not find hermes_cli/auth.py")
        print("Usage: python patch_auth.py [path/to/auth.py]")
        sys.exit(1)

    print(f"Patching: {auth_file}")

    with open(auth_file, "r") as f:
        content = f.read()

    original = content

    # ============================================================
    # PATCH 1: refresh_codex_oauth_pure — token refresh
    # ============================================================
    old_1 = """    timeout = httpx.Timeout(max(5.0, float(timeout_seconds)))
    with httpx.Client(timeout=timeout, headers={"Accept": "application/json"}) as client:
        response = client.post(
            CODEX_OAUTH_TOKEN_URL,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": CODEX_OAUTH_CLIENT_ID,
            },
        )"""

    new_1 = """    # --- CF bypass: use curl_cffi with Chrome TLS fingerprint ---
    try:
        from hermes_cli.cf_bypass import cf_post
        response = cf_post(
            CODEX_OAUTH_TOKEN_URL,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": CODEX_OAUTH_CLIENT_ID,
            },
            timeout=max(5.0, float(timeout_seconds)),
        )
    except ImportError:
        timeout = httpx.Timeout(max(5.0, float(timeout_seconds)))
        with httpx.Client(timeout=timeout, headers={"Accept": "application/json"}) as client:
            response = client.post(
                CODEX_OAUTH_TOKEN_URL,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token,
                    "client_id": CODEX_OAUTH_CLIENT_ID,
                },
            )"""

    if old_1 in content:
        content = content.replace(old_1, new_1)
        print("  PATCHED: refresh_codex_oauth_pure")
    else:
        print("  SKIP: refresh_codex_oauth_pure (already patched or pattern changed)")

    # ============================================================
    # PATCH 2: _codex_device_code_login — device code request
    # ============================================================
    old_2a = """    # Step 1: Request device code
    try:
        with httpx.Client(timeout=httpx.Timeout(15.0)) as client:
            resp = client.post(
                f"{issuer}/api/accounts/deviceauth/usercode",
                json={"client_id": client_id},
                headers={"Content-Type": "application/json"},
            )
    except Exception as exc:
        raise AuthError(
            f"Failed to request device code: {exc}",
            provider="openai-codex", code="device_code_request_failed",
        )"""

    new_2a = """    # Step 1: Request device code (CF bypass)
    try:
        from hermes_cli.cf_bypass import cf_post
        resp = cf_post(
            f"{issuer}/api/accounts/deviceauth/usercode",
            json={"client_id": client_id},
            headers={"Content-Type": "application/json"},
            timeout=15.0,
        )
    except ImportError:
        try:
            with httpx.Client(timeout=httpx.Timeout(15.0)) as client:
                resp = client.post(
                    f"{issuer}/api/accounts/deviceauth/usercode",
                    json={"client_id": client_id},
                    headers={"Content-Type": "application/json"},
                )
        except Exception as exc:
            raise AuthError(
                f"Failed to request device code: {exc}",
                provider="openai-codex", code="device_code_request_failed",
            )
    except Exception as exc:
        raise AuthError(
            f"Failed to request device code: {exc}",
            provider="openai-codex", code="device_code_request_failed",
        )"""

    if old_2a in content:
        content = content.replace(old_2a, new_2a)
        print("  PATCHED: device code request (step 1)")
    else:
        print("  SKIP: device code request (already patched or pattern changed)")

    # ============================================================
    # PATCH 3: _codex_device_code_login — polling loop
    # ============================================================
    old_2b = """    try:
        with httpx.Client(timeout=httpx.Timeout(15.0)) as client:
            while _time.monotonic() - start < max_wait:
                _time.sleep(poll_interval)
                poll_resp = client.post(
                    f"{issuer}/api/accounts/deviceauth/token",
                    json={"device_auth_id": device_auth_id, "user_code": user_code},
                    headers={"Content-Type": "application/json"},
                )

                if poll_resp.status_code == 200:
                    code_resp = poll_resp.json()
                    break
                elif poll_resp.status_code in (403, 404):
                    continue  # User hasn't completed login yet
                else:
                    raise AuthError(
                        f"Device auth polling returned status {poll_resp.status_code}.",
                        provider="openai-codex", code="device_code_poll_error",
                    )
    except KeyboardInterrupt:
        print("\\nLogin cancelled.")
        raise SystemExit(130)"""

    new_2b = """    try:
        from hermes_cli.cf_bypass import cf_post as _cf_post
        _use_cf = True
    except ImportError:
        _use_cf = False

    def _poll_post(url, **kwargs):
        if _use_cf:
            return _cf_post(url, **kwargs)
        with httpx.Client(timeout=httpx.Timeout(15.0)) as _c:
            return _c.post(url, **kwargs)

    try:
        while _time.monotonic() - start < max_wait:
            _time.sleep(poll_interval)
            poll_resp = _poll_post(
                f"{issuer}/api/accounts/deviceauth/token",
                json={"device_auth_id": device_auth_id, "user_code": user_code},
                headers={"Content-Type": "application/json"},
                timeout=15.0,
            )

            status = poll_resp.status_code
            if status == 200:
                code_resp = poll_resp.json()
                break
            elif status in (403, 404):
                continue  # User hasn't completed login yet
            elif status == 429:
                poll_interval = min(poll_interval + 2, 15)
                continue
            else:
                raise AuthError(
                    f"Device auth polling returned status {status}.",
                    provider="openai-codex", code="device_code_poll_error",
                )
    except KeyboardInterrupt:
        print("\\nLogin cancelled.")
        raise SystemExit(130)"""

    if old_2b in content:
        content = content.replace(old_2b, new_2b)
        print("  PATCHED: polling loop (step 3)")
    else:
        print("  SKIP: polling loop (already patched or pattern changed)")

    # ============================================================
    # PATCH 4: _codex_device_code_login — token exchange
    # ============================================================
    old_2c = """    try:
        with httpx.Client(timeout=httpx.Timeout(15.0)) as client:
            token_resp = client.post(
                CODEX_OAUTH_TOKEN_URL,
                data={
                    "grant_type": "authorization_code",
                    "code": authorization_code,
                    "redirect_uri": redirect_uri,
                    "client_id": client_id,
                    "code_verifier": code_verifier,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
    except Exception as exc:
        raise AuthError(
            f"Token exchange failed: {exc}",
            provider="openai-codex", code="token_exchange_failed",
        )"""

    new_2c = """    try:
        from hermes_cli.cf_bypass import cf_post as _cf_exchange
        token_resp = _cf_exchange(
            CODEX_OAUTH_TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "code": authorization_code,
                "redirect_uri": redirect_uri,
                "client_id": client_id,
                "code_verifier": code_verifier,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=15.0,
        )
    except ImportError:
        try:
            with httpx.Client(timeout=httpx.Timeout(15.0)) as client:
                token_resp = client.post(
                    CODEX_OAUTH_TOKEN_URL,
                    data={
                        "grant_type": "authorization_code",
                        "code": authorization_code,
                        "redirect_uri": redirect_uri,
                        "client_id": client_id,
                        "code_verifier": code_verifier,
                    },
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                )
        except Exception as exc:
            raise AuthError(
                f"Token exchange failed: {exc}",
                provider="openai-codex", code="token_exchange_failed",
            )
    except Exception as exc:
        raise AuthError(
            f"Token exchange failed: {exc}",
            provider="openai-codex", code="token_exchange_failed",
        )"""

    if old_2c in content:
        content = content.replace(old_2c, new_2c)
        print("  PATCHED: token exchange (step 4)")
    else:
        print("  SKIP: token exchange (already patched or pattern changed)")

    # ============================================================
    # Write result
    # ============================================================
    if content != original:
        with open(auth_file + ".bak", "w") as f:
            f.write(original)
        print(f"  Backup: {auth_file}.bak")

        with open(auth_file, "w") as f:
            f.write(content)
        print(f"  Written: {auth_file}")
    else:
        print("  No changes needed")


if __name__ == "__main__":
    patch()
