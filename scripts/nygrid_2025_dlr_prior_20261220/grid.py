"""Paired Stage 1 and Stage 2 line currents. Model amperes are not rescaled."""

from pathlib import Path
import json, hashlib, sys
import numpy as np
import pandas as pd
from scipy.io import loadmat

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "output" / HERE.name
CACHE = ROOT / "tmp" / HERE.name
EXP = "nygrid_2025_independent_20261219"
EARLY = ROOT / "tmp" / EXP
SRC = ROOT / "output" / EXP
DLR = ROOT / "output/nygrid_2025_dlr_relaxed_20261216"
sys.path.insert(0, str(ROOT / "scripts" / DLR.name))
import dlr

STAGES = dict(
    original=("control", "units0"), transfer=("transfer", "units1"), independent=("fit", "units")
)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def close(x, y, tol=1.0e-6):
    assert np.isfinite(x).all() and np.isfinite(y).all()
    np.testing.assert_allclose(x, y, atol=tol, rtol=0)


def extract():
    OUT.mkdir(exist_ok=True, parents=True)
    d, meta, count = dlr.inventory()
    z = np.load(ROOT / "output/nygrid_2025_joint_energy_20261216/data/schedule.npz")
    hours = np.flatnonzero(z["eligible"]) + 1
    assert len(hours) == 8651
    a = pd.read_csv(DLR / "research/static/overhead_inventory.csv")
    # Use stable parent IDs. The time-varying numerical row is looked up for each state.
    parents = np.array(sorted(set.intersection(*[set(g.parent) for _, g in a.groupby("state")])))
    assert len(parents) == 84
    a = a[a.parent.isin(parents)].copy()
    assert a.groupby("parent").reference_cap_A.nunique().max() == 1
    assert a.groupby("parent").hot_cap_A.nunique().max() == 1
    ids = pd.Index(parents)
    info = a[a.state == 1].drop_duplicates("parent").set_index("parent").loc[parents]
    assert sum(info.kV >= 230) == 50
    fields = [
        "source",
        "destination",
        "kV",
        "circuits",
        "bundle",
        "material",
        "reference_cap_A",
        "warm_cap_A",
        "hot_cap_A",
    ]
    info[fields].to_csv(OUT / "corridors.csv")
    upstream = pd.read_csv(SRC / "matched.csv.gz")
    N = len(hours)
    allcurr = {}
    assert len(upstream[upstream.case.eq("P32")]) == N
    state_lookup = {}
    for k, (structure, br, parent, rows, ratings) in enumerate(d, 1):
        inv = a[a.state == k].sort_values("row")
        rb = inv.row.to_numpy() - 1
        i = ids.get_indexer(inv.parent)
        assert np.all(i >= 0) and np.isin(rb, rows).all() and np.array_equal(parent[rb], parents[i])
        close(inv.reference_cap_A.values, ratings["ref"][pd.Index(rows).get_indexer(rb)])
        tbl = pd.read_csv(DLR / f"plans/limits{k}_terminal_current_limits.csv").set_index(
            "branch_row"
        )
        limits = tbl.reindex(inv.row).fillna(np.inf).values
        assert (limits > 0).all()
        bus = pd.Index(structure["bus"][:, 0])
        i1 = bus.get_indexer(br[rb, 0])
        i2 = bus.get_indexer(br[rb, 1])
        assert min(i1.min(), i2.min()) >= 0
        state_lookup[k] = (
            rb,
            i,
            br[rb, 2],
            structure["from_current_base_A"][rb],
            limits,
            np.where(br[rb, 5] > 0, br[rb, 5], np.inf),
            i1,
            i2,
        )
    records = []
    for label, pair in STAGES.items():
        for stage, tag in enumerate(pair, 1):
            dest = {field: np.zeros((N, len(ids))) for field in ["series", "terminal", "mva"]}
            upstream_case = upstream.loc[upstream.case.eq(tag)]
            assert np.array_equal(upstream_case.hour, hours)
            full = upstream_case.passed.values.astype(bool)
            seen = np.zeros(N, int)
            plan_hash = digest(EARLY / f"{tag}.mat")
            for month in range(1, 13):
                path = (
                    CACHE / f"{tag}_{month:02}.mat"
                    if stage == 2
                    else EARLY / f"{tag}_ac_{month:02}.mat"
                )
                h = loadmat(path, simplify_cells=True)
                assert h["hash"] == plan_hash
                ix = pd.Index(hours).get_indexer(h["hrs"])
                assert (ix >= 0).all() and np.array_equal(h["full"], full[ix])
                assert np.array_equal(upstream_case.network.values[ix], h["state"])
                seen[ix] += 1
                check = 0.0
                for k in np.unique(h["state"]):
                    loc = np.flatnonzero(h["state"] == k)
                    sub = ix[loc]
                    rb, i, r, ibase, cap, rate, fr, to = state_lookup[k]

                    def col(field):
                        return h[field][np.ix_(loc, rb)]

                    if stage == 2:
                        I = col("current")
                        F = col("ifr")
                        T = col("ito")
                        S = col("app")
                        residual = abs(100.0 * r * (I / ibase) ** 2 - col("loss"))
                        check = max(check, residual.max())
                        assert check < 1.0e-7
                    else:
                        p, q, pt, qt = [
                            col(f) for f in ["branchPF", "branchQF", "branchPT", "branchQT"]
                        ]
                        assert (p + pt).min() > -1.0e-7
                        I = np.sqrt(np.maximum(p + pt, 0) / (100.0 * r)) * ibase
                        sf = np.hypot(p, q)
                        st = np.hypot(pt, qt)
                        S = np.maximum(sf, st)
                        F = sf * ibase / (100 * h["VMall"][np.ix_(loc, fr)])
                        T = st * ibase / (100 * h["VMall"][np.ix_(loc, to)])
                        # Remove capacitive current independently at the sending end.
                        vm = h["VMall"][np.ix_(loc, fr)]
                        qseries = q / 100.0 + d[int(k) - 1][1][rb, 4] * 0.5 * vm**2
                        check = max(
                            check,
                            abs((I / ibase) ** 2 - ((p / 100.0) ** 2 + qseries**2) / vm**2).max(),
                        )
                        assert check < 1.0e-7
                    for field, val in [
                        ("series", I),
                        ("terminal", np.maximum(F / cap[:, 0], T / cap[:, 1])),
                        ("mva", S / rate),
                    ]:
                        assert np.isfinite(val).all()
                        np.maximum.at(dest[field], (sub[:, None], i), val)
                error = h["err"].max(0) if stage == 2 else np.zeros(3)
                records.append(
                    dict(
                        case=tag,
                        stage=stage,
                        month=month,
                        hours=len(ix),
                        passed=full[ix].sum(),
                        plan_sha256=plan_hash,
                        max_consistency_error=check,
                        replay_import_MW=error[0] if stage == 2 else np.nan,
                        replay_flow_MW=error[1] if stage == 2 else np.nan,
                        replay_vm_pu=error[2] if stage == 2 else np.nan,
                    )
                )
            assert (seen == 1).all()
            allcurr[tag + "_pass"] = full
            for field, val in dest.items():
                allcurr[tag + "_" + field] = val
            print(label, tag, N, full.sum(), "peak A", dest["series"].max(), flush=True)
    np.savez(
        CACHE / "flows.npz",
        parent=parents,
        hour=hours,
        month=z["month"][hours - 1],
        utc=z["utc"][hours - 1],
        **allcurr,
    )
    pd.DataFrame(records).to_csv(OUT / "replay_checks.csv", index=False)
    # Keep the headline Stage 2 currents in model A for an independent check.
    keep = info.kV.values >= 230
    np.savez_compressed(
        OUT / "series_A.npz",
        parent=parents[keep],
        hour=hours,
        utc=z["utc"][hours - 1],
        **{tag: allcurr[tag + "_series"][:, keep].astype("f4") for _, tag in STAGES.values()},
        passed=np.logical_and.reduce([allcurr[tag + "_pass"] for _, tag in STAGES.values()]),
    )


if __name__ == "__main__":
    extract()
