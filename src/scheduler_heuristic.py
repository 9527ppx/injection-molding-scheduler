"""
启发式排产算法

核心思路（贪心）：
1. 订单按"优先级 × 0.4 + 交期紧急度 × 0.6"综合分降序排序
2. 依次为每个订单选择最优机器：在所有兼容机器上模拟"插到当前末尾"，
   评分 = α × 过渡时间 + 完工时间（minutes），取最小值
3. 同模具天然倾向于排在同一机器上（同模过渡=0 或 20，远小于跨模 90+），
   不需要额外约束

时间单位：工作分钟（每天 22 小时），从规划起点 0 开始累加。
延期判断在 src/time_utils.py 中把交期换算成工作分钟。
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Optional

import pandas as pd

from .data_loader import MOLD_MASTER
from .time_utils import due_date_to_work_min


# ----------------------------- 常量 -----------------------------

PRIORITY_WEIGHT = {"高": 3, "中": 2, "低": 1}

# 评分权重：完工时间为主，换模时间为辅（避免单纯比完工导致忽略换模代价）
ALPHA_TRANSITION = 0.5
BETA_COMPLETION = 1.0

# 同模换色洗料分钟数（需求文档 264-284 行）
PURGE_MINUTES_SAME_MOLD_DIFF_COLOR = 20


# ----------------------------- 工具函数 -----------------------------

def _processing_minutes(quantity: int, cavities: int, cycle_seconds: float) -> int:
    """加工时长（工作分钟）= ceil(数量/腔数) × 单件工时秒 / 60，向上取整"""
    cycles = math.ceil(quantity / cavities)
    return math.ceil(cycles * cycle_seconds / 60)


def _transition_minutes(
    prev_mold: Optional[str],
    prev_color: Optional[str],
    next_mold: str,
    next_color: str,
    changeover: pd.DataFrame,
) -> tuple[int, str]:
    """计算两单之间的过渡分钟数和类型

    类型：
    - 'none': 同模同色，0 分钟
    - 'purge': 同模异色，洗料 20 分钟
    - 'mold': 异模换模，按矩阵值（跨材料的 +30 已在矩阵生成时合并）

    第一单时 prev_mold/prev_color 来自机器初始状态。
    """
    if prev_mold is None:
        # 机器空挂（理论不会发生于示例数据，留作扩展点）
        return int(changeover.loc[next_mold, next_mold]), "mold"

    if prev_mold == next_mold:
        if prev_color == next_color:
            return 0, "none"
        return PURGE_MINUTES_SAME_MOLD_DIFF_COLOR, "purge"

    return int(changeover.loc[prev_mold, next_mold]), "mold"


def _order_score(priority: str, due_date, today: datetime) -> float:
    """订单综合排序分：高优先级 + 紧急交期得分高，降序排"""
    pri = PRIORITY_WEIGHT.get(priority, 1)
    days_left = max((pd.Timestamp(due_date).date() - today.date()).days, 1)
    urgency = 1.0 / days_left
    return pri * 0.4 + urgency * 0.6


# ----------------------------- 主调度入口 -----------------------------

def schedule_heuristic(
    orders: pd.DataFrame,
    machines: pd.DataFrame,
    changeover: pd.DataFrame,
    today: datetime | None = None,
) -> pd.DataFrame:
    """对订单做启发式排产，返回排产结果 DataFrame

    返回列：
    - order_id, product_name, machine_id, mold_id, color, quantity, priority, due_date
    - transition_minutes, transition_type ('none'/'purge'/'mold')
    - processing_minutes
    - start_min, end_min, due_min, late_minutes（皆为工作分钟数）
    """
    today = today or datetime.now()

    # 1) 解析机器初始状态
    state: dict[str, dict] = {}
    machine_compat: dict[str, set[str]] = {}
    for _, m in machines.iterrows():
        mid = m["machine_id"]
        comp = {s.strip() for s in str(m["compatible_molds"]).split(",") if s.strip()}
        machine_compat[mid] = comp
        cur_mold = m["current_mold"] if pd.notna(m["current_mold"]) else None
        cur_color = m["current_color"] if pd.notna(m["current_color"]) else None
        state[mid] = {
            "current_mold": cur_mold,
            "current_color": cur_color,
            "free_at": 0,
        }

    # 2) 订单按综合分降序
    work = orders.copy()
    work["_score"] = work.apply(
        lambda o: _order_score(o["priority"], o["due_date"], today), axis=1
    )
    work = work.sort_values("_score", ascending=False).reset_index(drop=True)

    # 3) 贪心分配
    results = []
    for _, o in work.iterrows():
        proc = _processing_minutes(o["quantity"], o["cavities"], o["cycle_time_seconds"])

        # 找兼容机器
        candidates = [mid for mid, comp in machine_compat.items() if o["mold_id"] in comp]
        if not candidates:
            raise RuntimeError(
                f"订单 {o['order_id']} 模具 {o['mold_id']} 无兼容机台（应在校验阶段拦截）"
            )

        # 在每台候选机上评分
        best = None  # (score, mid, transition, t_type, completion)
        for mid in candidates:
            s = state[mid]
            t, t_type = _transition_minutes(
                s["current_mold"], s["current_color"],
                o["mold_id"], o["color"],
                changeover,
            )
            completion = s["free_at"] + t + proc
            score = ALPHA_TRANSITION * t + BETA_COMPLETION * completion
            if best is None or score < best[0]:
                best = (score, mid, t, t_type, completion)

        _, mid, t, t_type, completion = best
        s = state[mid]
        start = s["free_at"] + t
        end = completion

        # 更新机器状态
        s["current_mold"] = o["mold_id"]
        s["current_color"] = o["color"]
        s["free_at"] = end

        due_min = due_date_to_work_min(o["due_date"], today)
        late = max(0, end - due_min)

        results.append({
            "order_id": o["order_id"],
            "product_name": o["product_name"],
            "machine_id": mid,
            "mold_id": o["mold_id"],
            "color": o["color"],
            "quantity": int(o["quantity"]),
            "priority": o["priority"],
            "due_date": pd.Timestamp(o["due_date"]),
            "transition_minutes": int(t),
            "transition_type": t_type,
            "processing_minutes": int(proc),
            "start_min": int(start),
            "end_min": int(end),
            "due_min": int(due_min),
            "late_minutes": int(late),
        })

    # 按机台 + 开始时间排序输出，方便阅读
    schedule_df = pd.DataFrame(results)
    schedule_df = schedule_df.sort_values(["machine_id", "start_min"]).reset_index(drop=True)
    return schedule_df


# ----------------------------- 严格版启发式（带同模具硬约束）-----------------------------

def schedule_heuristic_strict(
    orders: pd.DataFrame,
    machines: pd.DataFrame,
    changeover: pd.DataFrame,
    today: datetime | None = None,
) -> pd.DataFrame:
    """启发式排产（严格版）：贪心 + 同模具跨机不并行硬约束

    与 schedule_heuristic 的差异：
    - 选机时计算开始时间为 max(机台释放时间 + 过渡, 模具释放时间)
    - 这模拟了"一套模具同时只能挂在一台机器上"的物理事实
    - 输出列与 schedule_heuristic 完全一致

    Why：原版 schedule_heuristic 没有跨机互斥模具，会得到物理不可行解
    （同一套 M-B03 模具同时在 IMM-04 和 IMM-05 上加工）。本函数补上这条约束，
    便于和 CP-SAT 在同一约束基线下比较纯算法优劣。
    """
    today = today or datetime.now()

    # 解析机器初始状态
    state: dict[str, dict] = {}
    machine_compat: dict[str, set[str]] = {}
    for _, m in machines.iterrows():
        mid = m["machine_id"]
        comp = {s.strip() for s in str(m["compatible_molds"]).split(",") if s.strip()}
        machine_compat[mid] = comp
        cur_mold = m["current_mold"] if pd.notna(m["current_mold"]) else None
        cur_color = m["current_color"] if pd.notna(m["current_color"]) else None
        state[mid] = {
            "current_mold": cur_mold,
            "current_color": cur_color,
            "free_at": 0,
        }

    # 模具释放时间（任一机台用完该模具的最晚时刻）
    mold_release: dict[str, int] = {}

    # 订单按综合分降序
    work = orders.copy()
    work["_score"] = work.apply(
        lambda o: _order_score(o["priority"], o["due_date"], today), axis=1
    )
    work = work.sort_values("_score", ascending=False).reset_index(drop=True)

    results = []
    for _, o in work.iterrows():
        proc = _processing_minutes(o["quantity"], o["cavities"], o["cycle_time_seconds"])

        candidates = [mid for mid, comp in machine_compat.items() if o["mold_id"] in comp]
        if not candidates:
            raise RuntimeError(
                f"订单 {o['order_id']} 模具 {o['mold_id']} 无兼容机台（应在校验阶段拦截）"
            )

        mold_busy_until = mold_release.get(o["mold_id"], 0)

        best = None  # (score, mid, transition, t_type, start, completion)
        for mid in candidates:
            s = state[mid]
            t, t_type = _transition_minutes(
                s["current_mold"], s["current_color"],
                o["mold_id"], o["color"],
                changeover,
            )
            # 关键：开始时间必须同时让机台空闲、且模具空闲
            machine_ready = s["free_at"] + t
            actual_start = max(machine_ready, mold_busy_until)
            completion = actual_start + proc
            score = ALPHA_TRANSITION * t + BETA_COMPLETION * completion
            if best is None or score < best[0]:
                best = (score, mid, t, t_type, actual_start, completion)

        _, mid, t, t_type, start, end = best
        s = state[mid]

        # 更新机台状态
        s["current_mold"] = o["mold_id"]
        s["current_color"] = o["color"]
        s["free_at"] = end
        # 更新模具释放时间
        mold_release[o["mold_id"]] = end

        due_min = due_date_to_work_min(o["due_date"], today)
        late = max(0, end - due_min)

        results.append({
            "order_id": o["order_id"],
            "product_name": o["product_name"],
            "machine_id": mid,
            "mold_id": o["mold_id"],
            "color": o["color"],
            "quantity": int(o["quantity"]),
            "priority": o["priority"],
            "due_date": pd.Timestamp(o["due_date"]),
            "transition_minutes": int(t),
            "transition_type": t_type,
            "processing_minutes": int(proc),
            "start_min": int(start),
            "end_min": int(end),
            "due_min": int(due_min),
            "late_minutes": int(late),
        })

    schedule_df = pd.DataFrame(results)
    schedule_df = schedule_df.sort_values(["machine_id", "start_min"]).reset_index(drop=True)
    return schedule_df


# ----------------------------- 基础指标 -----------------------------

def basic_metrics(schedule_df: pd.DataFrame) -> dict:
    """快速汇总指标（详细 KPI 由 metrics.py 在第 4 步实现）"""
    n_total = len(schedule_df)
    mold_changes = schedule_df["transition_type"].eq("mold").sum()
    purges = schedule_df["transition_type"].eq("purge").sum()
    mold_min = int(schedule_df.loc[schedule_df["transition_type"] == "mold", "transition_minutes"].sum())
    purge_min = int(schedule_df.loc[schedule_df["transition_type"] == "purge", "transition_minutes"].sum())
    on_time = (schedule_df["late_minutes"] == 0).sum()
    avg_late = schedule_df["late_minutes"].mean()
    makespan = int(schedule_df["end_min"].max())

    return {
        "总订单数": n_total,
        "换模次数": int(mold_changes),
        "换模总分钟": mold_min,
        "洗料次数（同模换色）": int(purges),
        "洗料总分钟": purge_min,
        "过渡总分钟（换模+洗料）": mold_min + purge_min,
        "准时订单数": int(on_time),
        "准时率": f"{on_time / n_total * 100:.1f}%" if n_total else "N/A",
        "平均延期分钟": f"{avg_late:.1f}",
        "总跨度（工作分钟）": makespan,
        "总跨度（工作日近似）": f"{makespan / (22 * 60):.2f} 天",
    }
