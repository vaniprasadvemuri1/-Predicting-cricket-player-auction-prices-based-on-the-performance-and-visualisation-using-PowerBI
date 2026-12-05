"""Load RAPIDAPI_KEY and related secrets from a local .env file (not committed)."""
from __future__ import annotations

import os
from pathlib import Path


def load_local_env() -> bool:
    """
    Parse .env / rapidapi.env in the app folder.
    Does not override variables already set in the process environment.
    """
    base = Path(__file__).resolve().parent
    loaded = False
    for filename in (".env", "rapidapi.env"):
        path = base / filename
        if not path.is_file():
            continue
        try:
            for raw in path.read_text(encoding="utf-8").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = val
                    loaded = True
        except OSError as exc:
            print(f"Could not read {path}: {exc}")
    return loaded
