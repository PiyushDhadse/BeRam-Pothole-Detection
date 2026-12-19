"""Compatibility shim for the database module when running from beram/.

The real database layer lives in ../../../backend/database.py at the repo root.
"""

import importlib.util
import sys
from pathlib import Path

_REAL_DATABASE = Path(__file__).resolve().parents[2] / "backend" / "database.py"

if not _REAL_DATABASE.is_file():
    raise ModuleNotFoundError(
        f"BeRAM database module not found at {_REAL_DATABASE}"
    )

_MODULE_NAME = "_beram_root_backend_database"
_spec = importlib.util.spec_from_file_location(_MODULE_NAME, _REAL_DATABASE)
if _spec is None or _spec.loader is None:
    raise ImportError(f"Unable to load BeRAM database from {_REAL_DATABASE}")

_module = importlib.util.module_from_spec(_spec)
sys.modules[_MODULE_NAME] = _module
_spec.loader.exec_module(_module)

for _name, _value in vars(_module).items():
    if not _name.startswith("__"):
        globals()[_name] = _value
