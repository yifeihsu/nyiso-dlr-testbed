"""Independent data construction. Never load a fitted interface schedule here."""

from base import *


def thermal():
    z, u, d, b = data()
    ok = z["eligible"]
    g = float(z["gamma"])
    upper = u["upper"]
    gid = z["groupid"]
    x = loadmat(F / "joint.mat", variable_names=["pg"])["pg"] / g
    A = np.load(O / "cems/anchors.npz")
    assert np.array_equal(A["gen_rows"], u["gen_rows"]) and np.array_equal(A["utc"], z["utc"])
    net = A["net"]
    ids = A["groupid"]
    bm = map_rows(b["gi"], len(b["bus"]))
    check(x @ bm, b["x"])
    # One net-output proxy per connected group. Cross-fuel groups enter once.
    # Move half the confidence-weighted distance, then restore every pool total.
    epa = x.copy()
    for group in range(net.shape[1]):
        rows = np.flatnonzero(ids == group)
        cap = upper[:, rows]
        p = x[:, rows]
        total = p.sum(1)
        target = np.clip(net[:, group], 0, cap.sum(1))
        step = np.where(
            np.isfinite(target) & ok, 0.5 * A["group_confidence"][group] * (target - total), 0.0
        )
        epa[:, rows] = adjust_units(p, cap, step)
    for k in range(56):
        rows = np.flatnonzero(gid == k)
        if not np.any(ids[rows] >= 0):
            continue
        epa[:, rows] = clamp_sum(epa[:, rows], upper[:, rows], x[:, rows].sum(1))
    epa[~ok] = x[~ok]
    assert np.all(u["unit_category"][ids >= 0] < 3)
    # Only plants with no active CEMS group can borrow a same-month thermal
    # shape. Annual-only A records have no trustworthy seasonal information.
    hist = pd.read_csv(OUT / "hydro_eia923_ny.csv")
    gr = pd.read_csv(O / "cems/groups.csv")
    free = (gid >= 0) & (gid < 3) & ~np.isin(u["plant"], gr.loc[gr.active, "plant_id"].values)
    ys = hist[(hist.year.isin([2023, 2024])) & hist.plant_id.isin(u["plant"][free])]
    mo = [f"m{i:02}" for i in range(1, 13)]
    ys = ys.copy()
    ys[mo] = ys[mo].apply(pd.to_numeric, errors="coerce")
    counts = []
    candidate = epa.copy()
    for plant in sorted(set(u["plant"][free])):
        w = ys.loc[ys.plant_id == plant]
        units = np.flatnonzero((u["plant"] == plant) & free)
        shares = []
        years = []
        for yr, h in w.groupby("year"):
            if not h.freq.isin(["AM", "M"]).all() or h[mo].isna().any().any():
                continue
            G = h[mo].sum().to_numpy().clip(0)
            if G.sum() < 1.0:
                continue
            shares.append(G / G.sum())
            years.append(str(yr))
        if not shares:
            continue
        ref = epa[:, units]
        total = ref.sum()
        if total <= 1:
            continue
        target = total * np.mean(shares, axis=0)
        for m in range(1, 13):
            k = (z["month"] == m) & ok
            # Limit magnitude of seasonal transfer. Keep intramonth shape.
            ratio = np.clip(target[m - 1] / max(ref[z["month"] == m].sum(), 1.0), 0.5, 1.5)
            coef = 0.25 * len(shares) / 2
            candidate[np.ix_(k, units)] = ref[k] * (1 + coef * (ratio - 1))
            counts.append(
                dict(
                    plant=plant,
                    years="+".join(years),
                    month=m,
                    historical_share=target[m - 1] / total,
                    weight=coef,
                    initial_multiplier=1 + coef * (ratio - 1),
                )
            )
    for k in range(3):
        ix = free & (gid == k)
        if ix.any():
            candidate[:, ix] = clamp_sum(candidate[:, ix], upper[:, ix], epa[:, ix].sum(1))
    candidate[~ok] = x[~ok]
    pd.DataFrame(counts).to_csv(OUT / "thermal_history.csv", index=False)
    print("historical thermal plant count", len(counts) // 12)
    print(
        "thermal CEMS movement, history increment",
        *[abs(q[ok]).sum(1).mean() / 2 for q in [epa - x, candidate - epa]],
    )
    np.save(CACHE / "thermal.npy", candidate - x)
    return x, candidate


def assemble():
    z, u, d, b = data()
    ok = z["eligible"]
    gid = z["groupid"]
    x, candidate = thermal()
    for label, groups in [("hydro", [3]), ("weather", [4, 5])]:
        delta = np.load(CACHE / (label + ".npy"))
        assert delta.shape == x.shape and np.isfinite(delta).all()
        check(delta[:, ~np.isin(gid, groups)], 0)
        check(delta[~ok], 0)
        print(label, abs(delta[ok]).sum(1).mean() / 2)
        candidate += delta
    cap = u["upper"]
    check(candidate[:, gid < 0], x[:, gid < 0])
    check(candidate[~ok], x[~ok])
    assert np.max(abs(candidate) - cap) < 1.0e-6 and np.min(candidate[:, gid >= 0]) > -1.0e-6
    # Preserve all original fuel pools, including the 43 monthly reports.
    bal = []
    for k in range(56):
        sel = gid == k
        residual = (candidate[:, sel] - x[:, sel]).sum(1)
        check(residual, 0, 1.0e-6)
        bal.append(
            dict(
                pool=k,
                plant=z["gpid"][k],
                fuel=z["gcat"][k],
                max_hourly_sum_change_MW=abs(residual).max(),
                mean_move_MW=0.5 * abs(candidate[ok][:, sel] - x[ok][:, sel]).sum(1).mean(),
            )
        )
    check(candidate[ok].sum(1), z["required"][ok], 1.0e-6)
    pd.DataFrame(bal).to_csv(OUT / "pool_checks.csv", index=False)
    dl = np.load(CACHE / "load.npy")
    assert dl.shape == d["load0"].shape and np.isfinite(dl).all()
    assert np.max(abs(dl[ok]) - 0.20 * d["load0"][ok]) < 1.0e-6
    check(dl[~ok], 0)
    for key in np.unique(d["load_group"]):
        check(dl[:, d["load_group"] == key].sum(1), 0)
    np.save(CACHE / "independent.npy", candidate)
    np.save(CACHE / "independent_dl.npy", dl)
    print("prior movement (MW)", *[0.5 * abs(t[ok]).sum(1).mean() for t in [candidate - x, dl]])
    from replay_ac import export

    pumps = loadmat(F / "joint.mat", variable_names=["pumps"])["pumps"] / z["gamma"]
    zeros = np.zeros_like(d["ext0"])
    for tag, p, l in [("p0", x, dl), ("p1", candidate, dl * 0.0), ("independent", candidate, dl)]:
        export(tag, p, l, zeros, pumps)


if __name__ == "__main__":
    if "thermal" in sys.argv:
        thermal()
    else:
        assemble()
