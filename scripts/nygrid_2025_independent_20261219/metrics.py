"""Paired AC and chronological diagnostics. All reported power is public MW."""

from base import *

LEGACY = ["locked"]
CASES = [
    "locked",
    "previous",
    "p0",
    "independent",
    "control",
    "transfer",
    "fit",
    "units0",
    "units",
    "p1",
    "units1",
]
PAIRS = [
    ("prior_original", "locked", "independent"),
    ("prior_transfer", "previous", "independent"),
    ("stage1_original", "control", "fit"),
    ("stage1_transfer", "transfer", "fit"),
    ("stage2_original", "units0", "units"),
    ("stage2_transfer", "units1", "units"),
]


def plan(tag):
    return O / f"plans/{tag}.mat" if tag in LEGACY else CACHE / f"{tag}.mat"


def ac_file(tag, m):
    return O / f"monthly/{tag}_{m:02d}.mat" if tag in LEGACY else CACHE / f"{tag}_ac_{m:02d}.mat"


def months(m):
    return [
        ("annual", np.ones(len(m), bool)),
        ("winter", np.isin(m, [12, 1, 2])),
        ("summer", np.isin(m, [6, 7, 8])),
    ] + [(f"month{k:02}", m == k) for k in range(1, 13)]


def ac(tag, z, d):
    h = sha(plan(tag))
    rows = []
    if tag == "previous":
        # Prior AC from the previous published matched archive. The schedule was independently restored from its saved unit columns.
        full = pd.read_csv(PREV / "matched.csv.gz")
        previous = full[full.case.eq("both")].copy()
        previous["case"] = "previous"
        check(previous.hour.to_numpy(), np.flatnonzero(z["eligible"]) + 1)
        assert np.array_equal(previous.utc, z["utc"][z["eligible"]])
        check(full[full.case.eq("P32")][NAMES].values, d["target"][z["eligible"]], 1.0e-5)
    for month in [] if tag == "previous" else range(1, 13):
        f = ac_file(tag, month)
        a = loadmat(
            f,
            simplify_cells=True,
            variable_names=["hrs", "state", "full", "solved", "pred", "audit", "hash", "plan_hash"],
        )
        assert a.get("hash", a.get("plan_hash")) == h
        ix = a["hrs"] - 1
        check(ix, np.flatnonzero(z["eligible"] & (z["month"] == month)))
        assert a["solved"].all(), ("Review nonconvergence before scoring", tag, month)
        aud = a["audit"]
        if tag in LEGACY:
            aud = aud[:, [0, 1, 4, 5, 11, 13, 14]]
        assert np.max(aud[:, :2]) < 1.0e-5 and np.isfinite(a["pred"]).all()
        rows.append(
            pd.DataFrame(
                np.c_[ix + 1, a["state"], a["full"], aud, a["pred"]],
                columns=[
                    "hour",
                    "network",
                    "passed",
                    "P_residual",
                    "Q_residual",
                    "Q_excess",
                    "voltage_excess",
                    "equipment_excess",
                    "Vmin",
                    "Vmax",
                    *NAMES,
                ],
            )
        )
    t = previous.reset_index(drop=True) if tag == "previous" else pd.concat(rows, ignore_index=True)
    ix = t.hour.astype(int).to_numpy() - 1
    if tag != "previous":
        t.insert(1, "utc", z["utc"][ix])
        t.insert(0, "case", tag)
    t[["hour", "network", "passed"]] = t[["hour", "network", "passed"]].astype(int)
    err = t[NAMES].values - d["target"][ix]
    report = []
    for name, keep in months(z["month"][ix]):
        e = err[keep]
        for j, key in enumerate(NAMES + ["All seven"]):
            y = e[:, j] if j < 7 else e.ravel()
            report.append(
                dict(
                    case=tag,
                    period=name,
                    gate=key,
                    hours=len(e),
                    N=len(y),
                    MAE=abs(y).mean(),
                    RMSE=(y @ y / len(y)) ** 0.5,
                    bias=y.mean(),
                    p95=np.quantile(abs(y), 0.95),
                    WAPE=100
                    * abs(y).sum()
                    / abs(d["target"][ix[keep]][:, j] if j < 7 else d["target"][ix[keep]]).sum(),
                    passed=t.passed[keep].sum(),
                    V_fail=(t.voltage_excess[keep] > 1.0e-7).sum(),
                    Q_fail=(t.Q_excess[keep] > 1.0e-5).sum(),
                    equipment_MVA_fail=(t.equipment_excess[keep] >= 1.0e-4).sum(),
                    V_min=t.Vmin[keep].min(),
                    V_max=t.Vmax[keep].max(),
                )
            )
    t["hour_MAE"] = abs(err).mean(1)
    return pd.DataFrame(report), t


def schedule(tag, z):
    f = loadmat(plan(tag), variable_names=["pg", "load_delta", "ext_delta"], simplify_cells=True)
    return [f[k] / float(z["gamma"]) for k in ["pg", "load_delta", "ext_delta"]]


def audit(tag, z, u, d, b, a, cap, spec):
    p, l, e = schedule(tag, z)
    ok = z["eligible"]
    idx = np.flatnonzero(ok)
    m = z["month"]
    q = np.flatnonzero(ok[1:] & ok[:-1]) + 1
    q3 = q[(q >= 2) & ok[q - 2]]
    assert len(q) == 8568 and len(q3) == 8486
    check(p[ok].sum(1), z["required"][ok])
    assert (abs(p) - cap).max() < 1.0e-5
    assert p[:, z["groupid"] >= 0].min() > -1e-5
    check(p[~ok], u["combined"][~ok])
    for cols, v in [("ext_group", e), ("load_group", l)]:
        for k in np.unique(d[cols]):
            check(v[ok][:, d[cols] == k].sum(1), 0)
    assert (abs(l[ok]) - 0.20 * d["load0"][ok]).max() < 1e-5
    assert (abs(e[ok]) - np.minimum(0.12 * d["ext_cap"], 400)).max() < 1e-5
    corrected = d["ext0"][ok] + e[ok]
    assert corrected.min() > -1e-5 and (corrected - d["ext_cap"]).max() < 1e-5
    # Each plant has the same fixed-gap target as the archived feasible prior.
    btot = p @ map_rows(b["gi"], len(b["bus"]))
    for k in z["source_plant"]:
        by_hour = (btot[:, b["pid"] == k] - b["x"][:, b["pid"] == k]).sum(1)
        check(np.bincount(m, by_hour), 0)
    st = btot[:, -2:]
    soc = np.cumsum(np.maximum(-st, 0) * z["eta"] - np.maximum(st, 0), axis=0)
    assert soc.min() > -1e-5 and (soc - [12000, 2640]).max() < 1e-5
    check(soc[z["hour"] == 23], 0)
    for mon in range(1, 13):
        check(np.maximum(-st[m == mon], 0).sum(0), z["ps_pump"][mon - 1])
        check(np.maximum(st[m == mon], 0).sum(0), z["ps_gross"][mon - 1])
    fuel = btot.copy()
    fuel[:, -2:] = np.maximum(st, 0)
    fr = fuel @ map_rows(b["cat"], 7) - z["fuel"]
    fossil = np.where(u["unit_category"] < 3)[0]
    rr = spec["rows"]
    step = p[q][:, rr] - p[q - 1][:, rr]
    step_cap = (cap[q][:, rr] - cap[q - 1][:, rr]) * spec["nuclear"]
    exceed = abs(step) - np.maximum(spec["rate"], np.sign(step) * step_cap)
    if tag in ("units0", "units1", "units"):
        assert exceed.max() < 1.0e-5
    jump = abs(p[q][:, fossil] - p[q - 1][:, fossil]).max(1)
    up = p[q3 - 1][:, fossil] - p[q3 - 2][:, fossil]
    down = p[q3 - 1][:, fossil] - p[q3][:, fossil]
    flip = np.where(up * down > 0, np.minimum(abs(up), abs(down)), 0.0).max(1)
    net = a["net"]
    P = p @ map_rows(a["groupid"], net.shape[1])
    numeric = (a["quality"] == 1) & (net > 0)
    alpha = (l + d["load0"]) / z["load"][:, d["load_group"] - 1]
    rows = []
    for name, keep in months(m):
        sel = keep & ok
        mask = numeric & sel[:, None]
        g = P[mask] - net[mask]
        i = keep[q] & keep[q - 1]
        j = keep[q3] & keep[q3 - 1] & keep[q3 - 2]
        rows.append(
            dict(
                case=tag,
                period=name,
                CEMS_n=len(g),
                CEMS_MAE=abs(g).mean(),
                CEMS_RMSE=np.mean(g**2) ** 0.5,
                zero_runtime_TWh=P[(a["quality"] == 3) & (net == 0) & sel[:, None]].sum() / 1e6,
                P63_RMSE=np.mean(fr[sel] ** 2) ** 0.5,
                pairs=i.sum(),
                jumps=(jump[i] >= 300).sum(),
                reversals=(flip[j] >= 100).sum(),
                ramp_bad_pairs=(exceed[i].max(1) > 1e-5).sum(),
                share_max_pp=100 * abs(alpha[q[i]] - alpha[q[i] - 1]).max(),
            )
        )
    return pd.DataFrame(rows)


def shifts(z, pairs):
    rows = []
    for first, second in pairs:
        a = schedule(first, z)
        b = schedule(second, z)
        moves = np.column_stack([0.5 * abs(v - w).sum(1) for v, w in zip(a, b)])
        for label, ix in months(z["month"]):
            v = moves[ix & z["eligible"]].mean(0)
            rows.append(
                dict(
                    start=first,
                    end=second,
                    period=label,
                    generation_MW=v[0],
                    load_MW=v[1],
                    external_MW=v[2],
                )
            )
    return pd.DataFrame(rows)


def main():
    z, u, d, b = data()
    a = dict(np.load(O / "cems/anchors.npz"))
    spec = dict(np.load(CACHE / "units/data.npz"))
    cases = CASES
    cap = u["upper"]
    flows = []
    hours = []
    scores = []
    for tag in cases:
        if "--wait" in sys.argv and tag not in ("locked", "previous"):
            import time

            for attempt in range(250):
                if all(ac_file(tag, i).exists() for i in range(1, 13)):
                    time.sleep(0.7)
                    break
                time.sleep(2)
        v, h = ac(tag, z, d)
        flows.append(v)
        hours.append(h)
        scores.append(audit(tag, z, u, d, b, a, cap, spec))
        print(tag, "verified", flush=True)
    f = pd.concat(flows)
    h = pd.concat(hours, ignore_index=True)
    g = pd.concat(scores)
    assert len(h) == 8651 * len(cases) and h.groupby("hour").network.nunique().max() == 1
    r = f[f.gate == "All seven"].merge(g, on=["period", "case"])
    for tag, target in [("locked", 225.174744), ("previous", 194.534928)]:
        check(r[(r.case == tag) & (r.period == "annual")].MAE.values, target)
    moves = shifts(
        z,
        [
            ("locked", "control"),
            ("previous", "transfer"),
            ("independent", "fit"),
            ("control", "units0"),
            ("transfer", "units1"),
            ("fit", "units"),
            ("locked", "units0"),
            ("previous", "units1"),
            ("independent", "units"),
            ("units0", "units"),
            ("units1", "units"),
            ("locked", "independent"),
        ],
    )
    print(
        r[r.period == "annual"][
            [
                "case",
                "MAE",
                "RMSE",
                "passed",
                "CEMS_MAE",
                "P63_RMSE",
                "jumps",
                "reversals",
                "ramp_bad_pairs",
            ]
        ]
        .round(3)
        .to_string(index=False)
    )
    for fn, t in [("metrics", r), ("by_interface", f), ("movements", moves)]:
        t.to_csv(OUT / (fn + ".csv"), index=False)
    variants = []
    for role, i, j in PAIRS:
        left = h[h.case == i].reset_index(drop=True)
        right = h[h.case == j].reset_index(drop=True)
        assert left.utc.equals(right.utc)
        ix = left.hour.values - 1
        for label, k in months(z["month"][ix]):
            diff = right.hour_MAE[k] - left.hour_MAE[k]
            variants.append(
                dict(
                    comparison=role,
                    period=label,
                    mae_change=diff.mean(),
                    hours_better=int((diff < 0).sum()),
                    hours_worse=int((diff > 0).sum()),
                    gained_pass=int((right.passed[k] > left.passed[k]).sum()),
                    lost_pass=int((right.passed[k] < left.passed[k]).sum()),
                )
            )
    pd.DataFrame(variants).to_csv(OUT / "paired.csv", index=False)
    truth = pd.DataFrame(d["target"][z["eligible"]], columns=NAMES)
    truth.insert(0, "utc", z["utc"][z["eligible"]])
    truth.insert(0, "hour", np.flatnonzero(z["eligible"]) + 1)
    truth.insert(0, "case", "P32")
    pd.concat([truth, h]).to_csv(
        OUT / "matched.csv.gz",
        index=False,
        compression={"method": "gzip", "mtime": 0},
        float_format="%.12g",
    )


if __name__ == "__main__":
    main()
