"""
快速冒烟脚本：加载示例数据 + 业务校验 + 打印基础统计。
（不是 pytest 测试，是开发期的人工对账脚本）
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_loader import load_orders, load_machines, load_changeover  # noqa: E402
from src.data_validator import validate_all, DataValidationError  # noqa: E402


def main() -> None:
    data_dir = ROOT / "data"
    orders = load_orders(data_dir / "sample_orders.xlsx")
    machines = load_machines(data_dir / "sample_machines.xlsx")
    changeover = load_changeover(data_dir / "sample_changeover.xlsx")

    print(f"orders   shape={orders.shape}, dtypes:")
    print(orders.dtypes.to_string())
    print()
    print(f"machines shape={machines.shape}")
    print(f"changeover shape={changeover.shape}")
    print()

    try:
        validate_all(orders, machines, changeover)
        print("[OK] 业务校验通过")
    except DataValidationError as e:
        print(f"[FAIL] 校验失败: {e}")
        sys.exit(1)

    # ----- 基础统计 -----
    print("\n--- 订单统计 ---")
    print("优先级分布:", dict(orders["priority"].value_counts()))
    print("材料分布:", dict(orders["material"].value_counts()))
    print("颜色分布:", dict(orders["color"].value_counts()))
    print("模具使用频率(前 5):")
    print(orders["mold_id"].value_counts().head().to_string())

    # 加工时长估算（分钟）：(数量/腔数) * 单件工时秒 / 60
    proc_min = (orders["quantity"] / orders["cavities"] * orders["cycle_time_seconds"] / 60).round(1)
    orders_with_proc = orders.assign(proc_minutes=proc_min)
    total_proc_h = proc_min.sum() / 60
    print(f"\n累计加工时长（不含换模/洗料）: {total_proc_h:.1f} 小时")
    print("最长 5 个订单（分钟）:")
    print(
        orders_with_proc.nlargest(5, "proc_minutes")[
            ["order_id", "product_name", "quantity", "cavities", "cycle_time_seconds", "proc_minutes"]
        ].to_string(index=False)
    )

    # 交期紧迫度
    today = pd.Timestamp.now().normalize()
    orders["days_left"] = (orders["due_date"] - today).dt.days
    print("\n交期分布(天):")
    print(orders["days_left"].describe().round(1).to_string())
    urgent = orders[orders["days_left"] <= 3]
    print(f"\n3 天内到期的订单数: {len(urgent)}")

    # ----- 机台兼容性矩阵概览 -----
    print("\n--- 机台兼容覆盖 ---")
    for _, row in machines.iterrows():
        mods = row["compatible_molds"].split(",")
        cnt = orders[orders["mold_id"].isin(mods)].shape[0]
        print(f"  {row['machine_id']} ({row['tonnage']}T) 可承接 {cnt} 个订单, 当前挂模 {row['current_mold']}/{row['current_color']}")


if __name__ == "__main__":
    main()
