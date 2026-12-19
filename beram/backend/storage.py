"""Compatibility shim for the Supabase Storage module when running from beram/."""

import importlib.util
import sys
from pathlib import Path

_REAL_STORAGE = Path(__file__).resolve().parents[2] / "backend" / "storage.py"

if not _REAL_STORAGE.is_file():
    raise ModuleNotFoundError(f"BeRAM storage module not found at {_REAL_STORAGE}")

_MODULE_NAME = "_beram_root_backend_storage"
_spec = importlib.util.spec_from_file_location(_MODULE_NAME, _REAL_STORAGE)
if _spec is None or _spec.loader is None:
    raise ImportError(f"Unable to load BeRAM storage from {_REAL_STORAGE}")

_module = importlib.util.module_from_spec(_spec)
sys.modules[_MODULE_NAME] = _module
_spec.loader.exec_module(_module)

for _name, _value in vars(_module).items():
    if not _name.startswith("__"):
        globals()[_name] = _value
