# Independent 2025 demand and generation priors

The [study](../../output/nygrid_2025_independent_20261219/README.md) evaluates three priors on the same 148-bus equivalent. This directory contains only the new research branch of the analysis. The released model and previously computed schedules are unchanged.

## Reproduce the tables from the published records

Run these commands from the project root with Python 3.11+, NumPy, pandas and local time-zone data.

```powershell
$s = "scripts/nygrid_2025_independent_20261219"
python -B "$s/verify.py"
python -B "$s/tables.py"
```

The first command reconstructs all interface MAEs, RMSEs and signed biases from the exported paired hours. It also checks schedules' summary counters and QP receipts. The second creates the [seasonal tables](../../output/nygrid_2025_independent_20261219/seasonal.md) and flags the older protocol separately.

## Full run in the original Windows research checkout

This also requires the local simulation archives (some upstream inputs and drivers are untracked), the current MATLAB and MATPOWER installation, SciPy, requests, and the original Clarabel 0.11.1 environment. See `inputs.json` in the output folder. The below steps use frozen weather, EIA extracts and NYISO demand data. Do not refresh upstream vintages to reproduce these scores. All temporary plans and AC states are written under `tmp/nygrid_2025_independent_20261219`. On a fresh run, use an empty experiment cache or retain its byte-identical input arrays. The complete solver does not run from a clean checkout alone.

```powershell
$s = "scripts/nygrid_2025_independent_20261219"
foreach ($source in "load_prior","hydro_gen","weather_gen","build","export","previous") {
    python -B "$s/$source.py"
    if ($LASTEXITCODE -ne 0) { throw $source }
}
foreach ($arm in "p0","p1","independent") {
    python -B "$s/replay_ac.py" $arm 3
    if ($LASTEXITCODE -ne 0) { throw $arm }
}
foreach ($arm in "warm","control","fit","transfer") {
    python -B "$s/first.py" $arm
    if ($LASTEXITCODE -ne 0) { throw $arm }
    python -B "$s/replay_ac.py" $arm 4
    if ($LASTEXITCODE -ne 0) { throw $arm }
}
$targets = @{"control"="units0"; "fit"="units"; "transfer"="units1"}
foreach ($arm in "control","fit","transfer") {
    python -B "$s/second.py" $arm
    if ($LASTEXITCODE -ne 0) { throw $arm }
    python -B "$s/replay_ac.py" $targets[$arm] 4
    if ($LASTEXITCODE -ne 0) { throw $arm }
}
foreach ($step in "audit","metrics","verify","tables") {
    python -B "$s/$step.py"
    if ($LASTEXITCODE -ne 0) { throw $step }
}
```

## Input isolation and conventions

| Variant | Prior | Stage 1 | Stage 2 |
|---|---|---|---|
| Original prior | locked | control | units0 |
| Prior using other months' reconstructions | previous | transfer | units1 |
| Independent sources | independent | fit | units |

- The original and previous **prior** AC records are retained from the original archives. All six later schedules and their nonlinear AC records are new. The `p0` and `p1` runs isolate load-only and generation-only changes before fitting. They do not constitute standalone downstream optimizations.
- `build.py` reads the energy-only schedule and unit constraints. The spatial container includes P-32 targets but the independent prior uses only the original load baseline, its bus and zone index, external baseline, eligibility and other non-target fields. `previous.py` restores the cross-month comparator in its own files. It is unnecessary for the independent arm alone.
- The prior comparison isolates demand and generation within the same inherited topology, dated bounds, F/J engineering shares, external routing, equivalent reactive support, and corrected readout. These model conventions were developed in earlier work on the same system. Independent here means no other months' P-32 reconstruction supplied prior values. It does not imply independently measured bus states or a blind out-of-year test.
- `first.py warm` uses the archived unadjusted AC solution and recomputes monthly derivatives from it. A preliminary fit uses P-32 only within each target month. We relinearize at that common point. Each of the three Stage 1 QPs then replaces the center of the quadratic prior penalty, the soft month-boundary reference and the unit allocation. The original physical boxes and normalization scales stay fixed. The month-boundary target is the mean of two neighboring **prior** shares, never borrowed from another arm's fitted schedule. A byte-pinned scratch copy of the archived QP changes the linear term to −P times the shift in 100 MW coordinates, redirects its Jacobian, boundary and output paths, and leaves the source untouched.
- `second.py` maps the previous solver's path conventions to an isolated folder for each arm, rebuilds its own AC Jacobians, fixes its own load and interchange schedule, and applies the same CEMS weight and ramp rules. The hard-coded upstream filename label in the interface is mapped to each new Stage 1, verified by hashes. The temperature and generation proxies do not impose new voltage, reactive or thermal limits.
- The archived comparator table is separate because older runs used a P-32-informed start and fitted month boundaries. Monthly AC diagnostics include every source-eligible hour, including operating failures. Winter and summer are local January/February/December and June–August. Ramp tests span only adjacent valid UTC hours, including the 11 eligible month boundaries.

## Read the independent prior

Both replacement matrices store public MW in generator-by-hour order, using zero-based indices into the original 1,437 native unit columns. The arrays cover all 8,760 timestamps with the original 109 gap allocations preserved. Run this from the script directory in the research checkout.

```python
from base import *
z, u, d, b = data()
pg = loadmat(F/'joint.mat', variable_names=['pg'])['pg'] / z['gamma']
for name in ['dispatch', 'renewables']:
    a = np.load(OUT/f'prior_{name}.npz')
    assert str(a['joint_sha256']) == sha(F/'joint.mat')
    assert np.array_equal(a['utc'],z['utc'])
    pg[:,a['unit_index0']] = a['gen_mw'].T
a = np.load(OUT/'prior_load.npz')
assert str(a['spatial_sha256']) == sha(O/'plans/spatial.npz')
gross_load = d['load0'] + a['load_delta_mw'].T
```

The 28 bus loads retain the original 0.98 power factor. The MATLAB interface expects model-scale powers. The export script checks the saved columns against the actual input to the new AC runs.
