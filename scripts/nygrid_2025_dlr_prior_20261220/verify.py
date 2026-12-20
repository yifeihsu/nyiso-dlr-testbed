"""Recompute the published line screens without MATLAB or private AC archives."""

import numpy as np
import pandas as pd
from pathlib import Path

R = Path(__file__).resolve().parents[2] / "output" / Path(__file__).parent.name
x = dict(np.load(R / "series_A.npz"))
c = dict(np.load(R / "ratings_A.npz"))
assert np.array_equal(x["hour"], c["hour"]) and np.array_equal(x["parent"], c["parent"])
assert len(x["parent"]) == 50 and x["passed"].sum() == 8434 and len(x["hour"]) == 8651
inv = pd.read_csv(R / "corridors.csv").set_index("parent").loc[x["parent"]]
assert inv.kV.min() >= 230 and inv.index.is_unique
q = pd.read_csv(R / "annual_season.csv").set_index(["period", "case", "weather"])
t = pd.read_csv(R / "threshold.csv").set_index(["period", "weather", "threshold"])
times = pd.to_datetime(x["utc"], utc=True).tz_convert("America/New_York")
limits = {key: inv[key + "_cap_A"].to_numpy()[None, :] for key in ["reference", "warm", "hot"]}
limits.update(weather=c["weather"], half_wind=c["half_wind"])
areas = {
    "all": np.ones(len(times), bool),
    "passing": x["passed"],
    "winter": times.month.isin([12, 1, 2]),
    "summer": times.month.isin([6, 7, 8]),
}
assert all(np.isfinite(v).all() and v.min() > 0 for v in limits.values())
for sample, mask in areas.items():
    for key, cap in limits.items():
        cases = []
        for label, tag in [
            ("original", "units0"),
            ("transfer", "units1"),
            ("independent", "units"),
        ]:
            ratio = (x[tag].astype(float) / cap)[mask]
            a = q.loc[sample, label, key]
            assert (
                abs(a.peak_ratio - ratio.max()) < 2e-6
                and a.peak_parent == x["parent"][ratio.max(0).argmax()]
            )
            assert int(a.excess_any) == int((ratio > 1.0).any(axis=1).sum())
            assert int(a.above80_any) == int((ratio >= 0.80).any(axis=1).sum())
            assert int(a.excess_line_hours) == int((ratio > 1.0).sum())
            cases.append(ratio)
        for cut in [0.8, 1]:
            flag = np.asarray(cases) >= cut if cut == 0.8 else np.asarray(cases) > cut
            y = t.loc[sample, key, cut]
            assert y.changed_line_hours == (flag.any(0) & ~flag.all(0)).sum()
            assert y.unanimous_flags == flag.all(0).sum()
d = pd.read_csv(R / "edic_clay.csv.gz")
i = np.flatnonzero(x["parent"] == 44).item()
np.testing.assert_allclose(d.independent_A, x["units"][:, i], rtol=0, atol=0.0002)
np.testing.assert_allclose(d.weather_A, c["weather"][:, i], rtol=0, atol=0.0003)
v = (
    pd.read_csv(R / "pairing.csv")
    .query("prior=='independent' and parent==44 and sample=='all'")
    .iloc[0]
)
# Independent CDF calculation rather than reusing the pairwise matrix.
n = 0.0
for k, g in d.groupby([times.month, times.hour]):
    a = g.weather_A.sort_values().values
    n += float(np.searchsorted(a, g.independent_A.to_numpy() / 0.80, side="right").sum()) / len(g)
assert abs(v.rematched_mean_ge80 - n) < 1.0e-8
checks = pd.read_csv(R / "replay_checks.csv")
assert checks.groupby("case").hours.sum().eq(8651).all() and len(checks) == 72
assert checks.max_consistency_error.max() < 1.0e-7
assert checks.replay_flow_MW.max() < 1.0e-6 and checks.replay_vm_pu.max() < 1.0e-8
print(
    "Verified 3 schedules x 50 lines x 8651 hours, 5 rating cases, 4 cohorts and the month-hour diagnostic."
)
