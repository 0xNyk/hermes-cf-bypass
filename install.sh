#!/bin/bash
set -e

# Hermes CF Bypass — installer
# Patches hermes-agent to bypass Cloudflare on datacenter IPs

HERMES="${HERMES_HOME:-$HOME/.hermes/hermes-agent}"

if [ ! -f "$HERMES/hermes_cli/auth.py" ]; then
    echo "ERROR: hermes-agent not found at $HERMES"
    echo "Set HERMES_HOME to your hermes-agent directory and try again."
    exit 1
fi

echo "=== Hermes CF Bypass Installer ==="
echo "Hermes dir: $HERMES"

# 1. Install curl_cffi
echo ""
echo "[1/4] Installing curl_cffi..."
$HERMES/venv/bin/pip3 install curl_cffi 2>&1 | tail -3

# 2. Copy cf_bypass.py
echo ""
echo "[2/4] Installing cf_bypass module..."
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cp "$SCRIPT_DIR/cf_bypass.py" "$HERMES/hermes_cli/cf_bypass.py"
echo "  Copied cf_bypass.py"

# 3. Patch auth.py
echo ""
echo "[3/4] Patching auth.py..."
$HERMES/venv/bin/python3 "$SCRIPT_DIR/patch_auth.py" "$HERMES/hermes_cli/auth.py"

# 4. Patch entry points
echo ""
echo "[4/4] Patching entry points..."
$HERMES/venv/bin/python3 "$SCRIPT_DIR/patch_entrypoints.py" "$HERMES"

echo ""
echo "=== Done! ==="
echo ""
echo "Restart your hermes gateway to apply:"
echo "  sudo systemctl restart hermes-gateway    # system-level"
echo "  systemctl --user restart hermes-gateway   # user-level"
