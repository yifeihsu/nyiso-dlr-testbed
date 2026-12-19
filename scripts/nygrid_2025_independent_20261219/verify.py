"""Check the exported numerical evidence without access to the original grid archive."""

from pathlib import Path
import numpy as np
import pandas as pd

out = Path(__file__).resolve().parents[2] / "output" / Path(__file__).parent.name
cases = [
    "locked",
    "previous",
    "p0",
    "p1",
    "independent",
    "control",
    "transfer",
    "fit",
    "units0",
    "units1",
    "units",
]
h = pd.read_csv(out / "matched.csv.gz")
r = pd.read_csv(out / "by_interface.csv")
g = pd.read_csv(out / "metrics.csv")
truth = h[h.case == "P32"].sort_values("hour")
names = list(truth.columns[3:10])
assert len(truth) == 8651 and truth.hour.is_unique and truth.utc.is_unique
assert len(h) == len(truth) * (len(cases) + 1)
assert len(names) == 7 and truth[names].notna().all().all()
# American Eastern hours are already pinned by the archive. Convert UTC explicitly.
month = pd.to_datetime(truth.utc, utc=True).dt.tz_convert("America/New_York").dt.month.to_numpy()
seasons = {"winter": [12, 1, 2], "summer": [6, 7, 8], "annual": range(1, 13)}
seasons.update({f"month{i:02}": [i] for i in range(1, 13)})


def near(a, b):
    np.testing.assert_allclose(a, b, rtol=0, atol=3e-5)


for case in cases:
    a = h[h.case == case].sort_values("hour")
    assert np.array_equal(a.utc, truth.utc) and np.array_equal(a.hour, truth.hour)
    x = a[names].to_numpy() - truth[names].to_numpy()
    assert np.isfinite(x).all() and a.passed.isin([0, 1]).all()
    s = r[r.case == case].set_index(["period", "gate"])
    for label, months in seasons.items():
        idx = np.isin(month, months)
        y = x[idx, :]
        for k, gate in enumerate(names + ["All seven"]):
            z = y[:, k] if k < 7 else y
            b = s.loc[(label, gate)]
            assert b.N == z.size and b.passed == a.passed.values[idx].sum()
            near([abs(z).mean(), np.mean(z**2) ** 0.5, z.mean()], [b.MAE, b.RMSE, b.bias])
        t = g[(g.case == case) & (g.period == label)].iloc[0]
        near([abs(y).mean(), np.mean(y**2) ** 0.5], [t.MAE, t.RMSE])
s = g.query("period=='annual'").set_index("case")
assert (s.hours == 8651).all() and (s.CEMS_n == 302002).all()
assert s.loc["units", "ramp_bad_pairs"] == 0 and s.loc["units", "pairs"] == 8568
for tag in ["units0", "units1", "units"]:
    assert s.loc[tag, "ramp_bad_pairs"] == 0 and s.loc[tag, "pairs"] == 8568
near(s.loc["locked", "P63_RMSE"], s.loc["independent", "P63_RMSE"])
q = pd.read_csv(out / "qp_checks.csv")
assert len(q) == 36 and q.step1.eq("Solved").all() and q.step2.eq("Solved").all()
assert q.step1_eq_MW.max() < 1e-5 and q.step2_balance_MW.max() < 1e-5 and q.ramp_error.max() < 1e-5
print("All 11 cases, 7 interfaces and 15 reporting periods verified from matched AC evidence.")
