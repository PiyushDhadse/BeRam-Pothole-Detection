"""Compatibility shim for ONNX inference when running from beram/."""

import importlib.util
import sys
from pathlib import Path

_REAL_INFERENCE = Path(__file__).resolve().parents[2] / "backend" / "inference.py"

if not _REAL_INFERENCE.is_file():
    raise ModuleNotFoundError(
        f"BeRAM inference module not found at {_REAL_INFERENCE}"
    )

_MODULE_NAME = "_beram_root_backend_inference"
_spec = importlib.util.spec_from_file_location(_MODULE_NAME, _REAL_INFERENCE)
if _spec is None or _spec.loader is None:
    raise ImportError(f"Unable to load BeRAM inference from {_REAL_INFERENCE}")

_module = importlib.util.module_from_spec(_spec)
sys.modules[_MODULE_NAME] = _module
_spec.loader.exec_module(_module)

for _name, _value in vars(_module).items():
    if not _name.startswith("__"):
        globals()[_name] = _value
