import os,sys
from pathlib import Path
base=Path(__file__).resolve().parent
tools=base.parent/'.tools'
models=tools/'models'
sys.path[:0]=[str(tools/d) for d in ('ui','cuda-lib','site-packages','')]
os.environ.update(OMP_NUM_THREADS='4', OPENBLAS_NUM_THREADS='1', HF_HUB_OFFLINE='1',
 CUDA_CACHE_PATH=str(tools/'kernel'),
 MPLCONFIGDIR=str(tools/'mpl'),NUMBA_CACHE_DIR=str(tools/'numba'))
