"""Read-only replay of paired Stage 2 schedules using the project's local MATLAB installation."""

from concurrent.futures import ThreadPoolExecutor
import os, sys, subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CACHE = ROOT / "tmp" / HERE.name


def worker(months):
    cmd = f"addpath('scripts/{HERE.name}');recover([{' '.join(map(str, months))}]);"
    log = CACHE / f"job{months[0]}.log"
    with log.open("w") as out:
        proc = subprocess.run(
            ["matlab", "-wait", "-singleCompThread", "-batch", cmd],
            cwd=ROOT,
            stdout=out,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    print(log.read_text(errors="replace")[-800:], flush=True)
    proc.check_returncode()


if __name__ == "__main__":
    CACHE.mkdir(exist_ok=True, parents=True)
    jobs = int(sys.argv[1]) if len(sys.argv) > 1 else 6
    assert 1 <= jobs <= 12
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        list(pool.map(worker, [list(range(i, 13, jobs)) for i in range(1, jobs + 1)]))
