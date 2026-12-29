"""Project-only caches. Never let legacy packages shadow a deployed virtualenv."""
import os
from pathlib import Path
import sys

base = Path(__file__).resolve().parent
tools = base.parent / ".tools"
models = tools / "models"


def legacy_paths(prefix, root):
    # Only the original embedded research interpreter needs these extra roots.
    if not Path(prefix).resolve().is_relative_to((root/"runtime").resolve()):
        return []
    return [str(root/d) for d in ("ui", "cuda-lib", "site-packages", "")]


legacy = legacy_paths(sys.prefix, tools)
sys.path[:0] = legacy
os.environ.update(OMP_NUM_THREADS="4", OPENBLAS_NUM_THREADS="1", HF_HUB_OFFLINE="1",
                  CUDA_CACHE_PATH=str(tools/"kernel"), MPLCONFIGDIR=str(tools/"mpl"),
                  NUMBA_CACHE_DIR=str(tools/"numba"))
