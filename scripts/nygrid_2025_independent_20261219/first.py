"""Monthly first pass and relinearized spatial QPs, no archived P32-fit start.
Each arm uses its own prior center, boundary shares and unit allocation.
All arms share hourly sensitivities, operating screens and physical boxes.
"""

from base import *
from replay_ac import export
import importlib.util


def prepare(tag, seed):
    SCR = CACHE / tag
    SCR.mkdir(exist_ok=True)
    z, u, d, b = data()
    if seed == "locked":
        dl = np.zeros_like(d["load0"])
        dp = np.zeros_like(b["x"])
    else:
        center = np.load(CACHE / (seed + ".npy")) @ map_rows(b["gi"], len(b["bus"]))
        dp = center - b["x"]
        dl = np.load(CACHE / (seed + "_dl.npy"))
    check(dp.sum(1), 0)
    np.save(SCR / "center.npy", np.c_[dp, dl, np.zeros_like(d["ext0"])])
    savemat(
        SCR / "seam.mat",
        dict(load_delta=dl * float(z["gamma"]), load_bus=d["load_bus"]),
        oned_as="column",
    )
    # Do not edit the original solver, even in memory. A checked numerical
    # change to a scratch copy implements a nonzero center with the old boxes.
    src = SRC / "solve.py"
    assert sha(src) == "eadec8ba544ed78d28edd343ff725b82fdae3c03e9eaf8f3234527ef0410648f"
    text = src.read_text(encoding="utf8")

    def change(a, b):
        nonlocal text
        assert text.count(a) == 1, a
        text = text.replace(a, b)

    change(
        "jpath=O2/f'jac/{origin}_{mon:02d}.npz'",
        "jpath=Path(__file__).parents[1]/'jac'/f'{origin}_{mon:02d}.npz'",
    )
    change("link_path=O2/'plans/curve.mat'", "link_path=Path(__file__).with_name('seam.mat')")
    change(
        "prob=cb.DefaultSolver(P,np.zeros(P.shape[0]),A,y,cones,opt)",
        """center=np.load(Path(__file__).with_name('center.npy'))[ix]
    assert center.shape==lo.shape and (lo-center).max()<1e-5 and (center-up).max()<1e-5
    q=np.zeros(P.shape[0])
    q[:nf]=-P.diagonal()[:nf]*center.ravel()[use]/100
    prob=cb.DefaultSolver(P,q,A,y,cones,opt)""",
    )
    change(
        "dest=O2/f'qp/{arm}_{mon:02d}.npz'", "dest=Path(__file__).with_name(f'prior_{mon:02d}.npz')"
    )
    (SCR / "shifted.py").write_text(text, encoding="utf8")


class JacobianPaths:
    def __truediv__(self, key):
        k = Path(key)
        if key == "monthly":
            return self
        if k.name == "spatial.npz":
            return O / k
        if k.name == "locked.mat":
            return O / "plans/locked.mat"
        if k.name.startswith("locked_") and k.suffix == ".mat":
            return O / "monthly" / k.name
        if "jac" in k.parts:
            return CACHE / k
        if k.suffix == ".mat" and k.stem[-3:-2] == "_":
            return CACHE / (k.stem[:-3] + "_ac_" + k.stem[-2:] + ".mat")
        if k.suffix == ".mat":
            return CACHE / k.name
        raise ValueError(k)


def solve_month(info):
    import proposal

    tag, m = info
    warm = tag == "warm"
    origin = "locked" if warm else "warm"
    proposal.O2 = JacobianPaths()
    j = CACHE / "jac" / f"{origin}_{m:02d}.npz"
    source = proposal.O2 / "monthly" / f"{origin}_{m:02d}.mat"
    if not warm:
        import time

        for _ in range(130):
            if source.exists() and source.stat().st_size > 10_000_000:
                break
            time.sleep(1)
    if not j.exists() or str(np.load(j)["source_hash"]) != sha(source):
        proposal.work((m, origin))
    assert str(np.load(j)["source_hash"]) == sha(source)
    spec = importlib.util.spec_from_file_location("shifted", CACHE / tag / "shifted.py")
    variant = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(variant)
    return variant.solve((m, "direct" if warm else "curve_link", origin, 10.0, 22.0, 1.0, 0.02))


def assemble(tag, seed):
    SCR = CACHE / tag
    z, u, d, b = data()
    ok = z["eligible"]
    upper = u["upper"]
    x = b["x"].copy()
    dl = np.zeros_like(d["load0"])
    de = np.zeros_like(d["ext0"])
    for m in range(1, 13):
        q = np.load(SCR / f"prior_{m:02}.npz")
        ix = q["hours"]
        check(ix, np.flatnonzero(ok & (z["month"] == m)))
        x[ix] = q["gen"]
        dl[ix] = q["dl"]
        de[ix] = q["de"]
    for labels, delta in [(d["load_group"], dl), (d["ext_group"], de)]:
        for k in np.unique(labels):
            check(delta[:, labels == k].sum(1), 0)
    assert np.max(abs(dl[ok]) - 0.2 * d["load0"][ok]) < 1e-5
    assert np.max(abs(de[ok]) - np.minimum(0.12 * d["ext_cap"], 400.0)) < 1e-5
    p = (
        loadmat(F / "joint.mat", variable_names=["pg"])["pg"] / z["gamma"]
        if seed == "locked"
        else np.load(CACHE / (seed + ".npy"))
    )
    for k in range(x.shape[1]):
        ix = np.flatnonzero(b["gi"] == k)
        cap = upper[:, ix]
        if k >= x.shape[1] - 2:
            p[:, ix] = x[:, k, None] * cap / np.maximum(cap.sum(1)[:, None], 1.0e-14)
        else:
            p[:, ix] = adjust_units(p[:, ix], cap, x[:, k] - p[:, ix].sum(1))
    p[~ok] = u["combined"][~ok]
    check(p @ map_rows(b["gi"], len(b["bus"])), x)
    check(p[ok].sum(1), z["required"][ok])
    assert (abs(p) - upper).max() < 1.0e-6
    pumps = np.maximum(-x[:, -2:], 0)
    E = np.cumsum(z["eta"] * pumps - np.maximum(x[:, -2:], 0), axis=0)
    check(E[z["hour"] == 23], 0)
    assert E.min() > -1.0e-5 and (E - [12000, 2640]).max() < 1.0e-5
    for m in range(1, 13):
        use = z["month"] == m
        check(pumps[use].sum(0), z["ps_pump"][m - 1])
        check(np.maximum(x[use, -2:], 0).sum(0), z["ps_gross"][m - 1])
        for k in z["source_plant"]:
            sel = b["pid"] == k
            check((x[use][:, sel] - b["x"][use][:, sel]).sum(), 0)
    export(tag, p, dl, de, pumps)
    print("Stage 1 balances, bounds, storage and monthly energy passed")


if __name__ == "__main__":
    tag = sys.argv[1]
    seed = {"warm": "locked", "fit": "independent", "control": "locked", "transfer": "previous"}[
        tag
    ]
    (CACHE / "jac").mkdir(exist_ok=True)
    if "assemble" not in sys.argv:
        prepare(tag, seed)
        with ProcessPoolExecutor(max_workers=6) as pool:
            for row in pool.map(solve_month, [(tag, m) for m in range(1, 13)]):
                print(row, flush=True)
    assemble(tag, seed)
