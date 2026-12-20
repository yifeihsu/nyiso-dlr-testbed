"""Build a common-protocol comparison and a separate bridge to archived scores."""

from pathlib import Path
import numpy as np
import pandas as pd

root = Path(__file__).resolve().parents[2]
out = root / "output" / Path(__file__).parent.name
prev = out.parent / "nygrid_2025_prior_test_20261219"
seen = ["原先验", "跨月先验", "独立先验"]
stages = {
    "先验": ("locked", "previous", "independent"),
    "第一阶段": ("control", "transfer", "fit"),
    "第二阶段": ("units0", "units1", "units"),
}
key = {"winter": "冬季", "summer": "夏季", "annual": "全年"}


def md(header, rows):
    return (
        "\n".join(
            ["| " + " | ".join(header) + " |", "|---|" + "---:|" * (len(header) - 1)]
            + ["| " + " | ".join(map(str, row)) + " |" for row in rows]
        )
        + "\n"
    )


f = pd.read_csv(out / "by_interface.csv")
v = pd.read_csv(out / "metrics.csv").set_index(["case", "period"])
old = pd.read_csv(prev / "by_interface.csv")
F = f.set_index(["case", "period", "gate"])
names = list(f.gate.unique())


def pair(t):
    return f"{t.MAE:.2f} / {t.RMSE:.2f}"


def item(tag, time, name):
    return F.loc[tag, time, name]


assert len(names) == 8 and names[-1] == "All seven"
m = [
    "# 2025 年断面误差与运行检查",
    "",
    "各表给出 MAE / RMSE，单位为 MW。三组采用相同的 148 个保留母线、四套按日历生效的支路状态和同一套 AC 控制。断面数据保留方向。合计行先合并七个断面的残差再计算指标。每小时的七个值等权，无运行越限筛除。",
    "",
    "区域负荷和出力先验分别取原始分配、上一轮跨月迁移和本轮独立数据构造。三组从同一初始 AC 灵敏度及当月拟合流程出发。独立先验没有把其他月份的断面拟合结果当作输入。后两阶段的 P-32 评分属于历史拟合。",
    "",
]
table = []
for name, arms in reversed(list(stages.items())):
    m += ["## " + name, ""]
    for time, season in key.items():
        lines = []
        for gate in names:
            vals = [item(tag, time, gate) for tag in arms]
            delta = vals[2].MAE - vals[0].MAE
            lines.append([gate, *map(pair, vals), f"{delta:+.2f}"])
            table.append(
                [
                    name,
                    season,
                    gate,
                    *[k for a in vals for k in (a.MAE, a.RMSE)],
                    delta,
                    vals[2].RMSE - vals[0].RMSE,
                    vals[2].MAE - vals[1].MAE,
                    vals[2].RMSE - vals[1].RMSE,
                ]
            )
        m += [
            "### " + season + f"（{int(vals[0].hours):,} 小时）",
            "",
            md(["断面", *seen, "独立减原 MAE"], lines),
        ]
cols = (
    ["阶段", "时段", "断面"]
    + [i + "_" + j for i in seen for j in ["MAE", "RMSE"]]
    + ["独立减原_MAE", "独立减原_RMSE", "独立减跨月_MAE", "独立减跨月_RMSE"]
)
pd.DataFrame(table, columns=cols).to_csv(
    out / "seasonal_comparison.csv", index=False, encoding="utf-8-sig"
)
m += [
    "## 运行可行性",
    "",
    "“通过”使用模型完整运行检查。电压和设备 MVA 检查可以同时失败。额定 MVA 计数未单列所有端部与电缆电流判据。爬坡列按可用容量变化修正核电爬坡上限，在相邻且均有效的小时对上计数，跨缺口不计。",
    "",
]
for time, season in key.items():
    lines = []
    for text, arms in stages.items():
        for x, arm in zip(seen, arms):
            r = v.loc[arm, time]
            lines.append(
                [
                    text + " · " + x,
                    int(r.hours),
                    int(r.passed),
                    f"{100 * r.passed / r.hours:.2f}%",
                    int(r.V_fail),
                    int(r.Q_fail),
                    int(r.equipment_MVA_fail),
                    int(r.ramp_bad_pairs),
                ]
            )
    m += [
        "### " + season,
        "",
        md(
            [
                "方案",
                "AC 收敛",
                "通过",
                "通过率",
                "电压越限",
                "无功越限",
                "设备 MVA 越限",
                "爬坡超限小时对",
            ],
            lines,
        ),
    ]
m += [
    "## 历史归档与本次重跑",
    "",
    "前两套先验本身未更新。原先两个优化阶段的月界协调目标来自历史拟合。本次三组都使用各自先验在月界两端的平均份额，并重新建立共同的月内展开点。比较下表可区分求解流程调整与先验变化。",
    "",
]
lines = []
for text, arms in [("第一阶段", ("curve_link", "fit")), ("第二阶段", ("cems", "units"))]:
    for i, arm in enumerate(arms):
        for time, season in key.items():
            pre = old[(old.case == arm) & (old.gate == "All seven") & (old.period == time)].iloc[0]
            fresh = v.loc[stages[text][i], time]
            lines.append(
                [text, seen[i], season, pair(pre), pair(fresh), int(pre.passed), int(fresh.passed)]
            )
m += [md(["阶段", "方案", "时段", "前轮归档", "本次重跑", "前轮通过", "本次通过"], lines)]
(out / "seasonal.md").write_text("\n".join(m), encoding="utf8", newline="\n")
# Each baseline is compared with both others at the same clock hours.
a = f[f.period.isin(key)].copy()
a["protocol"] = "current"
archive = old[
    old.period.isin(key) & old.case.isin(["locked", "both", "curve_link", "fit", "cems", "units"])
].copy()
archive["protocol"] = "archived"
pd.concat([archive, a], ignore_index=True).to_csv(out / "archive_bridge.csv", index=False)
print("Validated paired table with", len(table), "rows")
