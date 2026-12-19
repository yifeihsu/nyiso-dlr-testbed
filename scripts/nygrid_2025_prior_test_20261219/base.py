"""Common local archives. All powers in public MW unless indicated."""
import os,sys,json,hashlib
from pathlib import Path
for env in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS'):
    os.environ[env]='1'
import numpy as np
import pandas as pd
from scipy.io import loadmat,savemat
from concurrent.futures import ProcessPoolExecutor
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
EXP="nygrid_2025_observed_joint_20261216"
SRC=ROOT/'scripts'/EXP
sys.path.insert(0,str(SRC))
sys.path.insert(0,str(Path(os.environ.get('TEMP','/tmp'))/'nygrid_joint2025_deps_20261216'))
OUT=ROOT/'output'/HERE.name
CACHE=ROOT/'tmp'/HERE.name
OUT.mkdir(exist_ok=True,parents=True)
CACHE.mkdir(exist_ok=True,parents=True)
O=ROOT/'output'/EXP
J=O.parent/'nygrid_2025_joint_energy_20261216'
F=J/'data'
NAMES=['Dysinger East','West Central','Total East','Moses South','Central East - VC','UPNY-ConEd','SPR/DUN-South']
def sha(file):
    with open(file,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def check(x,y,tol=1e-5):
    assert np.isfinite(x).all() and np.isfinite(y).all()
    np.testing.assert_allclose(x,y,rtol=0,atol=tol)
def data():
    return tuple(np.load(i) for i in (F/'schedule.npz',F/'unit.npz',O/'plans/spatial.npz',O/'plans/blocks.npz'))
def runjac(m):
    """Use only the unadjusted prior's AC state to approximate prior flows."""
    import expansion_point_check as ep
    filename=CACHE/f'jac{m:02}.npz'
    if filename.exists():return
    z=ep.prior_jac(m)
    np.savez(filename,**{k:z[k] for k in ['H','hrs','pred','buses','source_hash']})
    print('prior AC derivatives',m,len(z['hrs']),flush=True)
if __name__=='__main__':
    with ProcessPoolExecutor(max_workers=5) as pool:list(pool.map(runjac,range(1,13)))
