"""Hourly ERA5 wind, temperature and GHI for NY overhead parent scenarios.
Use --fetch to retrieve missing raw files and pack. Default verifies frozen arrays.
"""

from pathlib import Path
import hashlib, json, sys, time
import numpy as np
import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[2]
O = ROOT / "output"
OUT = O / Path(__file__).parent.name
CACHE = ROOT / "tmp" / OUT.name / "weather_raw"
SOURCE = O / "nygrid_2025_moses_repair/delivery/structure_inputs"
GEO = O / "nygrid_2025_downstate/geography/bus_geographic_register.csv"
INV = O / "nygrid_2025_dlr_relaxed_20261216/research/static/overhead_inventory.csv"
SCHED = O / "nygrid_2025_joint_energy_20261216/data/schedule.npz"
META = OUT / "weather_sources.json"
PACK = OUT / "weather.npz"
URL = "https://archive-api.open-meteo.com/v1/archive"
OUT.mkdir(parents=True, exist_ok=True)
CACHE.mkdir(parents=True, exist_ok=True)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def km(lat1, lon1, lat2, lon2):
    x, y = np.deg2rad(lat1), np.deg2rad(lat2)
    ang = np.deg2rad(lon2 - lon1)
    h = np.sin((y - x) / 2) ** 2 + np.cos(x) * np.cos(y) * np.sin(ang / 2) ** 2
    return 12742 * np.arcsin(np.sqrt(h))


def geometry():
    sites = pd.read_csv(GEO).set_index("model_bus")
    inventory = pd.read_csv(INV).query("kV >= 230")
    recs = []
    for state, df in inventory.groupby("state_name"):
        elig = pd.read_csv(SOURCE / f"{state}_thermal_eligibility.csv").set_index(
            "original_parent_row"
        )
        tab = df.drop_duplicates("parent").set_index("parent")
        q = elig.loc[tab.index]
        assert (q.research_screen_eligible == 1).all()
        recs.append(tab[["source", "destination", "kV"]].join(q[["from_bus", "to_bus"]]))
    df = (
        pd.concat(recs).reset_index().drop_duplicates().sort_values("parent").reset_index(drop=True)
    )
    assert df.parent.is_unique and len(df) == 51
    for side in ["from", "to"]:
        z = sites.loc[df[side + "_bus"]]
        for col in ["latitude_deg", "longitude_deg", "coordinate_basis", "coordinate_quality"]:
            df[side + "_" + col] = z[col].values
    a, b, c, d = [
        df[k].values
        for k in ("from_latitude_deg", "from_longitude_deg", "to_latitude_deg", "to_longitude_deg")
    ]
    length = km(a, b, c, d)
    assert np.all((length > 0) & (length < 500))
    df["chord_km"] = length
    # Local tangent-plane chord approximation, with direction clockwise from north.
    brg = np.degrees(np.arctan2((d - b) * np.cos(np.deg2rad((a + c) / 2)), c - a)) % 360
    df["bearing_deg"] = brg
    loc = np.stack([np.c_[a, b], np.c_[(a + c) / 2, (b + d) / 2], np.c_[c, d]], axis=1)
    cells = np.rint(loc * 4) / 4
    pts, ix = np.unique(cells.reshape(-1, 2), axis=0, return_inverse=True)
    ix = ix.reshape(-1, 3)
    for i, cname in enumerate(["from", "mid", "to"]):
        df[cname + "_grid"] = ix[:, i]
        df[cname + "_grid_distance_km"] = km(*loc[:, i].T, *cells[:, i].T)
    df["unique_cells"] = [len(set(r)) for r in ix]
    df["has_unlocated_aggregate"] = df.from_bus.eq(78) | df.to_bus.eq(78)
    df["has_unknown_terminal"] = df.from_bus.eq(10547) | df.to_bus.eq(10547)
    return df, pts, ix


def url(points):
    lat, lon = [",".join(f"{x:g}" for x in arr) for arr in points.T]
    return (
        URL + f"?latitude={lat}&longitude={lon}&start_date=2025-01-01&end_date=2026-01-01"
        "&hourly=temperature_2m,wind_speed_10m,wind_direction_10m,shortwave_radiation"
        "&models=era5&wind_speed_unit=ms&cell_selection=nearest&elevation="
        + ",".join(["nan"] * len(points))
        + "&timezone=GMT"
    )


def fetch(query):
    path = CACHE / (hashlib.sha256(query.encode()).hexdigest() + ".json")
    if not path.exists():
        for timeout in [15, 35, 65, 120]:
            try:
                r = requests.get(query, timeout=(20, 100))
                if r.ok:
                    check = r.json()
                    assert isinstance(check, (list, dict))
                    path.write_bytes(r.content)
                    break
                print("status", r.status_code, r.text[:240], flush=True)
                if r.status_code == 400:
                    raise ValueError(r.text[:350])
            except requests.RequestException as err:
                print("Request failed", str(err)[:130], flush=True)
            time.sleep(timeout)
        else:
            raise RuntimeError(query)
    batch = json.loads(path.read_bytes())
    return batch if isinstance(batch, list) else [batch], sha(path)


def collect(pts, utc):
    idx = pd.to_datetime(utc, utc=True)
    arrays, receipts = [], []
    for i in range(0, len(pts), 20):
        cells = pts[i : i + 20]
        query = url(cells)
        print("Loading", i, len(cells), flush=True)
        batch, h = fetch(query)
        assert len(batch) == len(cells)
        receipts.append(dict(url=query, sha256=h, n=len(cells)))
        for obs, point in zip(batch, cells):
            np.testing.assert_allclose(
                [obs["latitude"], obs["longitude"]], point, atol=1e-5, rtol=0
            )
            assert obs["utc_offset_seconds"] == 0
            units = obs["hourly_units"]
            assert [
                units[k]
                for k in [
                    "temperature_2m",
                    "wind_speed_10m",
                    "wind_direction_10m",
                    "shortwave_radiation",
                ]
            ] == ["°C", "m/s", "°", "W/m²"]
            h = obs["hourly"]
            t = pd.to_datetime(h["time"], utc=True)
            j = t.get_indexer(idx)
            assert np.all(j >= 0) and (t[j + 1] == idx + pd.Timedelta(hours=1)).all()
            v = np.array(h["wind_speed_10m"], float)
            rad = np.deg2rad(h["wind_direction_10m"])

            def mean(a):
                return (a[j] + a[j + 1]) / 2

            e, n = mean(v * np.sin(rad)), mean(v * np.cos(rad))
            temp = mean(np.array(h["temperature_2m"], float))
            speed = np.hypot(e, n)
            wdir = np.degrees(np.arctan2(e, n)) % 360
            ghi = np.array(h["shortwave_radiation"], float)[j + 1]
            arrays.append(np.stack([temp, speed, wdir, ghi]))
        print("Ready", i, len(cells), flush=True)
    return dict(zip(["temp", "wind", "wdir", "ghi"], np.stack(arrays, axis=1))), receipts


def check(a, df, pts, ix, utc):
    np.testing.assert_array_equal(a["utc"], utc)
    np.testing.assert_array_equal(a["parent"], df.parent)
    np.testing.assert_array_equal(a["grid_index"], ix)
    np.testing.assert_array_equal(a["points"], pts)
    np.testing.assert_array_equal(a["bearing"], df.bearing_deg)
    bounds = {
        "temp": (-65.0, 60.0),
        "wind": (0.0, 80.0),
        "wdir": (0.0, 360.0),
        "ghi": (0.0, 1500.0),
    }
    for var, (low, high) in bounds.items():
        x = a[var]
        assert x.shape == (44, 8760) and np.isfinite(x).all()
        print(var, x.shape, x.min(), x.max())
        assert x.min() >= low and x.max() <= high


def main():
    if "--portable" in sys.argv:
        meta = json.loads(META.read_text(encoding="utf8"))
        for name, digest in meta["output_sha256"].items():
            assert sha(OUT / name) == digest
        df = pd.read_csv(OUT / "weather_parents.csv", float_precision="round_trip")
        pts = pd.read_csv(OUT / "weather_cells.csv")[["latitude_deg", "longitude_deg"]].to_numpy()
        ix = df[["from_grid", "mid_grid", "to_grid"]].to_numpy()
        utc = (
            pd.date_range("2025-01-01T05:00Z", periods=8760, freq="h")
            .strftime("%Y-%m-%dT%H:%M:%SZ")
            .to_numpy()
        )
        with np.load(PACK) as a:
            check(a, df, pts, ix, utc)
        print("Verified frozen archive", sha(PACK))
        return
    df, pts, ix = geometry()
    assert pts.shape == (44, 2) and ix.shape == (51, 3)
    utc = np.load(SCHED)["utc"]
    np.testing.assert_array_equal(
        utc,
        pd.date_range("2025-01-01T05:00Z", periods=8760, freq="h")
        .strftime("%Y-%m-%dT%H:%M:%SZ")
        .to_numpy(),
    )
    if "--fetch" in sys.argv:
        weather, receipts = collect(pts, utc)
        data = dict(
            utc=utc,
            points=pts,
            parent=df.parent.to_numpy(),
            grid_index=ix,
            bearing=df.bearing_deg.to_numpy(),
            **weather,
        )
        check(data, df, pts, ix, utc)
        np.savez_compressed(PACK, **data)
        df.to_csv(OUT / "weather_parents.csv", index=False, lineterminator="\n")
        pd.DataFrame(pts, columns=["latitude_deg", "longitude_deg"]).rename_axis(
            "grid_index"
        ).to_csv(OUT / "weather_cells.csv", lineterminator="\n")
        origin = [INV, GEO, SCHED] + sorted(SOURCE.glob("*_thermal_eligibility.csv"))
        meta = dict(
            provider="ECMWF ERA5 via Open-Meteo Historical Weather API",
            docs="https://open-meteo.com/en/docs/historical-weather-api",
            attribution="https://open-meteo.com/",
            license="https://creativecommons.org/licenses/by/4.0/",
            clock="2025-01-01 05:00 UTC to 2026-01-01 05:00 UTC exclusive. Hour starts. GHI preceding-hour average sampled at the end.",
            variables="44 x 8760. temp Celsius, wind m/s at 10 m, wdir meteorological from degrees clockwise from north, ghi W/m2. Temperature and wind vectors averaged across hour boundaries.",
            geometry="Parent chord endpoints and arithmetic midpoint. Nearest quarter-degree grid. Not a span survey or conductor-height measurement.",
            points="latitude and longitude degrees. grid_index gives zero-based grid IDs for from / midpoint / to in that order. bearing clockwise from north in degrees.",
            requests=receipts,
            input_sha256={str(p.relative_to(ROOT).as_posix()): sha(p) for p in origin},
            output_sha256={
                n: sha(OUT / n) for n in ["weather.npz", "weather_parents.csv", "weather_cells.csv"]
            },
        )
        META.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf8", newline="\n")
    meta = json.loads(META.read_text(encoding="utf8"))
    for name, digest in meta["output_sha256"].items():
        assert sha(OUT / name) == digest
    with np.load(PACK) as a:
        check(a, df, pts, ix, utc)
    print("Verified", len(df), "parents", len(pts), "cells", sha(PACK))


if __name__ == "__main__":
    main()
