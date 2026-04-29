"""
瓶颈分析

核心思路：把每套模具的"总工作量÷兼容机台数"作为「每机摊薄分钟」。
如果该值已经远大于订单的交期窗口，那就是**调度算法层无解的硬瓶颈**，
唯一的对策是业务介入（拆批/外发）或资产投入（加同吨位机器）。

被 Streamlit 界面和命令行分析脚本共用。
"""

from __future__ import annotations

import math

import pandas as pd

from .time_utils import WORK_MINUTES_PER_DAY


def _processing_minutes_row(row) -> int:
    cycles = math.ceil(row["quantity"] / row["cavities"])
    return math.ceil(cycles * row["cycle_time_seconds"] / 60)


def analyze_bottleneck(
    orders: pd.DataFrame,
    machines: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """瓶颈分析，返回 (按模具, 按机台) 两张表

    by_mold 列：mold_id, 订单数, 总加工分钟, 兼容机台数, 每机摊薄分钟, 摊薄工作日
    by_machine 列：machine_id, tonnage, 兼容模具数, 兼容模具总工作量(分钟), 工作日
    """
    o = orders.copy()
    o["proc_min"] = o.apply(_processing_minutes_row, axis=1)

    by_mold = o.groupby("mold_id").agg(
        订单数=("order_id", "count"),
        总加工分钟=("proc_min", "sum"),
    ).reset_index()

    # 各模具兼容机台数
    compat_count: dict[str, int] = {}
    for _, row in machines.iterrows():
        for m in str(row["compatible_molds"]).split(","):
            m = m.strip()
            if m:
                compat_count[m] = compat_count.get(m, 0) + 1
    by_mold["兼容机台数"] = by_mold["mold_id"].map(compat_count).fillna(0).astype(int)

    safe_n = by_mold["兼容机台数"].clip(lower=1)
    by_mold["每机摊薄分钟"] = (by_mold["总加工分钟"] / safe_n).round(0).astype(int)
    by_mold["摊薄工作日"] = (by_mold["每机摊薄分钟"] / WORK_MINUTES_PER_DAY).round(2)
    by_mold = by_mold.sort_values("每机摊薄分钟", ascending=False).reset_index(drop=True)

    # 各机台兼容模具的总工作量
    mold_to_load = dict(zip(by_mold["mold_id"], by_mold["总加工分钟"]))
    rows = []
    for _, m in machines.iterrows():
        comp = [s.strip() for s in str(m["compatible_molds"]).split(",") if s.strip()]
        load = int(sum(mold_to_load.get(x, 0) for x in comp))
        rows.append({
            "machine_id": m["machine_id"],
            "tonnage": int(m["tonnage"]),
            "兼容模具数": len(comp),
            "兼容模具总工作量(分钟)": load,
            "工作日": round(load / WORK_MINUTES_PER_DAY, 2),
        })
    by_machine = pd.DataFrame(rows).sort_values("工作日", ascending=False).reset_index(drop=True)

    return by_mold, by_machine


def tonnage_tier_summary(
    orders: pd.DataFrame,
    machines: pd.DataFrame,
) -> pd.DataFrame:
    """按"最低兼容吨位"分组：每套模具归入"能跑它的最小吨位机"

    输出列：最低需求吨位, 可装该档的机台数, 模具清单, 工作量(分钟), 工作日

    逻辑要点：每个模具的"最低需求吨位"= 兼容它的机器中吨位最小的那一台。
    这个值是物理红线——该吨位以下的机器再多也接不了这些订单。
    """
    by_mold, _ = analyze_bottleneck(orders, machines)
    mold_load = dict(zip(by_mold["mold_id"], by_mold["总加工分钟"]))

    # 每个模具的最低兼容吨位
    mold_min_ton: dict[str, int] = {}
    for _, m in machines.iterrows():
        for c in [s.strip() for s in str(m["compatible_molds"]).split(",") if s.strip()]:
            t = int(m["tonnage"])
            if c not in mold_min_ton or t < mold_min_ton[c]:
                mold_min_ton[c] = t

    # 按吨位聚合
    by_tier: dict[int, dict] = {}
    for mold, ton in mold_min_ton.items():
        bucket = by_tier.setdefault(ton, {"模具": [], "工作量": 0})
        bucket["模具"].append(mold)
        bucket["工作量"] += int(mold_load.get(mold, 0))

    rows = []
    for ton in sorted(by_tier.keys()):
        info = by_tier[ton]
        n_eligible = int((machines["tonnage"] >= ton).sum())
        rows.append({
            "最低需求吨位": f"{ton}T",
            "可装该档的机台数": n_eligible,
            "模具清单": "、".join(sorted(info["模具"])),
            "模具数": len(info["模具"]),
            "工作量(分钟)": int(info["工作量"]),
            "工作日": round(info["工作量"] / WORK_MINUTES_PER_DAY, 2),
        })
    return pd.DataFrame(rows)


def compatible_machines_map(machines: pd.DataFrame) -> dict[str, list[str]]:
    """模具编号 -> 兼容机台清单（按吨位升序）"""
    result: dict[str, list[tuple[int, str]]] = {}
    for _, m in machines.iterrows():
        for c in [s.strip() for s in str(m["compatible_molds"]).split(",") if s.strip()]:
            result.setdefault(c, []).append((int(m["tonnage"]), m["machine_id"]))
    # 按吨位升序，输出 machine_id 列表
    return {k: [mid for _, mid in sorted(v)] for k, v in result.items()}


def diagnose_text(
    by_mold: pd.DataFrame,
    threshold_days: float = 5.0,
) -> tuple[str, list[str]]:
    """文字诊断结论 + 触发硬瓶颈的模具列表

    threshold_days：一周交期紧急单的"红线"摊薄工作日，超过认为是硬瓶颈
    """
    hard = by_mold[by_mold["摊薄工作日"] > threshold_days]
    if len(hard) == 0:
        return ("无硬瓶颈：所有模具的摊薄工作日均在 "
                f"{threshold_days} 天以内，延期主要来自调度顺序的优化空间。"), []

    mold_list = hard["mold_id"].tolist()
    detail = "、".join(
        f"{r['mold_id']}（{r['摊薄工作日']:.1f} 天）"
        for _, r in hard.iterrows()
    )
    msg = (
        f"检出硬瓶颈：{detail}。"
        f"这些模具的每机摊薄工作量已超过 {threshold_days} 天，"
        "对一周交期的急单几乎不可能准时——"
        "需要业务介入（拆批 / 外发）或资产投入（增加同吨位机器）。"
    )
    return msg, mold_list
