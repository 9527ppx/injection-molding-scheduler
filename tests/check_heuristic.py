"""
启发式排产冒烟测试

跑示例数据 -> 启发式算法 -> 打印排产明细 + 基础指标
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

# 把项目根加进 sys.path 以便 from src.xxx 导入
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_loader import load_orders, load_machines, load_changeover  # noqa: E402
from src.data_validator import validate_all  # noqa: E402
from src.scheduler_heuristic import schedule_heuristic, basic_metrics  # noqa: E402


def main():
    data_dir = ROOT / "data"
    orders = load_orders(data_dir / "sample_orders.xlsx")
    machines = load_machines(data_dir / "sample_machines.xlsx")
    changeover = load_changeover(data_dir / "sample_changeover.xlsx")

    validate_all(orders, machines, changeover)

    schedule = schedule_heuristic(orders, machines, changeover)

    pd.set_option("display.width", 200)
    pd.set_option("display.max_columns", 20)

    cols = [
        "machine_id", "order_id", "mold_id", "color",
        "priority", "quantity",
        "transition_minutes", "transition_type",
        "processing_minutes",
        "start_min", "end_min", "due_min", "late_minutes",
    ]

    print("\n=== 排产明细前 20 行（按机台 + 开始时间排序）===")
    print(schedule[cols].head(20).to_string(index=False))

    print("\n=== 各机台订单数 ===")
    print(schedule.groupby("machine_id").size().to_string())

    print("\n=== 基础指标 ===")
    for k, v in basic_metrics(schedule).items():
        print(f"  {k}: {v}")

    # 延期订单清单（如有）
    late = schedule[schedule["late_minutes"] > 0]
    if len(late):
        print("\n=== 延期订单（按延期分钟降序）===")
        print(
            late.sort_values("late_minutes", ascending=False)[
                ["order_id", "machine_id", "mold_id", "priority",
                 "due_min", "end_min", "late_minutes"]
            ].to_string(index=False)
        )
    else:
        print("\n=== 延期订单：无 ===")


if __name__ == "__main__":
    main()
