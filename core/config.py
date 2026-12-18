"""Config loading: defaults.json deep-merged with config.json (user settings).

Everything the UI edits lives here, so the pipeline only ever sees plain data.

Two directory roles, because the frozen (PyInstaller) build must be read-only in
its install folder while still remembering user settings:

    bundle_dir()   - read-only defaults (in the exe build: the _internal folder)
    data_dir()     - writable config.json (in the exe build: next to the exe)

Running from source both point at the project folder, so nothing changes.
"""
from __future__ import annotations

import copy
import io
import json
import os
import sys

FROZEN = bool(getattr(sys, "frozen", False))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def bundle_dir():
    """Where read-only resources live (defaults.json, assets)."""
    if FROZEN:
        return getattr(sys, "_MEIPASS", ROOT)
    return ROOT


def data_dir():
    """Where user data lives (config.json). Portable: next to the exe."""
    if FROZEN:
        return os.path.dirname(os.path.abspath(sys.executable))
    return ROOT


CONFIG_DIR = os.path.join(data_dir(), "config")
DEFAULTS_PATH = os.path.join(bundle_dir(), "config", "defaults.json")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")


def _read(path):
    with io.open(path, encoding="utf-8") as f:
        return json.load(f)


def _merge(base, over):
    """Recursive dict merge; `over` wins. Lists/scalars are replaced wholesale."""
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def defaults():
    return _read(DEFAULTS_PATH)


def load(path=CONFIG_PATH):
    base = defaults()
    try:
        user = _read(path)
    except FileNotFoundError:
        return base
    except Exception:
        return base
    return _merge(base, user)


def save(cfg, path=CONFIG_PATH):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with io.open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def ensure(path=CONFIG_PATH):
    """Create config.json from defaults the first time the app runs."""
    if not os.path.exists(path):
        save(load(path), path)
    return load(path)
