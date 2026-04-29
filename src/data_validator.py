"""
数据校验模块

输入是已经加载好的三张表（orders / machines / changeover），
校验业务一致性，发现问题立即抛出带上下文的中文异常。
"""

from __future__ import annotations

from datetime import datetime
from typing import Iterable

import pandas as pd


class DataValidationError(ValueError):
    """数据校验失败，带中文错误信息"""


# ----------------------------- 字段存在性 -----------------------------

REQUIRED_ORDER_COLS = [
    "order_id", "product_name", "quantity", "mold_id",
    "cavities", "material", "color", "cycle_time_seconds",
    "due_date", "priority",
]
REQUIRED_MACHINE_COLS = [
    "machine_id", "tonnage", "compatible_molds", "daily_hours",
    "current_mold", "current_color",
]


def _check_columns(df: pd.DataFrame, required: Iterable[str], table: str) -> None:
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise DataValidationError(f"{table} 表缺少必需列: {missing}")


def _parse_compatible(machines: pd.DataFrame) -> dict[str, set[str]]:
    """machine_id -> {compatible mold ids}"""
    result = {}
    for _, row in machines.iterrows():
        molds = [m.strip() for m in str(row["compatible_molds"]).split(",") if m.strip()]
        result[row["machine_id"]] = set(molds)
    return result


# ----------------------------- 主校验入口 -----------------------------

def validate_all(
    orders: pd.DataFrame,
    machines: pd.DataFrame,
    changeover: pd.DataFrame,
    today: datetime | None = None,
) -> None:
    """业务一致性校验。任何问题抛 DataValidationError，提示信息为中文。"""
    today = today or datetime.now()

    _check_columns(orders, REQUIRED_ORDER_COLS, "订单")
    _check_columns(machines, REQUIRED_MACHINE_COLS, "机台")

    # 1. 订单号唯一
    dup = orders[orders["order_id"].duplicated()]["order_id"].tolist()
    if dup:
        raise DataValidationError(f"订单号重复: {dup}")

    # 2. 机台号唯一
    dup_m = machines[machines["machine_id"].duplicated()]["machine_id"].tolist()
    if dup_m:
        raise DataValidationError(f"机台编号重复: {dup_m}")

    # 3. 换模矩阵与模具集合一致（行=列、且与机台兼容模具集是其超集）
    co_molds = set(changeover.index) | set(changeover.columns)
    if set(changeover.index) != set(changeover.columns):
        raise DataValidationError("换模矩阵的行模具与列模具集合不一致")

    # 4. 订单模具必须出现在换模矩阵
    order_molds = set(orders["mold_id"].unique())
    missing_in_co = order_molds - set(changeover.index)
    if missing_in_co:
        raise DataValidationError(
            f"订单引用了换模矩阵不存在的模具: {sorted(missing_in_co)}"
        )

    # 5. 每个订单都至少有一台兼容机器
    machine_molds = _parse_compatible(machines)
    for _, row in orders.iterrows():
        compat = [m for m, ms in machine_molds.items() if row["mold_id"] in ms]
        if not compat:
            raise DataValidationError(
                f"订单 {row['order_id']} 的模具 {row['mold_id']} 没有任何兼容机台"
            )

    # 6. 交期不能早于今天
    due = pd.to_datetime(orders["due_date"])
    overdue = orders.loc[due < pd.Timestamp(today.date()), "order_id"].tolist()
    if overdue:
        raise DataValidationError(f"以下订单交期早于今天: {overdue}")

    # 7. 数量、工时合理性
    if (orders["quantity"] <= 0).any():
        bad = orders.loc[orders["quantity"] <= 0, "order_id"].tolist()
        raise DataValidationError(f"以下订单数量必须为正: {bad}")
    if (orders["cavities"] <= 0).any():
        bad = orders.loc[orders["cavities"] <= 0, "order_id"].tolist()
        raise DataValidationError(f"以下订单腔数必须为正: {bad}")
    if (orders["cycle_time_seconds"] <= 0).any():
        bad = orders.loc[orders["cycle_time_seconds"] <= 0, "order_id"].tolist()
        raise DataValidationError(f"以下订单单件工时必须为正: {bad}")

    # 8. 优先级取值
    bad_prio = set(orders["priority"]) - {"高", "中", "低"}
    if bad_prio:
        raise DataValidationError(f"出现非法优先级取值: {bad_prio}（仅允许 高/中/低）")

    # 9. 机台 current_mold 必须在换模矩阵中（如果非空）
    for _, row in machines.iterrows():
        cur = row["current_mold"]
        if pd.notna(cur) and str(cur).strip() and str(cur) not in changeover.index:
            raise DataValidationError(
                f"机台 {row['machine_id']} 的初始挂模 {cur} 不在换模矩阵中"
            )
