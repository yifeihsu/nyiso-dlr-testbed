# Reconstructing New York grid operations

English weekly briefing and technical note for the 2025 operating year. The three documents share one set of names, one corrected definition of the seven interfaces and the same matched hours. The default project Beamer style is included unchanged.

The current audience edition is `NYgrid_multisource_weekly_constraints.pdf`. Slides 10 and 11 show the hard constraints beneath each objective. The CEMS weight introduced on slide 11 controls the comparison on slide 14. The file `NYgrid_multisource_weekly.pdf` in the project folder is the earlier edition.

## Read and present

| File | Pages | Purpose |
| --- | ---: | --- |
| `main.tex` | 15 | Audience slides with clickable public-source links |
| `presenter.tex` | 15 | The same slides on the left, with English speaking notes and sources on the right. Hyperlinks are disabled for this two-screen layout. |
| `theory.tex` | 15 | Standalone derivation, numerical examples, diagnostics and research questions |

| Slides | Corresponding pages in the technical note |
| --- | --- |
| 1–3 | 1–2. Scope, comparison cases and data sources |
| 4–7 | 3–6. Load and interchange shares, resource profiles, projection and energy accounting |
| 8–9 | 7–8. AC sensitivities, the offset relative to the prior and the quadratic interface residual |
| 10–11 | 8–12. Spatial allocation and unit dispatch, balance equations, hard limits, soft penalties and AC verification |
| 12–15 | 13–15. Common-sample errors, identifiability, current sensitivity and validation design |

## Build the PDFs

Extract the entire archive into a writable directory. Run the following in that directory with a current TeX distribution that includes Beamer, PGFPlots, TikZ and the standard LaTeX packages used in the sources. Two passes resolve counters and references. All inputs for typesetting are local. The build requires no Python, shell escape or network access.

```sh
pdflatex -interaction=nonstopmode -halt-on-error main.tex
pdflatex -interaction=nonstopmode -halt-on-error main.tex
pdflatex -interaction=nonstopmode -halt-on-error presenter.tex
pdflatex -interaction=nonstopmode -halt-on-error presenter.tex
pdflatex -interaction=nonstopmode -halt-on-error theory.tex
pdflatex -interaction=nonstopmode -halt-on-error theory.tex
```

## Recalculate the results from the extracts

With Python 3.11 or newer, NumPy and pandas, run the following without Python optimization flags.

```sh
python -B evidence.py
python -B supplement.py
```

The first script verifies frozen inputs and regenerates `data/scores.csv`, `data/season_rows.tex`, `data/bowline.csv` and `data/paired_current.csv`. The second verifies supplementary hashes, checks the annual AC scores and prints the load and generation examples. The archive provides derived records for these checks. Reconstructing raw agency feeds, solving the optimization problems and replaying the AC model require the research checkout and its original archives.

- All seven signed MW residuals enter the pooled MAE and RMSE. Annual coverage is 8,651 of 8,760 hours, or 60,557 paired interface-hours. Winter comprises January, February and December 2025. Summer comprises June through August. The timestamps for season selection are local. Time differences for adjacent controls use UTC.
- `data/manifest.json` and `data/supplement.json` identify project sources and SHA-256 digests. Keep the original file bytes when checking the hashes. The charts and prose summarize this particular snapshot. After a data change, check their values against the regenerated tables.
- `data/expansion_point_check.csv` compares fixed schedules at several expansion points. Its linear-versus-AC residual isolates local approximation error. Its AC-versus-P-32 residual measures historical fit. Both comparisons use the same eligible hours.
- The data-fitting objective includes P-32. Out-of-sample validation and line-current identification remain research questions.

## Crosswalk to the archived experiment identifiers

The labels below allow an audit of archived filenames. Intermediate runs appear only in the technical provenance and data files.

| Name used in the briefing | Archived identifier and role |
| --- | --- |
| Baseline | `p0` rescored the original `base` Moses Repair AC solution with revised interface definitions. |
| Stage 1 | `curve_link` is the spatial solution with load-share continuity and shared month-end references. |
| Stage 2 | `cems` refits 291 unit trajectories with a CEMS weight of one and hard modeled ramp limits. |
| Weight sensitivity | `ramp_only` uses zero and `cems9` uses nine. Both retain ramp limits. |

The earlier energy schedule (`combined`) is the reference for the second monthly solve. The energy-reconciled schedule (`joint`) supplies the physical prior for the spatial fit. The first derivatives use a preliminary flow fit (`observed`). The first spatial solution (`direct`) supplies updated derivatives for two load-share passes. The first pass (`curve`) provides month-boundary share targets for the final spatial pass. Stage 2 uses the final Stage 1 solution for both the dispatch penalty center and the AC expansion. The rounds within the unit QP add ramp constraints while keeping those derivatives fixed.

## Implementation map in the research checkout

All paths below are relative to the project root.

| Topic | Implementation or record |
| --- | --- |
| Network release | `deliverables/CURRENT_NYGRID_MODEL.json` and `NYGRID_2025_MOSES_REPAIR.md` |
| Hourly and fleet priors | `scripts/nygrid_2025_inputs/` and `scripts/nygrid_2025_dispatch/` |
| Monthly reconciliation | `scripts/nygrid_2025_joint_energy_20261216/`, especially `joint_qp.py` and `optimize.py` |
| Voltage model | `scripts/nygrid_2025_dlr_relaxed_20261216/dlr_setup.m`, `dlr_ac.m` and `dlr_control.m` in the same directory |
| Reconstruction | `scripts/nygrid_2025_observed_joint_20261216/` contains `direct_setup.m`, `assemble.py`, `proposal.py`, `solve.py`, `cems_source.py`, `cems_ramp_params.py` and `cems_plan.py` |
| Fixed-schedule diagnostic | `scripts/nygrid_2025_observed_joint_20261216/expansion_point_check.py` uses archived schedules and AC solutions. |

Only in a scratch copy with the complete research checkout and SciPy available, use `python -B evidence.py --refresh PROJECT_ROOT` followed by `python -B supplement.py --refresh PROJECT_ROOT` to replace the extracts from the archived project files. Supply the actual project root in place of the placeholder. These commands assume that the diagnostic CSV already exists in the project archive.
