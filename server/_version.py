# ============================================================
#  server/_version.py
#  Importa version.py da raiz do projeto via importlib.
#  Evita "relative import beyond top-level package".
# ============================================================

import os
import importlib.util

_version_path = os.path.join(
    os.path.dirname(os.path.dirname(__file__)), "version.py"
)

if os.path.exists(_version_path):
    spec = importlib.util.spec_from_file_location("_root_version", _version_path)
    _mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(_mod)
    __version__ = getattr(_mod, "__version__", "2.0.0")
    __build_date__ = getattr(_mod, "__build_date__", "2026-08-07")
else:
    __version__ = "2.0.0"
    __build_date__ = "2026-08-07"