# Testing generation and load priors on the fixed 148-bus network

The [results and interpretation](../../output/nygrid_2025_prior_test_20261219/README.md) cover the same 8,651 eligible UTC hours in 2025. All reported active powers are on the public MW scale. This experiment leaves the original reconstruction and delivery pointer in place.

## Check the exported results

Run `python -B scripts/nygrid_2025_prior_test_20261219/verify.py` with NumPy, pandas and timezone data. This checks all 945 case-by-period-by-interface rows and 135 pooled rows against the exported hourly P-32 and AC values. It also checks the solver records. It does not need the large private working archive.

## Rebuild in the original local research environment

The simulation also needs the local archived project inputs and scripts referenced in `inputs.json`, the upstream MATPOWER model, MATLAB, the original Clarabel 0.11.1 Python environment, NumPy, pandas, and SciPy. The existing 2025 experimental working tree contains untracked dependencies. A clean checkout alone does not contain that archive. The MATLAB launcher is intended for Windows. From the project root, use a clean scratch directory for this experiment. All outputs and scratch files are isolated by the study directory name.

```powershell
$study = "scripts/nygrid_2025_prior_test_20261219"
python -B "$study/base.py"
python -B "$study/prior.py"
foreach ($arm in "epa","load","generation","both") {
    python -B "$study/replay_ac.py" $arm 4
}
python -B "$study/fit.py"
python -B "$study/replay_ac.py" fit 6
python -B "$study/units.py"
python -B "$study/replay_ac.py" units 6
python -B "$study/export_prior.py"
python -B "$study/audit.py"
python -B "$study/metrics.py"
python -B "$study/verify.py"
```

## Apply the saved prior

The output file `prior_columns.npz` stores 607 replacement generator columns and 28 load adjustments transposed for lossless compression. Generator indexing uses the column order of `joint.mat`. The archive also stores each MATPOWER generator row, bus ID, UTC timestamps, eligibility, scale and the two source hashes. Use the original four-region schedule and pumping records. The MATLAB replay takes model-scale values.

```python
from base import *
z, u, d, b = data()
a = np.load(OUT / 'prior_columns.npz')
assert a['joint_sha256'] == sha(F / 'joint.mat')
assert a['spatial_sha256'] == sha(O / 'plans/spatial.npz')
assert np.array_equal(a['utc'], z['utc'])
pg = loadmat(F / 'joint.mat', variable_names=['pg'])['pg'] / a['gamma']
pg[:, a['unit_index0']] = a['gen_mw'].T
load_mw = d['load0'] + a['load_delta_mw'].T
```

The first array contains all 1,437 native unit schedules in public MW. The second contains the 28 adjustable gross bus loads. Recompute their reactive demand at the inherited power factor. The 109 excluded hours retain the older allocation and do not enter the performance sample.

## Identification and implementation

- `base.py` evaluates archived unadjusted AC Jacobians for a screening diagnostic. `prior.py` does not use them or target-month P-32 values to construct priors. Its linear screen is distinct from the nonlinear AC comparison.
- `prior.py` pools CEMS units by their physical reporting crosswalk. It moves half the confidence-weighted distance toward the feasible group target, allocating increments by headroom and decrements by existing output. Each disconnected or cross-fuel observation contributes once. It then projects onto the previous 56 plant/fuel totals per hour. The capped-simplex projection clips its seed first, then uses a common capacity-scaled multiplier within each original pool. Zero-capacity units remain at zero.
- For the transferable component, the training schedules are the within-month spatial solution before the load-share boundary step. Training targets are within-zone load-share changes and bus-block redispatch from the original prior for non-reporting fossil and conventional hydro pools. For each cyclic pair of adjacent months, the other ten months supply the training hours. Features are an intercept, hour and annual sine/cosine pairs and 11 standardized zonal 24-hour centered load averages. Ridge regularization is 0.10 times the number of training rows, without penalizing the intercept. For target month m, the two models omitting (m-1,m) and (m,m+1) are blended as the month progresses. This is retrospective and uses future loads and other months' reconstructed schedules.
- Each load-zone adjustment is scaled uniformly to stay inside the original ±20% box while keeping P-58C totals fixed. The generator transfer adds half the estimated MW change to the CEMS-adjusted blocks, projects back to the same fuel and plant pool totals and expands to units. Wind, solar, nuclear, storage and fixed gap energy keep their original controls where the adjustment is inapplicable. These weights are research choices. No step directly predicts a residual to add to a reported flow.
- `fit.py` keeps the original Stage 1 feasible set, P-32 observations, penalty scales, expansion points and month-boundary targets. It copies the pinned QP implementation to scratch, redirects output and shifts only the diagonal prior penalty center. For movement v in 100 MW coordinates with penalty matrix P, the linear term is −P times the new displacement in the same units. The final allocation back to units uses the new unit prior. This is a controlled calibration comparison, not a validation on held-out P-32.
- `replay.m` uses the archived network loader, unchanged control parameters, solved loss accounting and signed P-32 readout. It overwrites all dispatch, pump, load and external adjustment inputs with the selected test plan in memory. `units.py` recomputes each Stage 1 AC Jacobian, updates Stage 2 bounds and solves the original CEMS-weight-one unit QP with the same ramp rules. Solver code writes only in the experiment cache. The second replay validates the final schedule.
- `metrics.py` includes failed operating screens among the solved hours. It checks capacity, energy, imports, zonal shares, daily storage and adjusted ramp limits. `audit.py` supplies the input fingerprints, QP receipts, zonal summary and the 36-plant consistency check. Screened comparisons on the same year cannot identify true bus-level demand or guarantee performance on another year.
