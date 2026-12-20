"""P0. Derive within-zone load shape from NYISO P-58C and NOAA GHCN-Daily station temperatures."""

import concurrent.futures
import hashlib
import io
import sys
import time
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import requests
from scipy.optimize import nnls

ROOT = Path(__file__).resolve().parents[2]
STUDY = Path(__file__).resolve().parent.name
WORK = ROOT / "tmp" / STUDY
RAW = WORK / "load_raw"
OUT = ROOT / "output" / STUDY
RAW.mkdir(parents=True, exist_ok=True)
OUT.mkdir(parents=True, exist_ok=True)
NY = "America/New_York"
ZONE = {
    "CAPITL": "F",
    "CENTRL": "C",
    "DUNWOD": "I",
    "GENESE": "B",
    "HUD VL": "G",
    "LONGIL": "K",
    "MHK VL": "E",
    "MILLWD": "H",
    "N.Y.C.": "J",
    "NORTH": "D",
    "WEST": "A",
}
years = [2022, 2023, 2024]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_urls():
    return {
        f"pal_{y}{m:02}.zip": f"https://mis.nyiso.com/public/csv/palIntegrated/{y}{m:02}01palIntegrated_csv.zip"
        for y in years
        for m in range(1, 13)
    }


def fetch(item):
    name, url = item
    path = RAW / name
    if path.exists():
        return
    for retry in range(4):
        try:
            r = requests.get(url, timeout=(8, 45))
            r.raise_for_status()
            if name.endswith(".zip"):
                assert zipfile.is_zipfile(io.BytesIO(r.content))
            elif name.endswith(".txt"):
                assert len(r.content) > 1000000
            else:
                assert r.content.startswith(name[:11].encode()) and len(r.content) > 25000
            path.write_bytes(r.content)
            print(name, len(r.content), flush=True)
            return
        except Exception as e:
            print("retry", name, repr(e)[:90], flush=True)
            time.sleep(2**retry)
    raise ValueError(name)


def fetch_all(urls):
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        list(pool.map(fetch, urls.items()))


WBAN = "04720 04724 04725 04781 04789 14732 14733 14734 14735 14747 14748 14750 14757 14768 14771 54787 54790 64775 94725 94740 94745 94789".split()


def wx_urls():
    urls = {
        f"USW000{w}.dly": f"https://www.ncei.noaa.gov/pub/data/ghcn/daily/all/USW000{w}.dly"
        for w in WBAN
    }
    urls["ghcnd-stations.txt"] = "https://noaa-ghcn-pds.s3.amazonaws.com/ghcnd-stations.txt"
    return urls


def collect():
    urls = {**load_urls(), **wx_urls()}
    fetch_all(urls)
    frames = []
    for name in load_urls():
        with zipfile.ZipFile(RAW / name) as ar:
            txt = "\n".join(
                ar.read(f).decode("utf-8-sig").split("\n", 1)[1]
                for f in ar.namelist()
                if f.endswith(".csv")
            )
            frames.append(
                pd.read_csv(
                    io.StringIO(txt),
                    header=None,
                    names=["time", "tz", "zone", "id", "mw"],
                )
            )
    p = pd.concat(frames, ignore_index=True)
    assert set(p.tz) == {"EDT", "EST"} and set(p.zone) == set(ZONE)
    p["utc"] = pd.to_datetime(p.time, format="%m/%d/%Y %H:%M:%S", utc=True) + pd.to_timedelta(
        p.tz.map({"EST": 5, "EDT": 4}), unit="h"
    )
    p["zone"] = p.zone.map(ZONE)
    assert not p.duplicated(["utc", "zone"]).any()
    p = p.pivot(index="utc", columns="zone", values="mw").sort_index()
    target = pd.date_range(
        "2022-01-01", "2025-01-01", tz=NY, freq="h", inclusive="left"
    ).tz_convert("UTC")
    assert p.index.equals(target) and (p.to_numpy() > 0).all()
    p.to_csv(OUT / "load_history.csv.gz", compression={"method": "gzip", "mtime": 0})
    codes = {
        x[:11]: x
        for x in (RAW / "ghcnd-stations.txt").read_text(encoding="ascii").splitlines()
        if x[:11] in ["USW000" + w for w in WBAN]
    }
    dd = pd.date_range("2022-01-01", "2025-12-31", freq="D")
    observations = {}
    meta = []
    for code, line in sorted(codes.items()):
        series = {}
        for s in (RAW / (code + ".dly")).read_text(encoding="ascii").splitlines():
            if not 2022 <= int(s[11:15]) <= 2025 or s[17:21] not in ["TMIN", "TMAX"]:
                continue
            for j in range(31):
                t = s[21 + 8 * j : 29 + 8 * j]
                if t[6] != " " or int(t[:5]) == -9999:
                    continue
                dt = pd.Timestamp(int(s[11:15]), int(s[15:17]), j + 1)
                series.setdefault(dt, {})[s[17:21]] = int(t[:5]) / 10
        obs = pd.DataFrame(series).T.reindex(dd)
        v = ((obs.TMIN + obs.TMAX) / 2).where(
            (obs.TMIN <= obs.TMAX) & (obs.TMIN >= -50) & (obs.TMAX <= 55)
        )
        assert v.notna().mean() >= 0.9
        observations[code] = v
        meta.append(
            [
                code,
                line[41:71].strip(),
                float(line[12:20]),
                float(line[21:30]),
                v.notna().sum(),
                len(v),
            ]
        )
    assert len(meta) == len(WBAN)
    pd.DataFrame(
        meta,
        columns=["station", "name", "lat", "lon", "observed_days", "expected_days"],
    ).to_csv(OUT / "load_stations.csv", index=False)
    pd.DataFrame(observations).to_csv(OUT / "load_daily_c.csv", index_label="date")
    pd.DataFrame([dict(name=k, url=v, sha256=sha(RAW / k)) for k, v in urls.items()]).to_csv(
        OUT / "load_sources.csv", index=False
    )
    print(p.shape, len(meta), dd.size)


def train_calendar(days, degrees, y, ix):
    # Compare day-of-week by hour within each local calendar month.
    # Estimate nonnegative slopes in load / historical mean per degree C.
    M = np.column_stack([y, degrees])
    train = pd.DataFrame(M[ix])
    residual = (train - train.groupby(days[ix]).transform("mean")).to_numpy()
    scale = y[ix].mean()
    beta = nnls(
        np.vstack([residual[:, 1:], np.sqrt(len(ix)) * np.eye(2)]),
        np.r_[residual[:, 0] / scale, 0.0, 0.0],
    )[0]
    return beta, scale


def sensitivity(year, month, hour, dow, group, feat, target, hold, start, zone, summary):
    """Validate aggregate weather response only. Never infer bus truth here."""
    train = (year >= start) & (year < hold)
    test = year == hold
    cal = month * 168 + dow * 24 + hour
    x = np.column_stack([target, feat])
    typical = pd.DataFrame(x[train]).groupby(cal[train]).mean().loc[cal[test]].to_numpy()
    slopes = np.zeros((test.sum(), 2))
    for m in range(1, 13):
        valid = np.flatnonzero(train & (month == m))
        distance = (np.arange(24)[None, :] - hour[valid, None] + 12) % 24 - 12
        for h in range(24):
            rows = valid[abs(distance[:, h]) <= 2]
            beta, scale = train_calendar(group, feat, target, rows)
            slopes[(month[test] == m) & (hour[test] == h)] = beta * scale
    slopes = pd.DataFrame(slopes).rolling(12, min_periods=1, center=True).mean().to_numpy()
    e0 = typical[:, 0] - target[test]
    e = e0 + ((feat[test] - typical[:, 1:]) * slopes).sum(1)
    for label, months in [
        ("annual", range(1, 13)),
        ("winter", [12, 1, 2]),
        ("summer", [6, 7, 8]),
    ]:
        use = np.isin(month[test], months)
        summary.append(
            dict(
                zone=zone,
                train_start=start,
                train_end=hold - 1,
                test_year=hold,
                season=label,
                hours=use.sum(),
                calendar_MAE=abs(e0[use]).mean(),
                weather_MAE=abs(e[use]).mean(),
                calendar_RMSE=np.mean(e0[use] ** 2) ** 0.5,
                weather_RMSE=np.mean(e[use] ** 2) ** 0.5,
            )
        )


def build():
    hist = pd.read_csv(OUT / "load_history.csv.gz", index_col="utc")
    hist.index = pd.to_datetime(hist.index, utc=True)
    current = pd.read_csv(ROOT / "output/nygrid_2025_inputs/load_source/load_wide.csv")
    obs = current[list("ABCDEFGHIJK")].copy()
    obs.index = pd.to_datetime(current.timestamp_utc, utc=True)
    y = pd.concat([hist, obs])
    idx = y.index.tz_convert(NY)
    assert y.shape == (35064, 11) and (np.diff(idx.asi8) == np.diff(idx.asi8)[0]).all()
    # Read only the control coordinates and legacy demand, never observed flows.
    with np.load(ROOT / "output/nygrid_2025_observed_joint_20261216/plans/spatial.npz") as src:
        bus, zone, d0, ok = [src[k] for k in ("load_bus", "load_group", "load0", "eligible")]
    assert (
        len(bus) == 28
        and len(set(zone)) == 8
        and np.array_equal(current.hour_index, np.arange(1, 8761))
    )
    assert np.array_equal(
        obs.index,
        pd.date_range("2025-01-01", "2026-01-01", inclusive="left", tz=NY, freq="h").tz_convert(
            "UTC"
        ),
    )
    base = d0[0] / obs.to_numpy()[0, zone - 1]
    np.testing.assert_allclose(d0, base * obs.to_numpy()[:, zone - 1], atol=1e-6, rtol=0)
    geo = (
        pd.read_csv(ROOT / "output/nygrid_2025_slim/geography/bus_geographic_register.csv")
        .set_index("model_bus")
        .loc[bus]
    )
    stations = pd.read_csv(OUT / "load_stations.csv").set_index("station")
    daily = pd.read_csv(OUT / "load_daily_c.csv", index_col="date")[stations.index]
    pos = pd.to_datetime(daily.index).tz_localize(NY) + pd.Timedelta(hours=12)
    # Build a smooth proxy from observed daily extrema. Missing station-days get
    # zero weight. The final weights normalize over available neighbors.
    lat = np.radians(geo.latitude_deg.to_numpy()[:, None])
    slat = np.radians(stations.lat.to_numpy()[None, :])
    dlon = np.radians(geo.longitude_deg.to_numpy()[:, None] - stations.lon.to_numpy()[None, :])
    dist = 12742 * np.arcsin(
        np.sqrt(np.sin((lat - slat) / 2) ** 2 + np.cos(lat) * np.cos(slat) * np.sin(dlon / 2) ** 2)
    )
    w = 1 / (dist**2 + 20**2)
    w[np.argsort(np.argsort(dist, axis=1), axis=1) >= 3] = 0
    w /= w.sum(1)[:, None]
    assert (daily.notna().to_numpy() @ w.T > 0).all()
    T = (daily.fillna(0).to_numpy() @ w.T) / (daily.notna().to_numpy() @ w.T)
    t = np.column_stack([np.interp(idx.asi8, pos.as_unit(idx.unit).asi8, v) for v in T.T])
    assert np.isfinite(t).all() and t.std() > 4
    temp = np.stack([np.maximum(18 - t, 0), np.maximum(t - 18, 0)], axis=2)
    smap = []
    for bi, k in enumerate(bus):
        for sj in np.argsort(dist[bi])[:3]:
            smap.append(
                [
                    k,
                    geo.model_name.iloc[bi],
                    chr(64 + zone[bi]),
                    base[bi],
                    geo.coordinate_basis.iloc[bi],
                    stations.index[sj],
                    dist[bi, sj],
                    w[bi, sj],
                ]
            )
    pd.DataFrame(
        smap,
        columns=[
            "bus",
            "name",
            "zone",
            "base_share",
            "coordinate_basis",
            "station",
            "km",
            "nominal_weight",
        ],
    ).to_csv(OUT / "load_station_map.csv", index=False)
    cal = []
    zone_scores = []
    response = []
    month = idx.month.to_numpy()
    hour = idx.hour.to_numpy()
    year = idx.year.to_numpy()
    dow = idx.dayofweek.to_numpy()
    mask = year == 2025
    prediction = np.zeros_like(d0)
    # Each estimate uses only the same calendar month, pooled over a five-hour
    # local time band, de-meaned by year x weekday x clock hour.
    group = (year - 2022) * 168 + dow * 24 + hour
    for z in sorted(set(zone)):
        cols = zone == z
        np.testing.assert_allclose(base[cols].sum(), 1, atol=1e-10)
        feat = (temp[:, cols, :] * base[None, cols, None]).sum(1)
        target = y.iloc[:, z - 1].to_numpy()
        for start, hold in [(2022, 2024), (2024, 2025), (2023, 2025), (2022, 2025)]:
            sensitivity(
                year,
                month,
                hour,
                dow,
                group,
                feat,
                target,
                hold,
                start,
                chr(64 + z),
                response,
            )
        total = np.zeros((8760, 2))
        for m in range(1, 13):
            valid = (year < 2025) & (month == m)
            candidates = (np.arange(24)[None, :] - hour[valid, None] + 12) % 24 - 12
            for h in range(24):
                use = np.flatnonzero(valid)[abs(candidates[:, h]) <= 2]
                beta, scale = train_calendar(group, feat, target, use)
                here = (month[mask] == m) & (hour[mask] == h)
                total[here] = beta
                cal.append([chr(64 + z), m, h, len(use), scale, *beta])
        # Center the temperature-driven departure on the weather of the zone.
        # Smooth differences in adjacent-hour slopes without crossing zones.
        total = pd.DataFrame(total).rolling(12, min_periods=1, center=True).mean().to_numpy()
        raw = ((temp[mask][:, cols] - feat[mask, None, :]) * total[:, None, :]).sum(2)
        raw /= np.maximum(1, np.abs(raw).max(1) / 0.20)[:, None]
        prediction[:, cols] = d0[:, cols] * raw
        delta = prediction[:, cols]
        assert np.max(abs(delta.sum(1))) < 1.0e-7
        zone_scores.append(
            [
                chr(64 + z),
                0.5 * abs(delta[ok]).sum(1).mean(),
                100 * abs(delta[ok] / target[mask][ok, None]).max(),
                abs(raw[ok]).max(),
            ]
        )
    prediction[~ok] = 0
    assert np.isfinite(prediction).all() and np.max(abs(prediction) - 0.2 * d0) < 1.0e-6
    assert prediction.shape == (8760, 28) and ok.sum() == 8651
    path = WORK / "load.npy"
    if path.exists() and "--refresh" not in sys.argv:
        np.testing.assert_allclose(prediction, np.load(path), rtol=0, atol=1e-8)
    else:
        np.save(path, prediction)
    frame = pd.DataFrame(response)
    frame.to_csv(OUT / "load_holdout.csv", index=False)
    print(
        frame.query("season=='annual'")
        .groupby(["train_start", "test_year"])[["calendar_MAE", "weather_MAE"]]
        .mean()
    )
    pd.DataFrame(
        cal, columns=["zone", "month", "hour", "n", "scale", "heat_per_C", "cool_per_C"]
    ).to_csv(OUT / "load_response.csv", index=False)
    pd.DataFrame(
        zone_scores,
        columns=["zone", "mean_transfer_MW", "peak_share_change_pp", "max_relative"],
    ).to_csv(OUT / "load_zone_scores.csv", index=False)
    edges = np.flatnonzero(ok[1:] & ok[:-1]) + 1
    share = (d0 + prediction) / obs.to_numpy()[:, zone - 1]
    print(
        "mean MW shifted",
        0.5 * abs(prediction[ok]).sum(1).mean(),
        "peak step pp",
        100 * abs(share[edges] - share[edges - 1]).max(),
    )


if __name__ == "__main__":
    if "--refresh" in sys.argv:
        collect()
    build()
