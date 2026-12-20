"""Edic–Clay co-occurrence diagram. Uses only the exported hourly records."""

from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import StrMethodFormatter

R = Path(__file__).resolve().parents[2] / "output" / Path(__file__).parent.name
d = pd.read_csv(R / "edic_clay.csv.gz")
stamp = pd.to_datetime(d.utc, utc=True).dt.tz_convert("America/New_York")
x = d.weather_A
y = d.independent_A
k = (y / x).idxmax()
m = y.idxmax()
assert len(x) == 8651 and k != m
navy = "#112e47"
mint = "#00796e"
rust = "#bb4829"
grey = "#51677a"
blue = "#326a9b"
plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 11,
        "text.color": navy,
        "axes.labelcolor": navy,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.edgecolor": "#9cafbe",
        "xtick.color": grey,
        "ytick.color": grey,
    }
)
fig = plt.figure(figsize=(12, 7.1), dpi=168, facecolor="white")
fig.text(
    0.085,
    0.938,
    "EDIC–CLAY    /    345 kV     •     2025 HOURLY AC REPLAY",
    fontsize=10,
    weight="bold",
    color=mint,
)
fig.text(
    0.085,
    0.872,
    "Peak current and peak thermal loading occur months apart",
    fontsize=20,
    weight="bold",
)
fig.text(
    0.085,
    0.816,
    "Each dot pairs a reconstructed line current with the conductor limit estimated for that same hour.",
    fontsize=12,
    color=grey,
)
ax = fig.add_axes([0.088, 0.202, 0.855, 0.56])
ax.grid(True, color="#e3eaf0", lw=0.8)
ax.set_axisbelow(True)
ax.set(
    xlim=(1200, 5000),
    ylim=(0, 2300),
    xlabel="Weather-dependent conductor limit (A)",
    ylabel="Series current (A)",
)
ax.set_yticks([0, 500, 1000, 1500, 2000])
ax.set_xticks(np.arange(1500, 5001, 500))
for a in [ax.xaxis, ax.yaxis]:
    a.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
ax.xaxis.labelpad = 9
ax.yaxis.labelpad = 8
ax.scatter(x, y, c=blue, s=8, alpha=0.24, edgecolors="none", rasterized=True)
xx = np.array([1200, 3000])
ax.plot(xx, xx, color="#9e654f", lw=1.35)
ax.plot(xx, 0.8 * xx, color="#7a858f", dashes=(4, 3), lw=1.15)
ax.text(1320, 1425, "100% load", color="#97543e", rotation=35, fontsize=10, ha="left", va="bottom")
ax.text(1330, 1140, "80% load", color=grey, rotation=28, fontsize=10, ha="left", va="bottom")
for idx, xy, c, heading in [
    (k, (2240, 1850), rust, "Highest loading"),
    (m, (4010, 2125), mint, "Highest current"),
]:
    ax.scatter([x[idx]], [y[idx]], s=98, edgecolors="white", linewidths=1.6, c=c, zorder=6)
    ax.annotate(
        "",
        xy=(x[idx], y[idx]),
        xytext=xy,
        arrowprops={"arrowstyle": "-", "color": c, "lw": 1.45, "shrinkA": 5, "shrinkB": 6},
        zorder=5,
    )
    label = f"{heading}     {100 * y[idx] / x[idx]:.1f}%\n{stamp[idx]:%b %d, %H:%M}    ·    {y[idx]:,.0f} / {x[idx]:,.0f} A"
    ax.text(
        xy[0],
        xy[1],
        label,
        ha="left" if idx == k else "center",
        va="center",
        color=c,
        linespacing=1.4,
        weight="bold",
        fontsize=11,
        bbox=dict(facecolor="white", edgecolor="none", pad=3),
        zorder=7,
    )
fig.text(
    0.085,
    0.067,
    "Independent prior, Stage 2   •   8,651 eligible hours   •   New York local time   •   Current and limits in model amperes",
    color=grey,
    fontsize=9.6,
)
fig.text(
    0.085,
    0.032,
    "Weather from ECMWF ERA5 via Open-Meteo. Three samples along a straight corridor approximate the thermal limit. Equipment limits apply separately.",
    fontsize=8.7,
    color=grey,
)
fig.savefig(R / "edic_clay.png")
plt.rcParams["svg.hashsalt"] = "nygrid-dlr"
svg = R / "edic_clay.svg"
fig.savefig(svg, metadata={"Date": None})
lines = svg.read_text(encoding="utf8").splitlines()
svg.write_text("\n".join(line.rstrip() for line in lines) + "\n", encoding="utf8", newline="\n")
plt.close(fig)
