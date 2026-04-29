"""
三算法对比冒烟测试

跑示例数据 ->
  1. 朴素启发式（不考虑同模具跨机互斥，结果物理不可行 → 反面教材）
  2. 严格启发式（贪心 + 同模具硬约束）
  3. CP-SAT 全局求解
对比 KPI 与「同模具跨机并行违规次数」
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_loader import load_orders, load_machines, load_changeover  # noqa: E402
from src.data_validator import validate_all  # noqa: E402
from src.metrics import mold_parallel_violations  # noqa: E402
from src.scheduler_heuristic import (  # noqa: E402
    basic_metrics,
    schedule_heuristic,
    schedule_heuristic_strict,
)
from src.scheduler_ortools import schedule_cpsat  # noqa: E402


def main():
    data_dir = ROOT / "data"
    orders = load_orders(data_dir / "sample_orders.xlsx")
    machines = load_machines(data_dir / "sample_machines.xlsx")
    changeover = load_changeover(data_dir / "sample_changeover.xlsx")

    validate_all(orders, machines, changeover)

    pd.set_option("display.width", 200)
    pd.set_option("display.max_columns", 20)

    runs = []

    t0 = time.perf_counter()
    sch_h1 = schedule_heuristic(orders, machines, changeover)
    runs.append(("朴素启发式", sch_h1, time.perf_counter() - t0))

    t0 = time.perf_counter()
    sch_h2 = schedule_heuristic_strict(orders, machines, changeover)
    runs.append(("严格启发式", sch_h2, time.perf_counter() - t0))

    t0 = time.perf_counter()
    sch_o = schedule_cpsat(orders, machines, changeover, time_limit_seconds=30)
    runs.append(("CP-SAT", sch_o, time.perf_counter() - t0))

    # ---- KPI 对比 ----
    metrics_list = [(name, basic_metrics(sch), mold_parallel_violations(sch), elapsed)
                    for name, sch, elapsed in runs]

    # 横向对比表
    keys = list(metrics_list[0][1].keys())
    header = f"{'指标':<32} " + "".join(f"{name:>16}" for name, _, _, _ in metrics_list)
    print("\n" + header)
    print("-" * len(header))
    for k in keys:
        row = f"{k:<32} " + "".join(f"{str(m[k]):>16}" for _, m, _, _ in metrics_list)
        print(row)
    # 违规次数
    row = f"{'同模具跨机并行违规对数':<28} " + "".join(f"{v:>16}" for _, _, v, _ in metrics_list)
    print(row)
    # 求解耗时
    row = f"{'求解耗时':<32} " + "".join(
        f"{elapsed*1000:>14.0f}ms" for _, _, _, elapsed in metrics_list
    )
    print(row)

    print("\n📌 关键洞察：")
    print("  · 朴素启发式 makespan 看似最短，但同模具违规 > 0 → 物理不可行")
    print("  · 严格启发式 与 CP-SAT 都满足硬约束，可直接对比目标函数表现")
    print("  · CP-SAT 通过路径建模 + 全局优化进一步压低过渡总分钟")

    print("\n=== 各机台订单数 ===")
    df = pd.DataFrame({name: sch.groupby("machine_id").size() for name, sch, _ in runs}).fillna(0).astype(int)
    print(df.to_string())


if __name__ == "__main__":
    main()
