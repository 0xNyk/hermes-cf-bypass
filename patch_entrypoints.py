#!/usr/bin/env python3
"""Inject cf_bypass auto-patch into hermes entry points.

Adds a startup hook to run_agent.py and gateway/run.py that patches
httpx.Client/AsyncClient with Codex CLI headers before any OpenAI SDK
client is created.
"""

import os
import sys

def find_hermes_dir():
    candidates = [
        os.path.expanduser("~/.hermes/hermes-agent"),
        os.getcwd(),
    ]
    if len(sys.argv) > 1:
        candidates.insert(0, sys.argv[1])

    for path in candidates:
        if os.path.isfile(os.path.join(path, "run_agent.py")):
            return path
    return None


PATCH_BLOCK = """
# --- Cloudflare bypass: patch OpenAI SDK with Codex CLI headers ---
try:
    from hermes_cli.cf_bypass import patch_openai_httpx_client
    patch_openai_httpx_client()
except Exception:
    pass
"""


def patch_file(filepath, marker):
    """Insert PATCH_BLOCK after the first occurrence of marker in file."""
    if not os.path.exists(filepath):
        print(f"  SKIP: {filepath} (not found)")
        return

    with open(filepath, "r") as f:
        content = f.read()

    if "cf_bypass" in content:
        print(f"  SKIP: {os.path.basename(filepath)} (already patched)")
        return

    if marker in content:
        content = content.replace(marker, marker + "\n" + PATCH_BLOCK, 1)
        with open(filepath, "w") as f:
            f.write(content)
        print(f"  PATCHED: {os.path.basename(filepath)}")
    else:
        print(f"  WARNING: Could not find insertion point in {os.path.basename(filepath)}")


def main():
    hermes_dir = find_hermes_dir()
    if not hermes_dir:
        print("ERROR: Could not find hermes-agent directory")
        print("Usage: python patch_entrypoints.py [path/to/hermes-agent]")
        sys.exit(1)

    print(f"Hermes dir: {hermes_dir}")

    # Patch run_agent.py
    ra_path = os.path.join(hermes_dir, "run_agent.py")
    patch_file(ra_path, "from hermes_cli.env_loader import load_hermes_dotenv")

    # Patch gateway/run.py
    gw_path = os.path.join(hermes_dir, "gateway/run.py")
    for marker in [
        "from hermes_cli.env_loader import",
        "from hermes_state import",
        "logger = logging.getLogger",
    ]:
        if os.path.exists(gw_path):
            with open(gw_path) as f:
                if marker in f.read():
                    patch_file(gw_path, marker)
                    break
    else:
        print(f"  WARNING: No suitable marker in gateway/run.py")

    print("Done.")


if __name__ == "__main__":
    main()
