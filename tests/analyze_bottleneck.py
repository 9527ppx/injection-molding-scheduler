"""
瓶颈分析：是机台不够，还是兼容性失衡？
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import math

import pandas as pd

from src.data_loader import load_orders, load_machines, load_changeover  # noqa: E402


def main():
    data_dir = ROOT / "data"
    orders = load_orders(data_dir / "sample_orders.xlsx")
    machines = load_machines(data_dir / "sample_machines.xlsx")
    load_changeover(data_dir / "sample_changeover.xlsx")  # 只确认能读

    # 1) 每套模具的工作量（分钟）= 同模订单累计加工时长
    orders["proc_min"] = orders.apply(
        lambda r: math.ceil(math.ceil(r["quantity"] / r["cavities"])
                            * r["cycle_time_seconds"] / 60),
        axis=1,
    )
    by_mold = orders.groupby("mold_id").agg(
        订单数=("order_id", "count"),
        总加工分钟=("proc_min", "sum"),
        平均腔数=("cavities", "mean"),
        平均工时秒=("cycle_time_seconds", "mean"),
    ).sort_values("总加工分钟", ascending=False)

    # 2) 每套模具有几台兼容机
    compat_count = {}
    for _, row in machines.iterrows():
        for m in str(row["compatible_molds"]).split(","):
            m = m.strip()
            compat_count[m] = compat_count.get(m, 0) + 1
    by_mold["兼容机台数"] = by_mold.index.map(compat_count)

    # 3) 摊到每台兼容机的"理论最低占机时间"
    by_mold["每机摊薄分钟"] = (by_mold["总加工分钟"] / by_mold["兼容机台数"]).round(0).astype(int)
    by_mold["≈工作日"] = (by_mold["每机摊薄分钟"] / (22 * 60)).round(2)

    pd.set_option("display.width", 200)
    pd.set_option("display.max_columns", 20)

    print("\n=== 各模具工作量 + 兼容机台数 ===")
    print(by_mold.to_string())

    # 4) 重点对比 M-B03 和 M-C01
    print("\n=== 瓶颈对比（按每机摊薄分钟降序）===")
    bottleneck = by_mold.sort_values("每机摊薄分钟", ascending=False).head(5)
    print(bottleneck[["订单数", "总加工分钟", "兼容机台数", "每机摊薄分钟", "≈工作日"]].to_string())

    # 5) 各机台理论可承担的总工时（按其兼容模具的工作量比例分配上限）
    print("\n=== 各机台兼容模具工作量（仅看绝对值，不计排队）===")
    rows = []
    for _, m in machines.iterrows():
        comp = [s.strip() for s in str(m["compatible_molds"]).split(",")]
        load = int(by_mold.loc[by_mold.index.intersection(comp), "总加工分钟"].sum())
        rows.append({
            "machine_id": m["machine_id"],
            "tonnage": m["tonnage"],
            "兼容模具数": len(comp),
            "兼容模具总工作量(分钟)": load,
            "≈工作日": round(load / (22 * 60), 2),
        })
    df = pd.DataFrame(rows)
    print(df.to_string(index=False))


if __name__ == "__main__":
    main()
