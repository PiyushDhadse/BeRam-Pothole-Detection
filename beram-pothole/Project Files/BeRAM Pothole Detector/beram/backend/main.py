"""Compatibility shim for running `uvicorn backend.main:app` from beram/.

The actual FastAPI application is defined in ../backend/main.py at the repo root.
This shim loads the real backend and re-exports its application and globals.
"""

import importlib.util
import sys
from pathlib import Path

_REAL_BACKEND_MAIN = Path(__file__).resolve().parents[2] / "backend" / "main.py"

if not _REAL_BACKEND_MAIN.is_file():
    raise ModuleNotFoundError(
        f"BeRAM backend entry point not found at {_REAL_BACKEND_MAIN}"
    )

_MODULE_NAME = "_beram_root_backend_main"
_spec = importlib.util.spec_from_file_location(_MODULE_NAME, _REAL_BACKEND_MAIN)
if _spec is None or _spec.loader is None:
    raise ImportError(f"Unable to load BeRAM backend from {_REAL_BACKEND_MAIN}")

_module = importlib.util.module_from_spec(_spec)
sys.modules[_MODULE_NAME] = _module
_spec.loader.exec_module(_module)

# Export everything (app, manager, model, etc.) as if this were the real module.
app = _module.app
for _name, _value in vars(_module).items():
    if not _name.startswith("__"):
        globals()[_name] = _value
