"""Common local archives. All powers in public MW unless indicated."""

import os, sys, json, hashlib
from pathlib import Path

for env in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS"):
    os.environ[env] = "1"
import numpy as np
import pandas as pd
from scipy.io import loadmat, savemat
from concurrent.futures import ProcessPoolExecutor

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
EXP = "nygrid_2025_observed_joint_20261216"
SRC = ROOT / "scripts" / EXP
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(Path(os.environ.get("TEMP", "/tmp")) / "nygrid_joint2025_deps_20261216"))
OUT = ROOT / "output" / HERE.name
CACHE = ROOT / "tmp" / HERE.name
OUT.mkdir(exist_ok=True, parents=True)
CACHE.mkdir(exist_ok=True, parents=True)
O = ROOT / "output" / EXP
J = O.parent / "nygrid_2025_joint_energy_20261216"
F = J / "data"
NAMES = [
    "Dysinger East",
    "West Central",
    "Total East",
    "Moses South",
    "Central East - VC",
    "UPNY-ConEd",
    "SPR/DUN-South",
]


def sha(file):
    with open(file, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def check(x, y, tol=1e-5):
    assert np.isfinite(x).all() and np.isfinite(y).all()
    np.testing.assert_allclose(x, y, rtol=0, atol=tol)


def data():
    return tuple(
        np.load(i)
        for i in (
            F / "schedule.npz",
            F / "unit.npz",
            O / "plans/spatial.npz",
            O / "plans/blocks.npz",
        )
    )


PREV = OUT.parent / "nygrid_2025_prior_test_20261219"
PREV_CACHE = CACHE.parent / PREV.name
from scipy.sparse import csr_matrix


def map_rows(ids, n):
    k = np.flatnonzero(ids >= 0)
    return csr_matrix((np.ones(len(k)), (k, ids[k])), shape=(len(ids), n))


def clamp_sum(y, upper, total):
    """Weighted capped simplex projection, diagonal variance proportional to capacity."""
    cap = np.maximum(0, upper)
    y = np.clip(y, 0, cap)
    lo = np.full(len(total), -1.0)
    hi = -lo
    for _ in range(38):
        mid = 0.5 * (lo + hi)
        q = np.clip(y + mid[:, None] * cap, 0, cap)
        low = q.sum(1) < total
        lo[low] = mid[low]
        hi[~low] = mid[~low]
    check(q.sum(1), total)
    return q


def adjust_units(pg, cap, delta):
    room = np.maximum(0, np.where(delta[:, None] > 0, cap - pg, pg))
    return np.clip(pg + room * (delta / np.maximum(1.0e-12, room.sum(1)))[:, None], 0, cap)
