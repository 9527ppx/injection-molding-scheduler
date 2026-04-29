"""
可视化冒烟脚本

跑示例数据 -> 启发式排产 -> 输出综合 KPI -> 保存甘特图 HTML
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_loader import load_orders, load_machines, load_changeover  # noqa: E402
from src.data_validator import validate_all  # noqa: E402
from src.scheduler_heuristic import schedule_heuristic  # noqa: E402
from src.metrics import summary_metrics  # noqa: E402
from src.visualizer import gantt_chart, save_html  # noqa: E402


def _print_metrics(m: dict) -> None:
    print(f"  总订单数: {m['total_orders']}")
    print(f"  换模次数: {m['total_changeover_count']} 次 / {m['total_changeover_minutes']} 分钟")
    print(f"  洗料次数: {m['total_purging_count']} 次 / {m['total_purging_minutes']} 分钟")
    print(f"  过渡总分钟: {m['total_transition_minutes']}（换模 + 洗料隐性成本）")
    print(f"  准时率: {m['on_time_rate']}%（延期订单 {m['late_order_count']} 单）")
    print(f"  平均延期分钟: {m['average_lateness_minutes']}（仅延期单平均: {m['average_lateness_of_late_orders']}）")
    print(f"  平均机台利用率: {m['avg_machine_utilization']}%")
    print(f"  总跨度: {m['makespan_minutes']} 分钟（{m['makespan_minutes'] / (22 * 60):.2f} 工作日）")
    print("  各机台利用率:")
    for mid, u in m["machine_utilization"].items():
        print(f"    {mid}: {u}%")


def main():
    data_dir = ROOT / "data"
    out_dir = ROOT / "output"

    orders = load_orders(data_dir / "sample_orders.xlsx")
    machines = load_machines(data_dir / "sample_machines.xlsx")
    changeover = load_changeover(data_dir / "sample_changeover.xlsx")
    validate_all(orders, machines, changeover)

    schedule = schedule_heuristic(orders, machines, changeover)

    print("\n=== 综合 KPI ===")
    metrics = summary_metrics(schedule, orders, machines)
    _print_metrics(metrics)

    fig = gantt_chart(schedule)
    html_path = save_html(fig, out_dir / "gantt_heuristic.html")
    print(f"\n甘特图已保存: {html_path}")
    print("用浏览器打开即可查看（文件用 CDN 加载 plotly.js，需要联网）")


if __name__ == "__main__":
    main()
