# Weather allocation for wind and solar generation

## Data and coverage

We extracted 2025 hourly [ECMWF ERA5 reanalysis through Open-Meteo](https://open-meteo.com/en/docs/historical-weather-api) on its 0.25-degree grid. The inputs are independent of the project's historical interface reconstructions. Reanalysis combines observations with a meteorological model. It provides no direct measurements of plant output. See [Open-Meteo](https://open-meteo.com/) and the [CC BY 4.0 attribution terms](https://creativecommons.org/licenses/by/4.0/). The [API receipt](weather_sources.json) identifies the three requests, raw-response fingerprints and the archived subset. The script extracts the selected times and stores the weather values in [weather_era5.npz](weather_era5.npz).

EIA coordinates in the local 2025 fleet register locate 18 wind rows at 17 plants and 649 solar PV rows at 632 plants. The first grid sample includes the 11 cells nearest the wind plants and nine additional locations. Two more batches cover distant PV sites. The nearest sampled grid point lies a median 9.49 km from a wind plant row and 16.95 km from a solar row. Maximum distances are 15.89 km and 33.81 km. The [mapping and annual estimates](weather_sites.csv) include coordinates and row identities. Wind and PV at plants with hard monthly reports retain their existing schedules. All 76 landfill-gas rows in the mixed residual renewable pool also retain their original schedules.

## Fixed-pool projection

The study clock uses hourly interval starts in UTC. The first interval starts at 05:00 UTC on January 1, 2025. The last ends at 05:00 UTC on January 1, 2026. We average the two 100 m wind-speed values that bracket each interval. For global horizontal irradiance (GHI), the API reports the preceding hourly mean, so we take the value at the interval end. No hourly inputs were missing.

For wind, the resource score is zero below 3 m/s or at speeds of at least 25 m/s. Between 3 and 12 m/s it equals the change in cubed speed from 3 m/s divided by the change from 3 to 12 m/s. It equals one from 12 to 25 m/s. For PV, the score is GHI divided by 1,000 W/m² and clipped to [0, 1]. These are proxy curves. Actual hub heights, turbine characteristics, panel orientations and curtailments are unknown.

For each hour, wind and PV each keep their own aggregate from the original joint energy schedule. For aggregate target T, original unit bound U and weather score R, choose a common nonnegative multiplier a so that

    q_i = min(U_i, a U_i (0.02 + 0.98 R_i)),    sum_i q_i = T
    p_i(new) = 0.5 p_i(original) + 0.5 q_i.

The 2% floor keeps the target feasible when high-resource rows saturate. The equal blend attenuates proxy uncertainty. Both choices are engineering assumptions. We skip unavailable hours and keep the 109 excluded hours at the original allocation. The procedure uses no P-32 flows, fitted schedules from other months or downstream AC outcomes.

## Limits and verification

In [validation](weather_validation.csv), original wind generation reached 99.9% of its aggregate hourly model ceiling in 4,283 of 8,651 hours. PV did so in 3,537 of 4,528 positive-capability hours. These are inherited model bounds and imply little freedom to redistribute output. They do not establish physical turbine utilization. Across all eligible hours, half the absolute row change averaged 5.28 MW for wind and 0.52 MW for PV. Peak absolute violations of either original pool balance stayed below 0.000001 MW.

The additional plant-year check uses the existing EIA annual comparison records marked annual_guard. Eleven wind and eleven PV plants qualify. Mean absolute errors in annual energy changed from 23.819 to 23.728 GWh for wind and from 0.925 to 0.926 GWh for PV. This small subset cannot establish accuracy of hourly unit output. The full reconstruction changes other inputs as well, so its interface scores do not isolate the weather contribution.

Run `python -B scripts/nygrid_2025_independent_20261219/weather_gen.py` from the project root with the upstream input archive available. The [input receipt](weather_receipt.json) fingerprints the original schedules, inventory, weather subset and resulting public-MW changes. The optional `--pack` switch rebuilds the weather archive only when all local raw batches are present.
