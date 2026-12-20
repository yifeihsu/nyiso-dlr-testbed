# Reconstruction sensitivity for line-rating studies

See the [paired results and study design](../../output/nygrid_2025_dlr_prior_20261220/README.md). This diagnostic reads frozen schedules and does not modify their optimization objectives, upstream plans or model limits.

## Offline checks

From the repository root with Python 3.11+, NumPy, pandas, requests, and time-zone data, run the following. Matplotlib is required only to reproduce the plot.

```powershell
$s = 'scripts/nygrid_2025_dlr_prior_20261220'
python -B "$s/weather.py" --portable
python -B "$s/verify.py"
python -B "$s/figure.py"
```

The weather check validates UTC alignment and the stored input files. The second check recomputes all three Stage 2 max loadings, exceedances and warning counts on 50 common corridors at five ratings and four sample masks. It independently computes the month-by-hour permutation expectation for Edic–Clay using the rating CDF. The exported matrices are float32 for storage, while the original threshold tests use float64. The 80% threshold is a diagnostic. A conductor violation requires a ratio strictly above one.

## Full local replay

This requires the original Windows MATLAB and MATPOWER installation, SciPy, the upstream NYgrid research archives and untracked drivers. The three 2025 dispatch and AC caches live under `tmp/nygrid_2025_independent_20261219`, as described in the [prior reconstruction](../nygrid_2025_independent_20261219/README.md). The previous thermal driver and structure files must also be present. A fresh checkout alone cannot recreate the full simulation.

```powershell
python -B "$s/weather.py"
python -B "$s/run.py" 6
python -B "$s/grid.py"
python -B "$s/screen.py"
python -B "$s/pairing.py"
python -B "$s/figure.py"
python -B "$s/verify.py"
```

Use the frozen data for replication. In a separate working copy, `weather.py --fetch` can populate the data from raw cache or from the server. Online reanalysis archives can change.

- Stage 1 uses control, transfer and fit. Stage 2 uses units0, units1 and units, respectively. Each subsequent file associates these with original, cross-month and independent priors in that order.
- For Stage 1, active loss divided by resistance gives squared series current in per unit, verified against terminal P and Q with charging removed. For Stage 2, the solver recovers series and terminal currents from the detailed AC network. The active-loss identity independently checks the series current. The last column of replay_checks.csv gives the maximum voltage difference against the original Stage 2 result. The consistency error column uses squared per-unit current in Stage 1 and model MW of Joule loss in Stage 2.
- Each corridor's numerical sections share the same thermal material, temperature limit and configuration in this study's stable 50-line subset. The screening code checks this for all four topology states. It uses the largest series current on the corridor and the lowest sampled ampacity. Positive MVA limits and physical terminal currents are checked separately. Numerical interior section endpoints may lack terminal limits. A zero MVA field imposes no MVA limit.
- Weather-relative risk uses common hourly conditions for all priors. The permutation comparison is a diagnostic of weather/current co-occurrence and does not preserve serial dependence across days. Model amperes, ambient-temperature approximations and synthetic ratings cannot establish field ampacity or operating savings.
