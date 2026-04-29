"""
甘特图可视化（Plotly）

把启发式/OR-Tools 输出的工作分钟时间还原为日历时间：
- 订单条按模具编号着色（同系列色调相近）
- 换模条用深灰，洗料条用浅灰
- 每天 22:00~次日 00:00 用浅灰背景标注"保养时段"
- 悬停展示订单号、产品、数量、起止时间、交期、延期分钟
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go

from .time_utils import WORK_MINUTES_PER_DAY, work_min_to_calendar


# 按系列分配色板：A 系列暖色（小件），B 系列冷蓝绿（中件），C 系列绿色（大件）
SERIES_PALETTES = {
    "A": ["#F4A261", "#E76F51", "#E9C46A", "#F28482"],
    "B": ["#264653", "#2A9D8F", "#457B9D", "#5E60CE"],
    "C": ["#43AA8B", "#90BE6D"],
}

CHANGEOVER_COLOR = "#555555"   # 异模换模（深灰）
PURGE_COLOR = "#BBBBBB"        # 同模换色（浅灰）
REST_BAND_COLOR = "rgba(220,220,220,0.45)"  # 保养时段背景
LATE_BORDER_COLOR = "#E63946"  # 延期订单红边
LATE_BORDER_WIDTH = 3


# ----------------------------- 内部工具 -----------------------------

def _build_color_map(schedule: pd.DataFrame) -> dict[str, str]:
    """模具编号 -> 颜色，按系列内出现顺序分配色板"""
    color_map: dict[str, str] = {}
    series_idx = {"A": 0, "B": 0, "C": 0}
    for mold in sorted(schedule["mold_id"].unique()):
        s = mold.split("-")[1][0]
        palette = SERIES_PALETTES.get(s, ["#888888"])
        color_map[mold] = palette[series_idx[s] % len(palette)]
        series_idx[s] = series_idx.get(s, 0) + 1
    return color_map


def _attach_calendar_columns(schedule: pd.DataFrame, start_anchor: pd.Timestamp) -> pd.DataFrame:
    """给排产表加上日历时间列（start_dt / end_dt / transition_start_dt）"""
    df = schedule.copy()
    df["start_dt"] = df["start_min"].apply(lambda m: work_min_to_calendar(m, start_anchor))
    df["end_dt"] = df["end_min"].apply(lambda m: work_min_to_calendar(m, start_anchor))
    df["transition_start_dt"] = (df["start_min"] - df["transition_minutes"]).apply(
        lambda m: work_min_to_calendar(max(m, 0), start_anchor)
    )
    return df


# ----------------------------- 主入口 -----------------------------

def gantt_chart(
    schedule_df: pd.DataFrame,
    today: datetime | None = None,
    title: str | None = None,
) -> go.Figure:
    """生成排产甘特图

    Y 轴=机台（IMM-01 在最上），X 轴=日历时间。
    """
    today = today or datetime.now()
    start_anchor = pd.Timestamp(today).normalize()

    sched = _attach_calendar_columns(schedule_df, start_anchor)
    color_map = _build_color_map(sched)
    machines = sorted(sched["machine_id"].unique())

    fig = go.Figure()

    # ---- 订单条（按模具分组，便于图例切换；延期订单加红边框） ----
    for mold in sorted(sched["mold_id"].unique()):
        sub = sched[sched["mold_id"] == mold]
        durations_ms = (sub["end_dt"] - sub["start_dt"]).dt.total_seconds() * 1000
        product_label = sub["product_name"].iloc[0].split("-")[0]
        is_late = sub["late_minutes"] > 0
        line_colors = [LATE_BORDER_COLOR if v else "rgba(0,0,0,0)" for v in is_late]
        line_widths = [LATE_BORDER_WIDTH if v else 0 for v in is_late]
        fig.add_trace(go.Bar(
            x=durations_ms,
            y=sub["machine_id"],
            base=sub["start_dt"],
            orientation="h",
            name=f"{mold} {product_label}",
            marker=dict(
                color=color_map[mold],
                line=dict(color=line_colors, width=line_widths),
            ),
            customdata=sub[[
                "order_id", "product_name", "color", "quantity",
                "priority", "due_date", "late_minutes",
                "processing_minutes", "start_dt", "end_dt",
            ]].values,
            hovertemplate=(
                "<b>%{customdata[0]}</b><br>"
                "%{customdata[1]}（颜色: %{customdata[2]}）<br>"
                "数量: %{customdata[3]:,} | 优先级: %{customdata[4]}<br>"
                "起: %{customdata[8]|%m-%d %H:%M}<br>"
                "止: %{customdata[9]|%m-%d %H:%M}<br>"
                "加工: %{customdata[7]} 分钟<br>"
                "交期: %{customdata[5]|%Y-%m-%d} | 延期: %{customdata[6]} 分钟"
                "<extra></extra>"
            ),
        ))

    # ---- 图例项：延期红边的说明（用一个不可见的 dummy trace） ----
    if (sched["late_minutes"] > 0).any():
        fig.add_trace(go.Bar(
            x=[None], y=[None],
            marker=dict(color="rgba(255,255,255,0)",
                        line=dict(color=LATE_BORDER_COLOR, width=LATE_BORDER_WIDTH)),
            name="延期订单",
            showlegend=True,
            hoverinfo="skip",
        ))

    # ---- 过渡条（换模/洗料） ----
    transitions = sched[sched["transition_minutes"] > 0]
    for t_type, color, label in [
        ("mold", CHANGEOVER_COLOR, "换模"),
        ("purge", PURGE_COLOR, "洗料"),
    ]:
        sub = transitions[transitions["transition_type"] == t_type]
        if not len(sub):
            continue
        durations_ms = (sub["start_dt"] - sub["transition_start_dt"]).dt.total_seconds() * 1000
        fig.add_trace(go.Bar(
            x=durations_ms,
            y=sub["machine_id"],
            base=sub["transition_start_dt"],
            orientation="h",
            name=label,
            marker_color=color,
            customdata=sub[["transition_minutes", "order_id"]].values,
            hovertemplate=f"{label}: %{{customdata[0]}} 分钟（接 %{{customdata[1]}}）<extra></extra>",
        ))

    # ---- 保养时段背景灰带（每天 22:00~次日 0:00） ----
    end_dt = sched["end_dt"].max()
    days = (end_dt.date() - start_anchor.date()).days + 2
    shapes = []
    for d in range(days):
        rest_start = start_anchor + timedelta(days=d, hours=22)
        rest_end = start_anchor + timedelta(days=d + 1)
        shapes.append(dict(
            type="rect",
            xref="x", yref="paper",
            x0=rest_start, x1=rest_end,
            y0=0, y1=1,
            fillcolor=REST_BAND_COLOR,
            line=dict(width=0),
            layer="below",
        ))

    if title is None:
        makespan_days = sched["end_min"].max() / WORK_MINUTES_PER_DAY
        title = (
            f"注塑排产甘特图（启发式）| {len(sched)} 单 | "
            f"总跨度 {makespan_days:.1f} 工作日"
        )

    fig.update_layout(
        title=title,
        barmode="overlay",
        xaxis=dict(title="日历时间", type="date"),
        yaxis=dict(
            title="机台",
            categoryorder="array",
            categoryarray=machines[::-1],  # 让 IMM-01 在顶端
        ),
        shapes=shapes,
        hovermode="closest",
        bargap=0.3,
        height=140 + 60 * len(machines),
        legend=dict(orientation="h", y=-0.18),
        margin=dict(l=80, r=40, t=70, b=80),
    )
    return fig


def save_html(fig: go.Figure, path: str | Path) -> Path:
    """保存为独立 HTML 文件（用 CDN 加载 plotly.js，文件小）"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fig.write_html(str(p), include_plotlyjs="cdn")
    return p
