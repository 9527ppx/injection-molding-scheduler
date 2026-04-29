"""
注塑排产助手 v1.0 - Streamlit 主入口

启动：
    streamlit run app.py
"""

from __future__ import annotations

import time
from io import BytesIO
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

from src.bottleneck import (
    analyze_bottleneck,
    compatible_machines_map,
    diagnose_text,
    tonnage_tier_summary,
)
from src.data_loader import (
    load_changeover,
    load_machines,
    load_orders,
)
from src.data_validator import DataValidationError, validate_all
from src.metrics import summary_metrics
from src.scheduler_heuristic import schedule_heuristic, schedule_heuristic_strict
from src.scheduler_ortools import schedule_cpsat
from src.visualizer import gantt_chart


ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"


# ----------------------------- 页面配置 -----------------------------

st.set_page_config(
    page_title="注塑排产助手",
    page_icon="🏭",
    layout="wide",
)

ss = st.session_state
ss.setdefault("orders", None)
ss.setdefault("machines", None)
ss.setdefault("changeover", None)
ss.setdefault("schedule", None)
ss.setdefault("metrics", None)
ss.setdefault("data_source_label", "尚未加载")
ss.setdefault("algo_name", "")
ss.setdefault("compare_results", None)
ss.setdefault("compare_signature", None)


# ----------------------------- 工具函数 -----------------------------

def _load_sample():
    ss.orders = load_orders(DATA_DIR / "sample_orders.xlsx")
    ss.machines = load_machines(DATA_DIR / "sample_machines.xlsx")
    ss.changeover = load_changeover(DATA_DIR / "sample_changeover.xlsx")
    ss.data_source_label = "示例数据（30 单 / 6 机 / 10 模具）"
    ss.schedule = None
    ss.metrics = None


def _load_uploaded(orders_file, machines_file, changeover_file):
    ss.orders = load_orders(orders_file)
    ss.machines = load_machines(machines_file)
    ss.changeover = load_changeover(changeover_file)
    ss.data_source_label = "用户上传"
    ss.schedule = None
    ss.metrics = None


# ----------------------------- 侧边栏 -----------------------------

with st.sidebar:
    st.title("🏭 注塑排产助手 v1.0")
    st.caption("日用品注塑厂 MVP | 启发式 + OR-Tools 双算法")

    st.subheader("数据源")
    if st.button("使用示例数据", width="stretch"):
        _load_sample()

    orders_file = st.file_uploader("订单 (.xlsx)", type=["xlsx"], key="up_orders")
    machines_file = st.file_uploader("机台 (.xlsx)", type=["xlsx"], key="up_machines")
    changeover_file = st.file_uploader("换模矩阵 (.xlsx)", type=["xlsx"], key="up_co")
    if orders_file and machines_file and changeover_file:
        if st.button("加载上传文件", width="stretch"):
            try:
                _load_uploaded(orders_file, machines_file, changeover_file)
                st.toast("已加载上传文件", icon="✅")
            except Exception as e:
                st.error(f"加载失败：{e}")

    st.divider()
    st.subheader("算法")
    algo = st.radio(
        "选择算法",
        ["朴素启发式（不严格）", "严格启发式", "OR-Tools (CP-SAT)"],
        index=2,  # 默认 CP-SAT
        help=(
            "· **朴素启发式**：贪心，不考虑同模具跨机互斥 → 解物理不可行（仅作对照）\n"
            "· **严格启发式**：贪心 + 同模具硬约束 → 物理可行的快速近似\n"
            "· **CP-SAT**：全局最优求解，目标 minimize(α×过渡 + β×延期)"
        ),
    )
    is_cpsat = algo.startswith("OR")
    alpha = st.slider("换模权重 α", 0.0, 5.0, 1.0, 0.5, disabled=not is_cpsat)
    beta = st.slider("延期权重 β", 0, 50, 10, 1, disabled=not is_cpsat)
    timeout = st.number_input("求解超时（秒）", 5, 300, 30, disabled=not is_cpsat)
    if not is_cpsat:
        st.caption("ℹ️ α/β/超时仅对 CP-SAT 生效")

    st.divider()
    run_clicked = st.button("▶ 开始排产", type="primary", width="stretch",
                            disabled=ss.orders is None)

    st.caption(f"当前数据源：**{ss.data_source_label}**")


# ----------------------------- 主区域 -----------------------------

st.title("注塑排产结果")

if ss.orders is None:
    st.info("👈 请在左侧加载示例数据或上传 Excel 后点击「开始排产」")
    st.stop()


# ---- 数据概览 ----
oc1, oc2, oc3, oc4 = st.columns(4)
oc1.metric("订单数", len(ss.orders))
oc2.metric("机台数", len(ss.machines))
oc3.metric("模具数", ss.orders["mold_id"].nunique())
急单 = (ss.orders["priority"] == "高").sum()
oc4.metric("高优先级单数", int(急单))


# ---- 触发排产 ----
if run_clicked:
    try:
        validate_all(ss.orders, ss.machines, ss.changeover)
    except DataValidationError as e:
        st.error(f"❌ 数据校验失败：{e}")
        st.stop()

    try:
        if algo.startswith("朴素"):
            with st.spinner("朴素启发式排产中..."):
                ss.schedule = schedule_heuristic(ss.orders, ss.machines, ss.changeover)
        elif algo.startswith("严格"):
            with st.spinner("严格启发式排产中..."):
                ss.schedule = schedule_heuristic_strict(ss.orders, ss.machines, ss.changeover)
        else:
            with st.spinner(f"CP-SAT 求解中（最长 {timeout}s）..."):
                ss.schedule = schedule_cpsat(
                    ss.orders, ss.machines, ss.changeover,
                    alpha=alpha, beta=beta, time_limit_seconds=int(timeout),
                )
        ss.metrics = summary_metrics(ss.schedule, ss.orders, ss.machines)
        ss.algo_name = algo
    except Exception as e:
        st.error(f"❌ 排产失败：{e}")
        st.stop()
    st.toast(f"排产完成（{algo}）", icon="🎉")


if ss.schedule is None:
    st.info("点击侧边栏「开始排产」生成结果")
    st.stop()


# ---- KPI 卡片 ----
m = ss.metrics
st.subheader(f"核心 KPI · 当前算法：{ss.algo_name or '?'}")

# 检测同模具跨机违规（朴素启发式可能 > 0，作为反面教材）
violations = m["mold_parallel_violations"]
if violations > 0:
    st.error(
        f"⚠️ **本算法解物理不可行**：同模具跨机时间重叠 **{violations}** 对。"
        "一套模具同时只能挂在一台机器上——朴素贪心忽略了这个硬约束，"
        "所以看似 KPI 很好（makespan 短、过渡少），实际车间无法执行。"
        "请换「严格启发式」或「CP-SAT」获取真实可行解。"
    )
k1, k2, k3, k4, k5 = st.columns(5)
k1.metric(
    "过渡总分钟",
    f"{m['total_transition_minutes']}",
    help=f"换模 {m['total_changeover_count']} 次 / "
         f"洗料 {m['total_purging_count']} 次（隐性成本）",
)
k2.metric(
    "洗料次数",
    m["total_purging_count"],
    help=f"同模换色洗料共 {m['total_purging_minutes']} 分钟。"
         "这是日用品厂常被忽视的成本项。",
)
k3.metric(
    "准时率",
    f"{m['on_time_rate']}%",
    help=f"延期 {m['late_order_count']} 单 | "
         f"延期单平均迟 {m['average_lateness_of_late_orders']} 分钟",
)
k4.metric(
    "平均机台利用率",
    f"{m['avg_machine_utilization']}%",
    help="加工 + 过渡占整个排产 makespan 的比例",
)
# 第 5 卡：物理硬约束违规（"红色 delta"=不可行；"绿色 ✓"=合规）
if violations > 0:
    k5.metric(
        "同模具违规",
        f"{violations} 对",
        delta=f"{violations} 不可行",
        delta_color="inverse",
        help="一套模具同时只能挂一台机。该数 > 0 说明方案物理不可执行。",
    )
else:
    k5.metric(
        "同模具违规",
        "0 ✓",
        help="一套模具同时只能挂一台机。该指标 = 0 表示方案物理可执行。",
    )


# ---- 甘特图 ----
st.subheader("排产甘特图")
st.caption("🟥 红边订单为延期 | 深灰=换模 | 浅灰=洗料 | 浅灰背景=每天保养时段")
fig = gantt_chart(ss.schedule)
st.plotly_chart(fig, width="stretch")


# ----------------------------- Tabs -----------------------------

tab1, tab2, tab3, tab4 = st.tabs(["📋 排产明细", "📊 机台利用率", "🔍 瓶颈分析", "🆚 算法对比"])


with tab1:
    # 兼容机台清单（按吨位升序）：方便用户验证为什么某单只能上某机
    compat_map = compatible_machines_map(ss.machines)
    detail = ss.schedule.copy()
    detail["兼容机台"] = detail["mold_id"].map(lambda mid: "、".join(compat_map.get(mid, [])))

    show_cols = [
        "machine_id", "order_id", "mold_id", "兼容机台",
        "color", "priority", "quantity",
        "transition_minutes", "transition_type",
        "processing_minutes", "start_min", "end_min",
        "due_min", "late_minutes",
    ]
    st.caption(
        "💡 「兼容机台」列展示该订单物理上可用的所有机台（按吨位升序）。"
        "若只列了 1~2 台，说明这单被吨位约束锁死，调度算法无法把它拆给其他机。"
    )
    st.dataframe(detail[show_cols], width="stretch", hide_index=True)

    buf = BytesIO()
    detail[show_cols].to_excel(buf, index=False)
    st.download_button(
        "⬇ 下载排产明细 (Excel)",
        buf.getvalue(),
        file_name="schedule.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


with tab2:
    util_df = pd.DataFrame([
        {"machine_id": k, "利用率": v} for k, v in m["machine_utilization"].items()
    ])
    fig_u = px.bar(
        util_df,
        x="machine_id", y="利用率",
        text="利用率",
        color="利用率",
        color_continuous_scale="RdYlGn_r",
        range_color=[0, 100],
    )
    fig_u.update_traces(texttemplate="%{text}%", textposition="outside")
    fig_u.update_layout(
        showlegend=False,
        yaxis_title="利用率（%）",
        yaxis_range=[0, 110],
        height=380,
    )
    st.plotly_chart(fig_u, width="stretch")
    st.caption(
        f"平均利用率 {m['avg_machine_utilization']}%。"
        "若同时存在很高（≥90%）和很低（≤30%）的机台，"
        "说明兼容性失衡，参见「瓶颈分析」标签。"
    )


with tab3:
    st.markdown(
        """
**逻辑**：每套模具的「总工作量 ÷ 兼容机台数」= 每机摊薄分钟。
如果摊薄值已超过订单交期对应的工作天数，那是**调度算法层无解的硬瓶颈**——
要么减订单（拆批/外发），要么加同吨位机器，光改算法救不了。
"""
    )

    by_mold, by_machine = analyze_bottleneck(ss.orders, ss.machines)

    # 模具瓶颈表
    st.markdown("#### 模具工作量（每机摊薄越大越是瓶颈）")
    threshold = 5.0  # 工作日红线
    def _hl_mold(row):
        bad = row["摊薄工作日"] > threshold
        return ['background-color: #FEE; color: #C00; font-weight: bold' if bad else ''
                for _ in row]
    st.dataframe(
        by_mold.style.apply(_hl_mold, axis=1),
        width="stretch",
        hide_index=True,
    )

    fig_mold = px.bar(
        by_mold, x="mold_id", y="摊薄工作日",
        color="兼容机台数",
        text="摊薄工作日",
        color_continuous_scale="Blues_r",
    )
    fig_mold.add_hline(
        y=threshold,
        line_dash="dash", line_color="red",
        annotation_text=f"硬瓶颈红线 {threshold} 天",
        annotation_position="top right",
    )
    fig_mold.update_traces(texttemplate="%{text:.1f}d", textposition="outside")
    fig_mold.update_layout(yaxis_title="每机摊薄工作日", height=380)
    st.plotly_chart(fig_mold, width="stretch")

    # 机台覆盖
    st.markdown("#### 机台兼容覆盖（兼容工作量越大越被压）")
    fig_mach = px.bar(
        by_machine, x="machine_id", y="工作日",
        color="tonnage", text="工作日",
        color_continuous_scale="Reds",
    )
    fig_mach.update_traces(texttemplate="%{text:.1f}d", textposition="outside")
    fig_mach.update_layout(
        yaxis_title="兼容模具总工作量（工作日）",
        coloraxis_colorbar=dict(title="吨位"),
        height=380,
    )
    st.plotly_chart(fig_mach, width="stretch")

    # 文字诊断
    msg, hard_molds = diagnose_text(by_mold, threshold_days=threshold)
    if hard_molds:
        st.error(f"🚨 **{msg}**")

        late_df = ss.schedule[ss.schedule["late_minutes"] > 0]
        if len(late_df):
            in_hard = late_df[late_df["mold_id"].isin(hard_molds)]
            ratio = len(in_hard) / len(late_df) * 100
            st.markdown(
                f"📌 **印证**：当前排产 {len(late_df)} 单延期，其中 "
                f"{len(in_hard)} 单（{ratio:.0f}%）的模具属于硬瓶颈集合 "
                f"{hard_molds}，与诊断一致。"
            )
    else:
        st.success(f"✅ {msg}")

    # ---- 吨位约束说明（为什么不能拆到小机器）----
    st.divider()
    st.markdown("#### 吨位约束：为什么不能把 B/C 单拆到 IMM-01/02/03？")
    st.markdown(
        """
注塑机靠**锁模力**（吨位）在合模瞬间夹住模具，承受熔体注射压力。
所需吨位约等于：

> **锁模力 ≥ 产品投影面积 × 注射压力**

每套模具因此都有"最低吨位红线"——低于这个吨位的机器物理上装不下：

- 强行合模会**飞料、批锋、模具变形**，是 PMC 不能突破的安全红线
- 这是**调度算法和数据层都不能松动**的硬约束
- **"加 5 台 80T 机"对 B/C 系列瓶颈完全无效**，必须扩 200T 以上的同档机
        """
    )

    tier_df = tonnage_tier_summary(ss.orders, ss.machines)

    st.markdown('**按「最低需求吨位」分档的工作量分布**')
    st.caption(
        "每档展示：能跑该档模具的机台总数（含更高吨位机）、模具清单、累计工作量。"
        "档越高的工作量越是被锁死给少数大机。"
    )
    st.dataframe(tier_df, width="stretch", hide_index=True)

    fig_tier = px.bar(
        tier_df,
        x="最低需求吨位",
        y="工作日",
        color="可装该档的机台数",
        text="工作日",
        color_continuous_scale="Reds_r",
        hover_data=["模具清单", "工作量(分钟)"],
    )
    fig_tier.update_traces(texttemplate="%{text:.1f}d", textposition="outside")
    fig_tier.update_layout(
        yaxis_title="该吨位档累计工作量（工作日）",
        coloraxis_colorbar=dict(title="可用机台数"),
        height=380,
    )
    st.plotly_chart(fig_tier, width="stretch")

    # 给一句业务结论
    if len(tier_df):
        max_row = tier_df.loc[tier_df["工作日"].idxmax()]
        st.info(
            f"💡 **业务洞察**：「{max_row['最低需求吨位']}」档累计工作量 "
            f"{max_row['工作日']:.1f} 工作日，但只有 {max_row['可装该档的机台数']} 台机可装"
            f"（模具：{max_row['模具清单']}）。这是真实工厂常见的"
            "「机器不少但吨位结构错配」痛点——扩产时如果只采购便宜的小吨位机，"
            "对瓶颈毫无帮助。"
        )


with tab4:
    st.markdown(
        """
一键跑三种算法，并排对比关键 KPI。

- **朴素启发式**：贪心（不考虑同模具跨机互斥）→ 物理不可行，仅作反面教材
- **严格启发式**：贪心 + 同模具硬约束 → 物理可行的快速近似
- **CP-SAT**：全局最优求解，目标 `minimize(α × 过渡 + β × 延期)`

> CP-SAT 的 α / β / 超时跟随侧边栏当前设置。
"""
    )

    cmp_btn = st.button(
        f"▶ 跑全部 3 种算法（CP-SAT 最长 {int(timeout)}s）",
        key="cmp_run", type="primary",
    )
    if cmp_btn:
        try:
            validate_all(ss.orders, ss.machines, ss.changeover)
        except DataValidationError as e:
            st.error(f"❌ 数据校验失败：{e}")
            st.stop()

        results = {}
        prog = st.progress(0.0, text="准备...")

        prog.progress(0.05, text="1/3 朴素启发式...")
        t0 = time.perf_counter()
        sch = schedule_heuristic(ss.orders, ss.machines, ss.changeover)
        results["朴素启发式"] = {
            "schedule": sch,
            "metrics": summary_metrics(sch, ss.orders, ss.machines),
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
        }

        prog.progress(0.35, text="2/3 严格启发式...")
        t0 = time.perf_counter()
        sch = schedule_heuristic_strict(ss.orders, ss.machines, ss.changeover)
        results["严格启发式"] = {
            "schedule": sch,
            "metrics": summary_metrics(sch, ss.orders, ss.machines),
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
        }

        prog.progress(0.65, text=f"3/3 CP-SAT 求解（最长 {int(timeout)}s）...")
        t0 = time.perf_counter()
        sch = schedule_cpsat(
            ss.orders, ss.machines, ss.changeover,
            alpha=alpha, beta=beta, time_limit_seconds=int(timeout),
        )
        results["CP-SAT"] = {
            "schedule": sch,
            "metrics": summary_metrics(sch, ss.orders, ss.machines),
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
        }
        prog.progress(1.0, text="完成")
        ss.compare_results = results
        st.toast("三算法对比完成", icon="🎉")

    if ss.compare_results is None:
        st.info("👆 点击按钮开始对比")
    else:
        results = ss.compare_results

        # ---- 横向对比表 ----
        rows = []
        for name, r in results.items():
            mm = r["metrics"]
            rows.append({
                "算法": name,
                "同模具违规": mm["mold_parallel_violations"],
                "过渡总分钟": mm["total_transition_minutes"],
                "换模次数": mm["total_changeover_count"],
                "洗料次数": mm["total_purging_count"],
                "准时率(%)": mm["on_time_rate"],
                "延期单数": mm["late_order_count"],
                "平均延期(分钟)": mm["average_lateness_minutes"],
                "平均利用率(%)": mm["avg_machine_utilization"],
                "总跨度(工作日)": round(mm["makespan_minutes"] / (22 * 60), 2),
                "求解耗时(ms)": r["elapsed_ms"],
            })
        cmp_df = pd.DataFrame(rows)

        # 朴素启发式整行标红（违规 → 不可执行）
        def _highlight_violation(row):
            color = "background-color: #FEE; color: #C00"
            return [color if row["同模具违规"] > 0 else "" for _ in row]

        st.markdown("#### 关键指标对比")
        st.dataframe(
            cmp_df.style.apply(_highlight_violation, axis=1),
            hide_index=True, width="stretch",
        )
        st.caption(
            "📌 **怎么读这张表**：违规 > 0 的行整行标红，方案不可执行。"
            "只在违规 = 0 的算法之间比较其它指标才有意义。"
        )

        # ---- 关键 4 指标柱状图 ----
        st.markdown("#### 4 个核心指标柱状图")
        bar_metric_keys = [
            ("过渡总分钟", "total_transition_minutes", "越低越好"),
            ("准时率(%)", "on_time_rate", "越高越好"),
            ("平均延期(分钟)", "average_lateness_minutes", "越低越好"),
            ("总跨度(工作日)", None, "越低越好"),  # 特殊计算
        ]
        bar_cols = st.columns(2)
        for idx, (label, mkey, hint) in enumerate(bar_metric_keys):
            df_data = []
            for name, r in results.items():
                if mkey is None:
                    val = round(r["metrics"]["makespan_minutes"] / (22 * 60), 2)
                else:
                    val = r["metrics"][mkey]
                df_data.append({
                    "算法": name,
                    "数值": val,
                    "可执行": "✓" if r["metrics"]["mold_parallel_violations"] == 0 else "✗",
                })
            sub_df = pd.DataFrame(df_data)
            fig_b = px.bar(
                sub_df, x="算法", y="数值", text="数值",
                color="可执行",
                color_discrete_map={"✓": "#2A9D8F", "✗": "#E63946"},
                title=f"{label}（{hint}）",
            )
            fig_b.update_traces(textposition="outside")
            fig_b.update_layout(height=320, showlegend=False)
            bar_cols[idx % 2].plotly_chart(fig_b, width="stretch")

        # ---- 三个算法甘特图（二级 tab）----
        st.markdown("#### 各算法甘特图")
        gtab1, gtab2, gtab3 = st.tabs(list(results.keys()))
        for gt, name in zip([gtab1, gtab2, gtab3], results.keys()):
            with gt:
                r = results[name]
                v = r["metrics"]["mold_parallel_violations"]
                if v > 0:
                    st.error(f"⚠️ 同模具违规 {v} 对，方案不可执行（仅作对照）")
                fig_g = gantt_chart(
                    r["schedule"],
                    title=f"{name} | 过渡 {r['metrics']['total_transition_minutes']} 分钟 | "
                          f"准时率 {r['metrics']['on_time_rate']}% | "
                          f"耗时 {r['elapsed_ms']} ms",
                )
                st.plotly_chart(fig_g, width="stretch", key=f"cmp_gantt_{name}")

        # ---- 业务结论文字 ----
        m_strict = results["严格启发式"]["metrics"]
        m_cpsat = results["CP-SAT"]["metrics"]
        if m_strict["mold_parallel_violations"] == 0 and m_cpsat["mold_parallel_violations"] == 0:
            on_time_diff = m_cpsat["on_time_rate"] - m_strict["on_time_rate"]
            late_diff_pct = (
                (m_strict["average_lateness_minutes"] - m_cpsat["average_lateness_minutes"])
                / max(m_strict["average_lateness_minutes"], 1) * 100
            )
            makespan_diff_pct = (
                (m_strict["makespan_minutes"] - m_cpsat["makespan_minutes"])
                / max(m_strict["makespan_minutes"], 1) * 100
            )
            st.success(
                f"💡 **业务结论**：严格启发式与 CP-SAT 在「过渡时间」上接近，"
                f"但 CP-SAT 在准时率上 **{on_time_diff:+.1f} 个百分点**、"
                f"平均延期 **{late_diff_pct:+.1f}%**、"
                f"makespan **{makespan_diff_pct:+.1f}%**——"
                "这是全局优化（一次性看全部订单）vs 局部贪心（一单接一单）的标准差距。"
            )
