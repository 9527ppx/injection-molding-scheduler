"""
排产 KPI 指标

输入约定：
- schedule_df 列：order_id, machine_id, mold_id, start_min, end_min,
  transition_minutes, transition_type, processing_minutes, late_minutes
- orders / machines 是原始输入（保留以便后续做完整性校验）

时间单位：工作分钟（与 scheduler_heuristic 保持一致）
"""

from __future__ import annotations

import pandas as pd


# ----------------------------- 过渡（换模 + 洗料）-----------------------------

def total_changeover_count(schedule: pd.DataFrame) -> int:
    """异模换模次数（不含同模换色洗料）"""
    return int((schedule["transition_type"] == "mold").sum())


def total_changeover_minutes(schedule: pd.DataFrame) -> int:
    """异模换模总分钟数"""
    return int(schedule.loc[schedule["transition_type"] == "mold", "transition_minutes"].sum())


def total_purging_count(schedule: pd.DataFrame) -> int:
    """同模换色洗料次数"""
    return int((schedule["transition_type"] == "purge").sum())


def total_purging_minutes(schedule: pd.DataFrame) -> int:
    """同模换色洗料总分钟数"""
    return int(schedule.loc[schedule["transition_type"] == "purge", "transition_minutes"].sum())


def total_transition_minutes(schedule: pd.DataFrame) -> int:
    """总过渡时间 = 换模 + 洗料（隐性成本，越低越好）"""
    return total_changeover_minutes(schedule) + total_purging_minutes(schedule)


# ----------------------------- 准时率 / 延期 -----------------------------

def on_time_delivery_rate(schedule: pd.DataFrame) -> float:
    """准时率（百分比，0~100）"""
    if len(schedule) == 0:
        return 0.0
    on_time = (schedule["late_minutes"] == 0).sum()
    return round(on_time / len(schedule) * 100, 1)


def average_lateness(schedule: pd.DataFrame) -> float:
    """所有订单的平均延期分钟数（含未延期的 0）"""
    if len(schedule) == 0:
        return 0.0
    return round(float(schedule["late_minutes"].mean()), 1)


def average_lateness_of_late_orders(schedule: pd.DataFrame) -> float:
    """仅延期订单的平均延期分钟数（用于评估"延期严重程度"）"""
    late = schedule[schedule["late_minutes"] > 0]
    if len(late) == 0:
        return 0.0
    return round(float(late["late_minutes"].mean()), 1)


# ----------------------------- 利用率 -----------------------------

def machine_utilization(schedule: pd.DataFrame, machines: pd.DataFrame) -> dict:
    """每台机的利用率（百分比）

    分子：该机加工分钟 + 过渡分钟（机器实际占用时长）
    分母：整个排产的 makespan（最大完工时间），反映"在规划期内的繁忙程度"

    没分到任何订单的机台利用率为 0。
    """
    if len(schedule) == 0:
        return {m: 0.0 for m in machines["machine_id"]}

    makespan = int(schedule["end_min"].max())
    if makespan == 0:
        return {m: 0.0 for m in machines["machine_id"]}

    util = {}
    for mid in machines["machine_id"]:
        sub = schedule[schedule["machine_id"] == mid]
        busy = int(sub["processing_minutes"].sum() + sub["transition_minutes"].sum())
        util[mid] = round(busy / makespan * 100, 1)
    return util


# ----------------------------- 物理硬约束违规 -----------------------------

def mold_parallel_violations(schedule: pd.DataFrame) -> int:
    """同模具跨机时间区间相交的对数

    一套模具物理上同一时刻只能挂在一台机器上加工。
    若 schedule 中有同 mold_id 跨机时间重叠，即违反此硬约束，方案不可执行。
    朴素启发式没有该约束，可能 > 0；严格启发式 / CP-SAT 应恒为 0。
    """
    v = 0
    for mid in schedule["mold_id"].unique():
        sub = schedule[schedule["mold_id"] == mid].sort_values("start_min")
        if len(sub) <= 1:
            continue
        rows = sub[["machine_id", "start_min", "end_min"]].values.tolist()
        for i in range(len(rows) - 1):
            for j in range(i + 1, len(rows)):
                a, b = rows[i], rows[j]
                if a[0] != b[0] and a[1] < b[2] and b[1] < a[2]:
                    v += 1
    return v


# ----------------------------- 综合摘要 -----------------------------

def summary_metrics(
    schedule: pd.DataFrame,
    orders: pd.DataFrame,
    machines: pd.DataFrame,
) -> dict:
    """一次返回一组核心 KPI，给 Streamlit 的 KPI 卡片直接用"""
    util = machine_utilization(schedule, machines)
    avg_util = round(sum(util.values()) / len(util), 1) if util else 0.0
    makespan = int(schedule["end_min"].max()) if len(schedule) else 0

    return {
        "total_orders": len(schedule),
        "total_changeover_count": total_changeover_count(schedule),
        "total_changeover_minutes": total_changeover_minutes(schedule),
        "total_purging_count": total_purging_count(schedule),
        "total_purging_minutes": total_purging_minutes(schedule),
        "total_transition_minutes": total_transition_minutes(schedule),
        "on_time_rate": on_time_delivery_rate(schedule),
        "average_lateness_minutes": average_lateness(schedule),
        "average_lateness_of_late_orders": average_lateness_of_late_orders(schedule),
        "late_order_count": int((schedule["late_minutes"] > 0).sum()) if len(schedule) else 0,
        "machine_utilization": util,
        "avg_machine_utilization": avg_util,
        "makespan_minutes": makespan,
        "mold_parallel_violations": mold_parallel_violations(schedule),
    }
