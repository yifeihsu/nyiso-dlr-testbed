"""Hourly co-occurrence diagnostic, not a forecast or optimization result."""

from grid import CACHE, OUT, SRC, STAGES, close
from pathlib import Path
import pandas as pd
import numpy as np


def main():
    data = dict(np.load(CACHE / "flows.npz"))
    meta = pd.read_csv(OUT / "corridors.csv")
    y = np.load(OUT / "ratings_A.npz")
    indices = pd.Index(data["parent"]).get_indexer(y["parent"])
    assert (indices >= 0).all()
    # Retain double precision for the threshold calculations.
    from screen import ratings

    rates = ratings(y["parent"], data["utc"], data["hour"] - 1, meta.iloc[indices])
    now = pd.to_datetime(data["utc"], utc=True).tz_convert("America/New_York")
    strata = now.month.to_numpy() * 24 + now.hour.to_numpy()
    valid = np.logical_and.reduce([data[k + "_pass"] for _, k in STAGES.values()])
    details = []
    stages = []
    stats = []
    R = rates["weather"]
    for name, (first, second) in STAGES.items():
        A = data[second + "_series"][:, indices]
        for stage, tag in [(1, first), (2, second)]:
            current = data[tag + "_series"][:, indices]
            for scenario, cap in rates.items():
                U = current / cap
                for period, ms in [
                    ("all", np.ones(len(A), bool)),
                    ("same_pass", valid & data[first + "_pass"]),
                ]:
                    J = U[ms]
                    idx = np.unravel_index(J.argmax(), J.shape)
                    stages.append(
                        dict(
                            prior=name,
                            stage=stage,
                            scenario=scenario,
                            period=period,
                            hours=ms.sum(),
                            max_loading=J.max(),
                            peak_parent=y["parent"][idx[1]],
                            hours_gt100=(J > 1.0).any(1).sum(),
                            hours_ge80=(J >= 0.80).any(1).sum(),
                            max_current_44_A=current[ms][:, y["parent"] == 44].max(),
                        )
                    )
        for period, ms in [("all", np.ones(len(A), bool)), ("passing", valid)]:
            expected = np.zeros((len(indices), 3))
            within = np.zeros_like(A)
            capres = np.zeros_like(A)
            # Expected exceedance count for a uniform permutation within each
            # local calendar month and hour of day. No sampling or random seed.
            for k in np.unique(strata):
                sub = ms & (strata == k)
                n = int(sub.sum())
                if not n:
                    continue
                c = A[sub]
                r = R[sub]
                within[sub] = c - c.mean(0)
                capres[sub] = r - r.mean(0)
                ratio = c[:, None, :] / r[None, :, :]
                for j, t in enumerate([0.8, 0.9, 1]):
                    expected[:, j] += ((ratio > t) if t == 1 else (ratio >= t)).sum((0, 1)) / n
            for j, parent in enumerate(y["parent"]):
                u = A[ms, j] / R[ms, j]
                corr = np.corrcoef(within[ms, j], capres[ms, j])[0, 1]
                details.append(
                    dict(
                        prior=name,
                        sample=period,
                        parent=parent,
                        hours=ms.sum(),
                        actual_ge80=int((u >= 0.8).sum()),
                        rematched_mean_ge80=expected[j, 0],
                        actual_ge90=int((u >= 0.9).sum()),
                        rematched_mean_ge90=expected[j, 1],
                        actual_gt100=int((u > 1).sum()),
                        rematched_mean_gt100=expected[j, 2],
                        within_month_clock_pearson=corr,
                        raw_pearson=np.corrcoef(A[ms, j], R[ms, j])[0, 1],
                    )
                )
        i = list(y["parent"]).index(44)
        q = R[:, i]
        x = A[:, i]
        for period, ms in [
            ("all", np.ones(len(A), bool)),
            ("summer", np.isin(now.month, [6, 7, 8])),
            ("winter", np.isin(now.month, [1, 2, 12])),
        ]:
            peakI = np.where(ms, x, -np.inf).argmax()
            peakU = np.where(ms, x / q, -np.inf).argmax()
            for metric, k in [("peak_series", peakI), ("peak_loading", peakU)]:
                stats.append(
                    dict(
                        prior=name,
                        period=period,
                        parent=44,
                        metric=metric,
                        local_time=now[k].isoformat(),
                        current_A=x[k],
                        conductor_limit_A=q[k],
                        loading=x[k] / q[k],
                        reference_loading=x[k] / rates["reference"][k, i],
                        lower_than_reference_hours=(q[ms] < rates["reference"][ms, i]).sum(),
                        above_terminal_4000A=(q[ms] > 4000).sum(),
                    )
                )
    for file, rows in [("pairing", details), ("stages", stages), ("peak_hours", stats)]:
        pd.DataFrame(rows).to_csv(OUT / (file + ".csv"), index=False, lineterminator="\n")
    print(pd.DataFrame(details).query("parent==44").round(4).to_string(index=False))
    print(
        pd.DataFrame(stages)
        .query("period=='all' and prior=='independent'")
        .round(4)
        .to_string(index=False)
    )


if __name__ == "__main__":
    main()
