"""Recompute each Stage 1 AC derivative and solve the archived unit QP at lambda=1."""

from base import *
from replay_ac import export, replay
import time

TAG = sys.argv[1]
END = {"fit": "units", "control": "units0", "transfer": "units1"}[TAG]
C = CACHE / END


class ReadWrite:
    """Use the archived driver in a disjoint output tree."""

    def __truediv__(self, child):
        p = Path(child)
        if str(child) == "plans/spatial.npz":
            return O / p
        if p.name == "curve_link.mat":
            return CACHE / f"{TAG}.mat"
        if child == "monthly":
            return self
        if p.name.startswith("curve_link_") and p.suffix == ".mat":
            return CACHE / p.name.replace("curve_link_", f"{TAG}_ac_")
        if p.name in ["anchors.npz", "rates.csv"]:
            return O / "cems" / p
        return C / p


def setup():
    import proposal, cems_plan

    assert (
        sha(SRC / "proposal.py")
        == "b3b00c56b4609f07bdd83c0f6db3a6f16a22f3c11142a8a88b9aff7e6ffabb0f"
    )
    assert (
        sha(SRC / "cems_plan.py")
        == "093ce30f72db7673a604175d9aede6325e8842b0a05d27b7ac96b557c4905cfe"
    )
    cems_plan.O2 = cems_plan.C = proposal.O2 = ReadWrite()
    cems_plan.BASE = CACHE / f"{TAG}.mat"
    return proposal, cems_plan


def prepare():
    for sub in ["jac", "qp"]:
        (C / sub).mkdir(exist_ok=True, parents=True)
    _, engine = setup()
    (CACHE / f"{TAG}.json").write_text(json.dumps(dict(plan=sha(CACHE / f"{TAG}.mat"))))
    engine.prepare()


def run(m):
    proposal, engine = setup()
    src = CACHE / f"{TAG}_ac_{m:02}.mat"
    start = time.time()
    while not src.is_file() or src.stat().st_size < 10_000_000:
        if time.time() - start > 600:
            raise TimeoutError(src)
        time.sleep(2)
    time.sleep(0.8)
    assert (
        loadmat(src, simplify_cells=True, variable_names=["hash"])["hash"]
        == json.loads((CACHE / f"{TAG}.json").read_text())["plan"]
    )
    proposal.work((m, "curve_link"))
    return engine.monthly((m, "redispatch", 1.0, "cuts"))


def pack():
    z, u, d, b = data()
    g = float(z["gamma"])
    x = loadmat(CACHE / f"{TAG}.mat", simplify_cells=True)
    new = x["pg"] / g
    a = np.load(C / "data.npz")
    rows = a["rows"]
    old = a["x"]
    check(new[:, rows], old)
    seen = np.zeros(len(new), bool)
    for m in range(1, 13):
        r = np.load(C / f"qp/redispatch_{m:02}.npz")
        ix = r["ix"]
        check(ix, np.flatnonzero(z["eligible"] & (z["month"] == m)))
        seen[ix] = True
        new[np.ix_(ix, rows)] = r["pg"]
        for k in set(a["pid"]) - {0}:
            check((r["pg"] - old[ix])[:, a["pid"] == k].sum(), 0)
    assert np.array_equal(seen, z["eligible"])
    check(new.sum(1), x["pg"].sum(1) / g)
    assert (new[:, rows] - a["hi"]).max() < 1.0e-6 and (a["lo"] - new[:, rows]).max() < 1.0e-6
    ix = np.where(seen[:-1] & seen[1:])[0] + 1
    v = new[:, rows]
    diff = v[ix] - v[ix - 1]
    margin = (a["cap"][ix] - a["cap"][ix - 1]) * a["nuclear"]
    err = abs(diff) - np.maximum(a["rate"], margin * np.sign(diff))
    assert len(ix) == 8568 and err.max() < 1.0e-6
    print("Stage 2 monthly, capacity and ramp checks passed", len(ix), err.max())
    export(END, new, x["load_delta"] / g, x["ext_delta"] / g, x["pumps"] / g)


if __name__ == "__main__":
    if "pack" not in sys.argv:
        prepare()
        with ProcessPoolExecutor(max_workers=4) as pool:
            for row in pool.map(run, range(1, 13)):
                print(row, flush=True)
    pack()
