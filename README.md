# hermes-cf-bypass

Bypass Cloudflare blocking for [Hermes Agent](https://github.com/NousResearch/hermes-agent) running on datacenter VPS (Hetzner, AWS, DigitalOcean, etc.).

## The Problem

OpenAI tightened Cloudflare WAF rules on `chatgpt.com` and `auth.openai.com` in late March 2026. Hermes Agent's OpenAI Codex provider uses these endpoints for OAuth and API calls. On datacenter IPs, Cloudflare returns HTML challenge pages instead of JSON, causing:

- `"Invalid API response shape"` errors
- Token refresh failures (401)
- Device code login failures
- `hermes model` and `hermes auth` hanging

This affects **any tool** using the Codex OAuth flow from a datacenter IP — not just Hermes. The official Codex CLI has the same issue ([openai/codex#16052](https://github.com/openai/codex/issues/16052)).

## Root Cause

Cloudflare blocks based on three signals:

1. **IP reputation** — datacenter IPs (Hetzner, AWS) have low trust scores
2. **TLS fingerprint** — Python's httpx sends a non-browser JA3 hash
3. **Missing headers** — Hermes sends no `User-Agent` on OAuth requests

## The Fix

This patch:

- Uses **[curl_cffi](https://github.com/lexiforest/curl_cffi)** to impersonate Chrome's TLS fingerprint on OAuth endpoints
- Sends **Codex CLI headers** (`User-Agent: codex_cli_rs/...`, `originator: codex_cli_rs`) matching the official CLI
- **Monkey-patches httpx.Client** so the OpenAI Python SDK also sends correct headers for runtime API calls

All patches fall back to standard httpx if curl_cffi is not installed.

## Install

```bash
git clone https://github.com/0xNyk/hermes-cf-bypass.git
cd hermes-cf-bypass
bash install.sh
```

Or specify a custom hermes path:

```bash
HERMES_HOME=/path/to/hermes-agent bash install.sh
```

Then restart your gateway:

```bash
# System-level (e.g., openclaw user)
sudo systemctl restart hermes-gateway

# User-level (e.g., quant/oneclaw users)
systemctl --user restart hermes-gateway
```

## What Gets Patched

| File | Change |
|------|--------|
| `hermes_cli/cf_bypass.py` | New module — `cf_post()` with curl_cffi + `patch_openai_httpx_client()` |
| `hermes_cli/auth.py` | 4 patches: token refresh, device code request, polling loop, token exchange |
| `run_agent.py` | Auto-loads httpx header patch at startup |
| `gateway/run.py` | Auto-loads httpx header patch at startup |

Backups are saved as `auth.py.bak`.

## Manual Usage

If you want to use `cf_bypass` in your own code:

```python
from hermes_cli.cf_bypass import cf_post, patch_openai_httpx_client

# For OAuth calls — uses curl_cffi with Chrome TLS fingerprint
response = cf_post(
    "https://auth.openai.com/oauth/token",
    headers={"Content-Type": "application/x-www-form-urlencoded"},
    data={"grant_type": "refresh_token", "refresh_token": "rt_...", "client_id": "app_..."},
)

# For OpenAI SDK — patches httpx globally before creating clients
patch_openai_httpx_client()

from openai import OpenAI
client = OpenAI(api_key=token, base_url="https://chatgpt.com/backend-api/codex")
# Now sends correct User-Agent + originator headers
```

## After `hermes update`

Running `hermes update` pulls fresh code and overwrites the patches. Re-run the installer:

```bash
cd hermes-cf-bypass && bash install.sh
```

## Requirements

- Python 3.10+
- hermes-agent with OpenAI Codex provider configured
- `curl_cffi` (installed automatically by `install.sh`)

## How It Works

```
Before (blocked):
  httpx → auth.openai.com
  TLS: python-httpx/0.28.1 (OpenSSL JA3)
  User-Agent: (none)
  Result: 403 Cloudflare challenge HTML

After (works):
  curl_cffi → auth.openai.com
  TLS: Chrome 131 (BoringSSL JA3)
  User-Agent: codex_cli_rs/0.118.0 (Linux x86_64)
  originator: codex_cli_rs
  Result: 200 JSON ✓
```

## Support

Maintained by [Nyk](https://nyk.dev). If this compatibility tool helps your work, [sponsor its continued maintenance](https://github.com/sponsors/0xNyk) or follow [@nykdotdev](https://x.com/nykdotdev).

## License

MIT
