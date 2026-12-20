"""Compare conductor-only, terminal and equipment constraints in the fixed AC states."""

from grid import OUT, CACHE, STAGES, SRC, dlr, close, digest
import json
import pandas as pd
import numpy as np


def limit(seg, T, wind, angle, irradiance):
    """Adapt the local heat balance. Wind angle affects forced convection only."""
    t = seg.temperature_max_c
    d = seg.diameter_m
    film = (T + t) / 2
    dt = t - T
    assert np.all(dt > 0) and np.all(wind >= 0)
    rho = 101325 / (287.058 * (film + 273.15))
    re = d * wind * rho / (1.458e-6 * (film + 273.15) ** 1.5 / (film + 383.4))
    k = 0.02424 + 7.477e-5 * film - 4.407e-9 * film**2
    phi = np.arccos(np.minimum(1, abs(np.cos(np.deg2rad(angle)))))
    K = 1.194 - np.cos(phi) + 0.194 * np.cos(2 * phi) + 0.368 * np.sin(2 * phi)
    natural = 3.645 * np.sqrt(rho) * d**0.75 * dt**1.25
    forced = K * np.maximum(1.01 + 1.35 * re**0.52, 0.754 * re**0.6) * k * dt
    rad = np.pi * d * seg.emissivity * 5.67e-8 * ((t + 273.15) ** 4 - (T + 273.15) ** 4)
    q = np.maximum(natural, forced) + rad - seg.absorptivity * d * irradiance
    r = seg.r_ac75_ohm_per_m
    if t != 75:
        r += (seg.r_ac200_ohm_per_m - r) * (t - 75) / 125
    assert np.min(q) > 0 and r > 0
    return np.sqrt(q / r) * seg.circuits * seg.bundle_count


def ratings(p, utc, ix, meta):
    w = dict(np.load(OUT / "weather.npz"))
    assert np.array_equal(w["utc"][ix], utc)
    pos = pd.Index(w["parent"]).get_indexer(p)
    assert min(pos) >= 0
    shape = (len(ix), len(p))
    rates = {
        k: np.broadcast_to(meta[f"{k}_cap_A"].values, shape) for k in ["reference", "warm", "hot"]
    }
    configs = {"reference": (25.0, 0.6096), "warm": (35.0, 0.6096), "hot": (40.0, 0.2)}
    seg = pd.read_csv(dlr.S / "pre_may_thermal_segments.csv")
    # Four dated states, identical thermal records and identical materials
    # across series sections for each of the 50 stable corridors.
    fields = [
        "temperature_max_c",
        "circuits",
        "bundle_count",
        "r_ac75_ohm_per_m",
        "diameter_m",
        "absorptivity",
        "emissivity",
        "r_ac200_ohm_per_m",
    ]
    for state in dlr.STATES:
        a = pd.read_csv(dlr.S / f"{state}_thermal_segments.csv")
        a = a[a.original_parent_row.isin(p)]
        assert set(a.original_parent_row) == set(p)
        for k in fields:
            assert a.groupby("original_parent_row")[k].nunique(dropna=False).max() == 1
        ref = (
            seg.drop_duplicates("original_parent_row")
            .set_index("original_parent_row")
            .loc[p, fields]
        )
        assert (
            a.drop_duplicates("original_parent_row")
            .set_index("original_parent_row")
            .loc[p, fields]
            .equals(ref)
        )
    for name in ["weather", "half_wind"]:
        rates[name] = np.zeros(shape)
    for j, parent in enumerate(p):
        row = seg[seg.original_parent_row == parent].iloc[0]
        for name, (T, v) in configs.items():
            close(limit(row, T, v, 90.0, 1000.0), rates[name][0, j])
        grid = w["grid_index"][pos[j]]
        T, V, D, G = [w[f][grid][:, ix] for f in ["temp", "wind", "wdir", "ghi"]]
        for name, fac in [("weather", 1.0), ("half_wind", 0.5)]:
            A = limit(row, T, V * fac, D - w["bearing"][pos[j]], G)
            rates[name][:, j] = A.min(0)
    return rates


def summarize():
    f = dict(np.load(CACHE / "flows.npz"))
    meta = pd.read_csv(OUT / "corridors.csv").set_index("parent")
    keep = (meta.kV >= 230).values
    p = f["parent"][keep]
    N = len(p)
    assert np.array_equal(p, meta.index[keep]) and N == 50
    meta = meta.loc[p]
    ix = f["hour"] - 1
    rates = ratings(p, f["utc"], ix, meta)
    np.savez_compressed(
        OUT / "ratings_A.npz",
        hour=f["hour"],
        parent=p,
        weather=rates["weather"].astype("f4"),
        half_wind=rates["half_wind"].astype("f4"),
    )
    full = np.logical_and.reduce([f[x[1] + "_pass"] for x in STAGES.values()])
    assert full.sum() == 8434
    both = full & f["fit_pass"]
    sets = {
        "all": np.ones(len(ix), bool),
        "passing": full,
        "summer": np.isin(f["month"], [6, 7, 8]),
        "winter": np.isin(f["month"], [12, 1, 2]),
    }
    arm = [v[1] for v in STAGES.values()]
    I = np.stack([f[k + "_series"][:, keep] for k in arm])
    inc = np.stack([f[k + "_series"][:, keep] for k in ("fit", "units")])
    old = np.stack([f[k + "_series"][:, keep] for k in ("control", "transfer", "fit")])
    S = np.stack([f[k + "_mva"][:, keep] for k in arm])
    T = np.stack([f[k + "_terminal"][:, keep] for k in arm])
    A = np.ptp(I, axis=0)
    obs = pd.read_csv(SRC / "matched.csv.gz")
    gates = list(obs.columns[3:10])
    flows = np.stack([obs[obs.case == k][gates].values for k in arm])
    truth = obs[obs.case.eq("P32")][gates].values
    for tag in arm:
        assert np.array_equal(obs.loc[obs.case == tag, "utc"], f["utc"])
    residual = abs(flows - truth).mean(2)
    summaries = []
    lines = []
    switch = []
    rank = []
    coupling = []
    for key, R in rates.items():
        ratio = I / R
        for season, ms in sets.items():
            x = ratio[:, ms, :]
            for a, name in enumerate(STAGES.keys()):
                y = x[a]
                base = I[a, ms] / rates["reference"][ms]
                eff = np.maximum(y, np.maximum(S[a, ms], T[a, ms]))
                hr, col = np.unravel_index(y.argmax(), y.shape)
                top = p[y.max(0).argsort()[::-1][:5]]
                summaries.append(
                    dict(
                        period=season,
                        case=name,
                        weather=key,
                        hours=len(y),
                        peak_parent=p[col],
                        peak_ratio=y.max(),
                        peak_utc=f["utc"][ms][hr],
                        above80_any=(y >= 0.8).any(1).sum(),
                        excess_any=(y > 1.0).any(1).sum(),
                        excess_line_hours=(y > 1.0).sum(),
                        max_terminal=T[a, ms].max(),
                        max_MVA=S[a, ms].max(),
                        combined_excess_hours=(eff > 1).any(1).sum(),
                        relieved_from_reference=((base > 1) & (eff <= 1)).sum(),
                        added_to_reference=((base <= 1) & (y > 1)).sum(),
                        top5=" ".join(map(str, top)),
                    )
                )
            for threshold in [0.80, 1.0]:
                flag = x >= threshold if threshold < 1 else x > threshold
                diff = np.ptp(flag.astype(int), axis=0) > 0
                dis = diff.sum(0)
                switch.append(
                    dict(
                        period=season,
                        weather=key,
                        threshold=threshold,
                        changed_hours=diff.any(1).sum(),
                        changed_line_hours=diff.sum(),
                        affected_parents=(dis > 0).sum(),
                        unanimous_flags=flag.all(0).sum(),
                        union_flags=flag.any(0).sum(),
                        worst_parent=p[dis.argmax()] if dis.max() else None,
                        disputed_count=dis.max(),
                    )
                )
        for i, parent in enumerate(p):
            y = ratio[2, :, i]
            temp = I[2, :, i]
            flag = ratio[:, :, i] > 1
            lines.append(
                dict(
                    parent=parent,
                    name=meta.loc[parent, "source"] + " - " + meta.loc[parent, "destination"],
                    weather=key,
                    original_peak=ratio[0, :, i].max(),
                    transfer_peak=ratio[1, :, i].max(),
                    independent_peak=y.max(),
                    max_independent_A=temp.max(),
                    eligible_peak=y[full].max(),
                    exceed_original=flag[0].sum(),
                    exceed_transfer=flag[1].sum(),
                    exceed_independent=flag[2].sum(),
                    p95_spread_A=np.quantile(A[:, i], 0.95),
                    max_spread_A=A[:, i].max(),
                    max_spread_ppt=100 * np.ptp(ratio[:, :, i], axis=0).max(),
                    disputed_hours=(flag.any(0) & ~flag.all(0)).sum(),
                    same_corr_spearman=pd.Series(temp).corr(pd.Series(R[:, i]), method="spearman")
                    if key == "weather"
                    else None,
                    capacity_min_A=R[:, i].min(),
                    capacity_median_A=np.median(R[:, i]),
                    capacity_max_A=R[:, i].max(),
                    peak_loading_limit_A=R[y.argmax(), i],
                    peak_loading_current_A=temp[y.argmax()],
                    peak_utc=f["utc"][y.argmax()],
                )
            )
    for label, x, ok in [
        ("stage2_priors", I, full),
        ("stage1_priors", old, np.logical_and.reduce([f[t[0] + "_pass"] for t in STAGES.values()])),
        ("stage1_to_2", inc, both),
    ]:
        for sample, valid in [("all", sets["all"]), ("common_pass", ok)]:
            spread = np.ptp(x[:, valid], axis=0)
            for i, parent in enumerate(p):
                v = spread[:, i]
                rank.append(
                    dict(
                        comparison=label,
                        sample=sample,
                        parent=parent,
                        name=meta.loc[parent, "source"] + " - " + meta.loc[parent, "destination"],
                        hours=len(v),
                        mean_A=v.mean(),
                        p95_A=np.quantile(v, 0.95),
                        peak_A=v.max(),
                        peak_hour=f["hour"][valid][v.argmax()],
                        p95_loading_range_ppt=100
                        * np.quantile(v / rates["weather"][valid, i], 0.95),
                    )
                )
    # Paired association of residual error with line-current sensitivity.
    for name, ms in [("all", sets["all"]), ("common_pass", full)]:
        for a, aa in enumerate(arm):
            for b in range(a):
                D = abs(I[a, ms] - I[b, ms])
                L = abs(flows[a, ms] - flows[b, ms])
                Q = abs(residual[a, ms] - residual[b, ms])
                for i in [None, *np.where(np.isin(p, [44, 46, 72, 391]))[0]]:
                    v = D.max(1) if i is None else D[:, i]
                    coupling.append(
                        dict(
                            sample=name,
                            case_a=aa,
                            case_b=arm[b],
                            metric="network_max" if i is None else str(p[i]),
                            hours=len(v),
                            mean_current_gap_A=v.mean(),
                            p95_current_gap_A=np.quantile(v, 0.95),
                            max_current_gap_A=v.max(),
                            spearman_absolute_MAE_change=pd.Series(v).corr(
                                pd.Series(Q), method="spearman"
                            ),
                            spearman_mean_abs_flow_gap=pd.Series(v).corr(
                                pd.Series(L.mean(1)), method="spearman"
                            ),
                        )
                    )
    for name, rows in [
        ("annual_season", summaries),
        ("threshold", switch),
        ("by_line", lines),
        ("spread", rank),
        ("association", coupling),
    ]:
        pd.DataFrame(rows).to_csv(OUT / (name + ".csv"), index=False, lineterminator="\n")
    i = list(p).index(44)
    daily = pd.DataFrame(
        dict(
            hour=f["hour"],
            utc=f["utc"],
            all_operating_pass=full,
            original_A=I[0, :, i],
            transfer_A=I[1, :, i],
            independent_A=I[2, :, i],
            independent_stage1_A=inc[0, :, i],
            **{k + "_A": v[:, i] for k, v in rates.items()},
        )
    )
    daily.to_csv(OUT / "edic_clay.csv.gz", compression={"method": "gzip", "mtime": 0}, index=False)
    print(
        pd.DataFrame(summaries)
        .query("period=='all'")[
            [
                "case",
                "weather",
                "peak_parent",
                "peak_ratio",
                "above80_any",
                "excess_any",
                "excess_line_hours",
                "top5",
            ]
        ]
        .round(4)
        .to_string(index=False)
    )
    print(pd.DataFrame(switch).query("period=='all'").to_string(index=False))


if __name__ == "__main__":
    summarize()
