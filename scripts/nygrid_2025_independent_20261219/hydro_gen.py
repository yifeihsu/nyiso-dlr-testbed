"""P1. Monthly EIA water-power evidence within fixed gross hourly hydro pools."""

import calendar
import hashlib
import io
import json
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.io import loadmat

ROOT = Path(__file__).resolve().parents[2]
TAG = Path(__file__).resolve().parent.name
J = ROOT / "output/nygrid_2025_joint_energy_20261216"
OUT = ROOT / "output" / TAG
CACHE = ROOT / "tmp" / TAG
RAW = CACHE / "hydro"
OUT.mkdir(parents=True, exist_ok=True)
RAW.mkdir(parents=True, exist_ok=True)
SERIES = OUT / "hydro_eia923_ny.csv"
BASE = "https://www.eia.gov/electricity/data/eia923/"
MONTHS = [f"m{i:02d}" for i in range(1, 13)]


def digest(p):
    with open(p, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def extract(y):
    url = BASE + ("" if y == 2025 else "archive/") + f"xls/f923_{y}.zip"
    p = RAW / f"f923_{y}.zip"
    existing = ROOT / "output/nygrid_2025_western_audit/generation/sources/f923_2025_final.zip"
    if y == 2025 and existing.is_file():
        p = existing
    if not p.exists():
        with urllib.request.urlopen(url, timeout=90) as resp:
            content = resp.read()
        assert content[:2] == b"PK"
        p.write_bytes(content)
    with zipfile.ZipFile(p) as archive:
        (filename,) = [n for n in archive.namelist() if "2_3_4" in n and n.endswith(".xlsx")]
        workbook = archive.read(filename)
    with zipfile.ZipFile(io.BytesIO(workbook)) as wb:
        sheet = ET.fromstring(wb.read("xl/workbook.xml")).find("{*}sheets")[0].attrib["name"]
        assert sheet == "Page 1 Generation and Fuel Data"
        strs = ["".join(s.itertext()) for s in ET.fromstring(wb.read("xl/sharedStrings.xml"))]
        raw = wb.read("xl/worksheets/sheet1.xml")
    receipt = dict(
        year=y,
        url=url,
        zip_sha256=digest(p),
        workbook=filename,
        workbook_sha256=hashlib.sha256(workbook).hexdigest(),
        sheet=sheet,
    )
    columns = ["C" + c for c in "BCDEFGHIJKLM"]
    cols = ["A", "D", "G", "N", "O", "Q", "R", *columns, "CR", "CS"]
    keys = [
        "plant_id",
        "plant_name",
        "state",
        "prime_mover",
        "fuel",
        "ba",
        "freq",
        *MONTHS,
        "annual_mwh",
        "year",
    ]
    ids = set(pd.read_csv(J / "generator_fuel_map.csv").plant_id.unique())
    rows = []
    for hit in re.finditer(rb'<row r="([0-9]+)"[^>]*>(.+?)</row>', raw, re.S):
        n = int(hit[1])
        if n < 6:
            continue
        if n > 6:
            first = re.match(rb'<c r="A[0-9]+"[^>]*><v>([0-9]+)</v>', hit[2])
            if not first or int(first[1]) not in ids:
                continue
        data = {}
        for x in ET.fromstring(b"<r>" + hit[2] + b"</r>"):
            col = x.attrib["r"].rstrip("0123456789")
            val = x.findtext("v")
            if val is not None and col in cols:
                data[col] = strs[int(val)] if x.attrib.get("t") == "s" else val
        if n == 6:
            header = [" ".join(data[k].split()).lower() for k in cols]
            assert header[:7] == [
                "plant id",
                "plant name",
                "plant state",
                "reported prime mover",
                "reported fuel type code",
                "balancing authority code",
                "respondent frequency",
            ], header
            assert header[7:19] == ["netgen " + m.lower() for m in calendar.month_name[1:]], header
            assert header[-2:] == ["net generation (megawatthours)", "year"]
            continue
        row = dict(zip(keys, [data.get(c) for c in cols]))
        assert int(row["year"]) == y
        row["excel_row"] = n
        rows.append(row)
    receipt["rows"] = len(rows)
    print(y, filename, len(rows), flush=True)
    return pd.DataFrame(rows), receipt


def source():
    parts = [extract(y) for y in range(2021, 2026)]
    frame = pd.concat([t[0] for t in parts], ignore_index=True)
    frame.to_csv(SERIES, index=False, lineterminator="\n")
    (OUT / "hydro_sources.json").write_text(
        json.dumps(dict(extract_sha256=digest(SERIES), inputs=[t[1] for t in parts]), indent=2)
        + "\n",
        encoding="utf8",
        newline="\n",
    )


def distribute(upper, score, observed):
    """Capped proportional allocation x_it=min(U_it, a_t U_it w_it)."""
    assert np.min(score) > 0
    assert np.max(observed - upper.sum(1)) < 1.0e-6
    lo = np.zeros(len(observed))
    hi = 1 / score.min(1)
    for _ in range(70):
        mid = 0.5 * (lo + hi)
        x = upper * np.minimum(1.0, mid[:, None] * score)
        low = x.sum(1) < observed
        lo[low] = mid[low]
        hi[~low] = mid[~low]
    np.testing.assert_allclose(x.sum(1), observed, rtol=0, atol=1.0e-9)
    return x


def build():
    assert digest(SERIES) == json.loads((OUT / "hydro_sources.json").read_text())["extract_sha256"]
    f = J / "data"
    z = np.load(f / "schedule.npz")
    u = np.load(f / "unit.npz")
    group = z["groupid"] == 3
    ok = z["eligible"]
    month = z["month"]
    assert z["gcat"][3] == 4 and z["gpid"][3] == 0
    p = loadmat(f / "joint.mat", variable_names=["pg"])["pg"] / float(z["gamma"])
    fleet = pd.read_csv(J / "generator_fuel_map.csv")
    assert np.array_equal(u["gen_rows"], fleet.gen_row)
    assert fleet.loc[group, "prime_mover"].eq("HY").all()
    assert not fleet.loc[group, "monthly_reported"].any()
    ids, ind = np.unique(u["plant"][group], return_inverse=True)
    assert len(ids) == 147 and group.sum() == 320
    assert not np.isin(ids, z["source_plant"]).any()
    assert not np.isin(u["plant"][~group], ids).any()
    tab = pd.read_csv(SERIES)
    v = tab.loc[tab.plant_id.isin(ids)].copy()
    assert v.ba.eq("NYIS").all() and v.prime_mover.eq("HY").all() and v.fuel.eq("WAT").all()
    assert not v.duplicated(["plant_id", "year"]).any()
    v[MONTHS] = v[MONTHS].apply(pd.to_numeric, errors="raise")
    assert v[MONTHS].notna().all().all()
    np.testing.assert_allclose(v[MONTHS].sum(axis=1), v.annual_mwh, atol=1.0e-5)
    v = v.set_index(["year", "plant_id"])
    data = {}
    sources = []
    for y in range(2021, 2026):
        a = v.loc[y].reindex(ids)
        freq = "A" if y < 2023 else "AM"
        assert a.freq.dropna().eq(freq).all()
        hr = np.array([24 * calendar.monthrange(y, m)[1] for m in range(1, 13)])
        raw = a[MONTHS].to_numpy().T
        norm = (a.loc[a.annual_mwh > 0, MONTHS].div(a.annual_mwh, axis=0)).dropna()
        shapes = len(norm.round(3).drop_duplicates())
        sources.append(
            dict(
                year=y,
                respondent=freq,
                plants=a.freq.notna().sum(),
                positive_plants=len(norm),
                unique_month_shapes_1e3=shapes,
                annual_mwh=a.annual_mwh.sum(),
            )
        )
        if y < 2023:
            assert shapes == 1
            data[y] = np.broadcast_to(a.annual_mwh.values / hr.sum(), raw.shape)
        else:
            data[y] = raw / hr[:, None]
    pd.DataFrame(sources).to_csv(OUT / "hydro_coverage.csv", index=False, lineterminator="\n")

    def avg(a, b):
        n = np.isfinite(a).astype(int) + np.isfinite(b).astype(int)
        return np.where(n, (np.nan_to_num(a) + np.nan_to_num(b)) / np.maximum(1, n), np.nan)

    seasonal = avg(data[2023], data[2024])
    old = avg(data[2021], data[2022])
    history = np.where(np.isfinite(seasonal), seasonal, old)
    assert np.isfinite(history).all()
    cur = data[2025]
    route = np.where(
        np.isfinite(cur), "current", np.where(np.isfinite(seasonal), "same_month", "annual_only")
    )
    cap = u["upper"][:, group]
    report = np.isfinite(cur)
    assert np.array_equal(report, np.broadcast_to(report[:1], report.shape))
    prior = p[:, group]

    def plant(x):
        out = np.zeros((len(x), len(ids)))
        np.add.at(out.T, ind, x.T)
        return out

    available = plant(cap)
    rated = available.max(0)
    weights = np.where(
        report, 0.90 * np.maximum(0, cur) + 0.10 * np.maximum(0, history), np.maximum(0, history)
    )

    def alloc(basis):
        factor = np.maximum(1.0e-6, basis / np.maximum(rated[None, :], 1.0e-8))
        # Centered moving average only softens the month transition in the prior.
        wt = (
            pd.DataFrame(factor[month - 1])
            .rolling(24, center=True, min_periods=1)
            .mean()
            .to_numpy()
        )
        part = distribute(available[ok], wt[ok], prior[ok].sum(1))
        arr = prior.copy()
        arr[ok] = cap[ok] * (part / np.maximum(available[ok], 1.0e-12))[:, ind]
        return arr

    new = alloc(weights)
    np.testing.assert_allclose(new.sum(1), prior.sum(1), rtol=0, atol=1.0e-6)
    assert (new - cap).max() < 1.0e-6 and new.min() > -1.0e-7
    delta = np.zeros_like(p)
    delta[:, group] = new - prior
    assert not delta[~ok].any() and not delta[:, ~group].any()
    dest = CACHE / "hydro.npy"
    if not dest.is_file() or not np.array_equal(np.load(dest), delta):
        np.save(dest, delta)

    def monthly(x):
        out = np.zeros((12, len(ids)))
        np.add.at(out, month - 1, plant(x))
        return out

    results = {
        "joint": monthly(prior),
        "historical_only": monthly(alloc(history)),
        "current_with_fallback": monthly(alloc(np.where(report, np.maximum(0, cur), history))),
        "independent": monthly(new),
    }
    # EIA numbers are monthly totals, regardless of DST on the model clock.
    base_mwh = v.loc[2025].reindex(ids)[MONTHS].to_numpy().T
    assert abs(np.nansum(base_mwh) - 3774797.75) < 1.0e-6
    # Compare historical candidates without viewing any 2025 values in their scores.
    # Report predictions on common plants, normalizing each month's prior to a share.
    overlap = np.isfinite(cur[0]) & np.isfinite(data[2023][0]) & np.isfinite(data[2024][0])
    scores = []
    for yy, B in [("2023", data[2023]), ("2024", data[2024]), ("2023_2024", seasonal)]:
        P = np.maximum(0, B[:, overlap])
        Y = np.maximum(0, base_mwh[:, overlap])
        n = int(overlap.sum())
        dist = 0.5 * abs(P / P.sum(1)[:, None] - Y / Y.sum(1)[:, None]).sum(1)
        for k, tv in enumerate(dist, start=1):
            scores.append(dict(history=yy, month=k, plants=n, share_tv=tv))
    pd.DataFrame(scores).to_csv(OUT / "hydro_history_check.csv", index=False, lineterminator="\n")
    frame = pd.DataFrame(
        dict(
            month=np.repeat(np.arange(1, 13), len(ids)),
            plant_id=np.tile(ids, 12),
            source=route.ravel(),
            eia25_mwh=base_mwh.ravel(),
            history_mean_mw=history.ravel(),
            proxy_mean_mw=weights.ravel(),
            **{k + "_mwh": v.ravel() for k, v in results.items()},
        )
    )
    frame.to_csv(OUT / "hydro_plant_month.csv", index=False, lineterminator="\n")
    valid = report[0]
    diagnostics = []
    for case, mwh in results.items():
        real = np.maximum(0, base_mwh[:, valid])
        est = mwh[:, valid]
        # TV among the 139 2025 records. Remove each month's common scale mismatch.
        tv = 0.5 * abs(est / est.sum(1)[:, None] - real / real.sum(1)[:, None]).sum(1)
        diagnostics.append(
            dict(
                case=case,
                monthly_share_tv_mean=tv.mean(),
                positive_plant_month_MAE_MWh=abs(est - real).mean(),
                annual_abs_error_MWh=abs(est.sum(0) - base_mwh[:, valid].sum(0)).sum(),
                annual_MWh=mwh.sum(),
            )
        )
    pd.DataFrame(diagnostics).to_csv(OUT / "hydro_scores.csv", index=False, lineterminator="\n")
    receipt = dict(
        pool=3,
        plants=len(ids),
        units=int(group.sum()),
        eligible_hours=int(ok.sum()),
        plant_routes=pd.Series(route[0]).value_counts().to_dict(),
        source_net_MWh=np.nansum(base_mwh),
        maximum_balance_error_MW=abs(delta.sum(1)).max(),
        maximum_cap_excess_MW=max(float(np.max(new - cap)), 0.0),
        moved_MW_avg=0.5 * abs(delta[ok]).sum(1).mean(),
        pool_energy_MWh=prior.sum(),
        target_weight=0.90,
        historical_weight=0.10,
        average_hours=24,
        minimum_weight=1.0e-6,
        annual_source_note="A records supply annual averages only. AM supplies calendar-month breakdowns in annual returns.",
        EIA_form=BASE,
        frequency="https://docs.catalyst.coop/pudl/en/stable/data_dictionaries/codes_and_labels.html",
        source_hashes={
            p.name: digest(p)
            for p in (
                f / "joint.mat",
                f / "unit.npz",
                f / "schedule.npz",
                SERIES,
                CACHE / "hydro.npy",
            )
        },
    )
    (OUT / "hydro_checks.json").write_text(
        json.dumps(receipt, indent=2, allow_nan=False) + "\n", encoding="utf8", newline="\n"
    )
    print(pd.DataFrame(diagnostics).to_string(index=False))
    print(receipt)


if __name__ == "__main__":
    if "--refresh" in sys.argv or not SERIES.exists():
        source()
    build()
