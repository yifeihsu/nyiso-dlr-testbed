"""Weather-informed fixed-total wind and solar dispatch. No P-32 input or fit.

Default: reuse archived hourly weather fields for exact offline replay.
--pack: prepare those fields and the receipt from the raw API batches.
"""

from pathlib import Path
import sys, hashlib, json
import numpy as np
import pandas as pd
from scipy.io import loadmat

ROOT = Path(__file__).resolve().parents[2]
NAME = "nygrid_2025_independent_20261219"
OUT = ROOT / "output" / NAME
CACHE = ROOT / "tmp" / NAME
J = OUT.parent / "nygrid_2025_joint_energy_20261216"
FLEET = OUT.parent / "nygrid_2025_dispatch/fleet/fleet_register.csv"
OUT.mkdir(exist_ok=True, parents=True)
CACHE.mkdir(exist_ok=True, parents=True)
BUNDLE = OUT / "weather_era5.npz"
META = OUT / "weather_sources.json"


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def pack(utc):
    # Wind data are instantaneous. Radiation describes the preceding hour.
    # The public schedule records hour starts. Include both endpoints in UTC.
    idx = pd.to_datetime(utc, utc=True)
    points, ghi, wind, receipts = [], [], [], []
    for batch in ["first", "second", "third"]:
        path = CACHE / "weather_raw" / f"{batch}.json"
        raw = json.loads(path.read_bytes())
        receipts.append(dict(url=path.with_suffix(".url").read_text(), sha256=sha(path)))
        for r in raw:
            assert r["utc_offset_seconds"] == 0
            point = (r["latitude"], r["longitude"])
            assert point not in points
            points.append(point)
            h = r["hourly"]
            clock = pd.to_datetime(h["time"], utc=True)
            assert clock.is_unique and clock.is_monotonic_increasing
            a = clock.get_indexer(idx)
            assert a.min() >= 0 and np.all(clock[a + 1] == idx + pd.Timedelta(hours=1))
            assert r["hourly_units"]["shortwave_radiation"] == "W/m²"
            ghi.append(np.array(h["shortwave_radiation"], float)[a + 1])
            if batch == "first":
                assert r["hourly_units"]["wind_speed_100m"] == "m/s"
                wind.append(np.array(h["wind_speed_100m"], float)[np.r_[a, a[-1] + 1]])
    assert len(points) == 60 and len(wind) == 20
    assert np.isfinite(ghi).all() and np.isfinite(wind).all()
    np.savez_compressed(BUNDLE, utc=utc, points=points, ghi=ghi, wind=wind)
    sources = dict(
        provider="Open-Meteo Historical Weather API, ECMWF ERA5 via Open-Meteo",
        docs="https://open-meteo.com/en/docs/historical-weather-api",
        attribution="https://open-meteo.com/",
        license="https://creativecommons.org/licenses/by/4.0/",
        field_order="60 grid points x 8760 hourly GHI (W/m2). Wind speed at 100 m (m/s), first 20 points x 8761 hourly boundaries.",
        time="UTC hourly starting 2025-01-01 05:00, through 2026-01-01 05:00 exclusive for averages.",
        subset="Wind-farm grid cells and a statewide sample of GHI cells including two batches to cover remote PV sites.",
        requests=receipts,
        bundle_sha256=sha(BUNDLE),
    )
    META.write_text(json.dumps(sources, indent=2) + "\n", encoding="utf8", newline="\n")


def allocate(p, cap, resource, ok):
    # Maximize weather-proportional dispatch with saturation. A small floor
    # allows release of the remaining pool if high-resource units saturate.
    total = p.sum(axis=1)
    w = cap * (0.02 + 0.98 * resource)
    lo = np.zeros(len(total))
    hi = np.full(len(total), 50.0)
    for _ in range(44):
        mid = (lo + hi) * 0.5
        q = np.minimum(cap, w * mid[:, None])
        under = q.sum(axis=1) < total
        lo[under] = mid[under]
        hi[~under] = mid[~under]
    out = 0.5 * p + 0.5 * q
    fixed = (~ok) | (total < 1e-7) | (cap.sum(1) - total < 1e-7)
    out[fixed] = p[fixed]
    assert np.max(abs(out.sum(1) - total)) < 1e-6
    assert np.min(out) > -1e-7 and (out - cap).max() < 1e-6
    return out


def main():
    z = np.load(J / "data/schedule.npz")
    if "--pack" in sys.argv:
        pack(z["utc"])
    info = json.loads(META.read_text())
    assert sha(BUNDLE) == info["bundle_sha256"]
    w = np.load(BUNDLE)
    assert np.array_equal(w["utc"], z["utc"])
    u = np.load(J / "data/unit.npz")
    reg = pd.read_csv(J / "generator_fuel_map.csv")
    meta = pd.read_csv(FLEET, usecols=["device_key", "latitude", "longitude"])
    reg = reg.merge(meta, on="device_key", how="left", validate="one_to_one")
    assert np.array_equal(reg["gen_row"], u["gen_rows"]) and np.array_equal(reg["bus_id"], u["bus"])
    pg = loadmat(J / "data/joint.mat", variable_names=["pg"])["pg"] / z["gamma"]
    upper = u["upper"]
    eligible = z["eligible"]
    delta = np.zeros_like(pg)
    annual = pd.read_csv(J / "annual_comparison.csv").set_index("plant_id")
    wind = z["groupid"] == 4
    pv = (z["groupid"] == 5) & (reg["is_solar"].values == 1)
    assert wind.sum() == 18 and pv.sum() == 649
    assert reg.loc[wind, "energy_source_code"].eq("WND").all()
    assert reg.loc[pv, "energy_source_code"].eq("SUN").all()
    assert not reg.loc[wind | pv, "monthly_reported"].any()
    evidence = []
    summary = []
    for tag, sel in [("Wind", wind), ("Solar", pv)]:
        t = reg.loc[
            sel, ["gen_row", "plant_id", "plant_name", "zone", "bus_id", "latitude", "longitude"]
        ].copy()
        loc = t[["latitude", "longitude"]].to_numpy()
        grids = w["points"][: len(w["wind"])] if tag == "Wind" else w["points"]
        # Short-distance equirectangular metric with latitude correction.
        diff = np.radians(loc[:, None, :] - grids[None, :, :])
        diff[:, :, 1] *= np.cos(np.radians((loc[:, None, 0] + grids[None, :, 0]) / 2))
        distance = 6371.0 * np.linalg.norm(diff, axis=-1)
        ix = distance.argmin(axis=1)
        t["kind"] = tag
        t["cell_index"] = ix
        t["cell_latitude"] = grids[ix, 0]
        t["cell_longitude"] = grids[ix, 1]
        t["distance_km"] = distance.min(axis=1)
        assert np.isfinite(distance).all()
        if tag == "Wind":
            speed = 0.5 * (w["wind"][ix, 1:] + w["wind"][ix, :-1]).T
            resource = np.clip((speed**3 - 3**3) / (12**3 - 3**3), 0, 1)
            resource[speed >= 25] = 0.0
        else:
            resource = np.clip(w["ghi"][ix].T / 1000.0, 0.0, 1.0)
        p = pg[:, sel]
        cap = upper[:, sel]
        q = allocate(p, cap, resource, eligible)
        delta[:, sel] = q - p
        for energy, label in [(p, "old"), (q, "new")]:
            t[label + "_MWh"] = energy.sum(axis=0)
        evidence.append(t)
        hold = annual[(annual.scope == "annual_guard") & annual.index.isin(t.plant_id)]
        grouped = t.groupby("plant_id")[["old_MWh", "new_MWh"]].sum().loc[hold.index]
        err = grouped.sub(hold.energy, axis=0).abs() / 1000.0
        active = eligible & (cap.sum(1) > 1e-8)
        rel = p[active].sum(1) / cap[active].sum(1)
        move = 0.5 * abs(delta[eligible][:, sel]).sum(1)
        summary.append(
            dict(
                resource=tag,
                rows=int(sel.sum()),
                plants=t.plant_id.nunique(),
                used_cells=len(np.unique(ix)),
                buses=t.bus_id.nunique(),
                median_distance_km=t.distance_km.median(),
                max_distance_km=t.distance_km.max(),
                feasible_hours=active.sum(),
                nearly_saturated_hours=(rel >= 0.999).sum(),
                pool_imbalance_MW=abs(delta[:, sel].sum(1)).max(),
                avg_moved_MW=move.mean(),
                max_moved_MW=move.max(),
                adjusted_hours=(move > 1.0e-5).sum(),
                EIA_nonmonthly_count=len(hold),
                EIA_MAE_GWh_old=err.old_MWh.mean(),
                EIA_MAE_GWh_new=err.new_MWh.mean(),
            )
        )
    assert np.isfinite(delta).all() and (delta[~eligible] == 0).all()
    assert (delta[:, ~(wind | pv)] == 0).all()
    for k in np.unique(z["groupid"]):
        assert abs(delta[:, z["groupid"] == k].sum(axis=1)).max() < 1.0e-6
    assert (abs(pg + delta) - upper).max() < 1.0e-6
    np.save(CACHE / "weather.npy", delta)
    pd.concat(evidence).to_csv(OUT / "weather_sites.csv", index=False, lineterminator="\n")
    df = pd.DataFrame(summary)
    df.to_csv(OUT / "weather_validation.csv", index=False, lineterminator="\n")
    print(df.round(5).to_string(index=False))
    receipt = {
        "inputs": {
            str(f.relative_to(ROOT).as_posix()): sha(f)
            for f in [
                FLEET,
                BUNDLE,
                J / "data/joint.mat",
                J / "data/unit.npz",
                J / "data/schedule.npz",
                J / "annual_comparison.csv",
                J / "generator_fuel_map.csv",
            ]
        },
        "weather_delta": sha(CACHE / "weather.npy"),
        "eligible_hours": int(eligible.sum()),
        "peak_abs_change_MW": float(abs(delta).max()),
    }
    (OUT / "weather_receipt.json").write_text(
        json.dumps(receipt, indent=2) + "\n", encoding="utf8", newline="\n"
    )


if __name__ == "__main__":
    main()
