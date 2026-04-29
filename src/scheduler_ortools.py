"""
OR-Tools CP-SAT 排产求解器

输出列与 scheduler_heuristic.schedule_heuristic 完全一致，方便共用 metrics 和 visualizer。

模型核心：
1. 决策变量
   - assign[i][m]：订单 i 是否分配到机 m（BoolVar，仅在 m 兼容 i 的模具时建）
   - start[i] / end[i]：订单 i 的工作分钟开始/结束（IntVar），end = start + processing
2. 约束
   - 每订单恰好一台兼容机 AddExactlyOne(assign[i].values())
   - 同机不重叠：每机一组 OptionalIntervalVar + AddNoOverlap
   - 同模具跨机不并行（重要！同一套模具不能拆给两台机）：
     每模具一组 IntervalVar（无条件）+ AddNoOverlap
   - 过渡时间用 AddCircuit 路径建模：
       每机一张图：head 节点 + 该机所有候选订单
       arc 字面量 head->i / i->j / i->head / 自环
       自环 i->i 的字面量 = NOT assign[i,m]，让未分配订单脱离 circuit
       head 自环 = 该机无任何订单
       OnlyEnforceIf：若 i->j 选中，则 start[j] >= end[i] + setup(i,j)
3. 目标
   minimize(alpha × Σ总过渡分钟 + beta × Σ总延期分钟)
   alpha/beta 用整数权重（× 10），CP-SAT 必须用整数系数。
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

import pandas as pd
from ortools.sat.python import cp_model

from .scheduler_heuristic import _processing_minutes, _transition_minutes
from .time_utils import due_date_to_work_min


def schedule_cpsat(
    orders: pd.DataFrame,
    machines: pd.DataFrame,
    changeover: pd.DataFrame,
    today: datetime | None = None,
    alpha: float = 1.0,
    beta: float = 10.0,
    time_limit_seconds: int = 30,
) -> pd.DataFrame:
    """对订单做 CP-SAT 排产，返回与启发式同结构的 DataFrame

    参数
    -----
    alpha : 过渡时间权重（建议 1）
    beta  : 延期时间权重（建议 10，惩罚延期更狠）
    time_limit_seconds : 求解超时（秒），超时取当前最优可行解

    抛错条件
    ---------
    - 订单数为 0
    - 某订单无兼容机台（应在 data_validator 阶段拦截）
    - 求解器返回 INFEASIBLE/UNKNOWN（在合理超时内一般不会，给出日志）
    """
    today = today or datetime.now()

    if len(orders) == 0:
        raise RuntimeError("订单为空，无法排产")

    # 整数化目标权重（CP-SAT 系数必须是整数；× 10 保留一位小数精度）
    A = max(int(round(alpha * 10)), 0)
    B = max(int(round(beta * 10)), 0)

    # ----- 解析订单 -----
    o = orders.reset_index(drop=True).copy()
    n = len(o)
    proc = [
        _processing_minutes(o.at[i, "quantity"], o.at[i, "cavities"], o.at[i, "cycle_time_seconds"])
        for i in range(n)
    ]
    due_min = [int(due_date_to_work_min(o.at[i, "due_date"], today)) for i in range(n)]
    mold = [str(o.at[i, "mold_id"]) for i in range(n)]
    color = [str(o.at[i, "color"]) for i in range(n)]

    # ----- 解析机台 -----
    md = machines.reset_index(drop=True).copy()
    M = len(md)
    machine_ids = [str(md.at[m, "machine_id"]) for m in range(M)]
    machine_compat: list[set[str]] = []
    for m in range(M):
        comp = {s.strip() for s in str(md.at[m, "compatible_molds"]).split(",") if s.strip()}
        machine_compat.append(comp)
    init_mold = [
        md.at[m, "current_mold"] if pd.notna(md.at[m, "current_mold"]) else None
        for m in range(M)
    ]
    init_color = [
        md.at[m, "current_color"] if pd.notna(md.at[m, "current_color"]) else None
        for m in range(M)
    ]

    # ----- 兼容映射 -----
    compat_for_order = [
        [m for m in range(M) if mold[i] in machine_compat[m]] for i in range(n)
    ]
    for i in range(n):
        if not compat_for_order[i]:
            raise RuntimeError(
                f"订单 {o.at[i, 'order_id']} 模具 {mold[i]} 无兼容机台（应在校验阶段拦截）"
            )
    orders_for_machine = [
        [i for i in range(n) if m in compat_for_order[i]] for m in range(M)
    ]

    # ----- 过渡时间预计算 -----
    # setup_oo[i][j]：订单 i -> 订单 j 的过渡分钟（颜色/材料逻辑同启发式）
    setup_oo = [[0] * n for _ in range(n)]
    setup_oo_type = [["none"] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            t, ttype = _transition_minutes(mold[i], color[i], mold[j], color[j], changeover)
            setup_oo[i][j] = int(t)
            setup_oo_type[i][j] = ttype

    # setup_head[m][i]：机台 m 初始状态 -> 订单 i 的过渡分钟（首单换模）
    setup_head = [[0] * n for _ in range(M)]
    setup_head_type = [["none"] * n for _ in range(M)]
    for m in range(M):
        for j in range(n):
            t, ttype = _transition_minutes(init_mold[m], init_color[m], mold[j], color[j], changeover)
            setup_head[m][j] = int(t)
            setup_head_type[m][j] = ttype

    # 总加工 + 充裕过渡余量，作为时间变量上界
    horizon = sum(proc) + (n + M) * 300 + 1000

    # ----- 建模 -----
    model = cp_model.CpModel()

    start = [model.NewIntVar(0, horizon, f"start_{i}") for i in range(n)]
    end = [model.NewIntVar(0, horizon, f"end_{i}") for i in range(n)]
    for i in range(n):
        model.Add(end[i] == start[i] + proc[i])

    # 分配
    assign: list[dict[int, cp_model.IntVar]] = [{} for _ in range(n)]
    for i in range(n):
        for m in compat_for_order[i]:
            assign[i][m] = model.NewBoolVar(f"a_{i}_{m}")
        model.AddExactlyOne(list(assign[i].values()))

    # 机台 NoOverlap（OptionalInterval）
    for m in range(M):
        ivs = []
        for i in orders_for_machine[m]:
            iv = model.NewOptionalIntervalVar(
                start[i], proc[i], end[i], assign[i][m], f"miv_{i}_{m}"
            )
            ivs.append(iv)
        if ivs:
            model.AddNoOverlap(ivs)

    # 模具 NoOverlap（同模具跨机不并行；订单永远占用其模具，无可选性）
    mold_to_orders: dict[str, list[int]] = {}
    for i in range(n):
        mold_to_orders.setdefault(mold[i], []).append(i)
    for mid, idxs in mold_to_orders.items():
        if len(idxs) <= 1:
            continue
        ivs = []
        for i in idxs:
            iv = model.NewIntervalVar(start[i], proc[i], end[i], f"mold_iv_{mid}_{i}")
            ivs.append(iv)
        model.AddNoOverlap(ivs)

    # ----- 每机一个 Circuit（建过渡路径）-----
    machine_arcs: list[dict] = []
    for m in range(M):
        idxs = orders_for_machine[m]
        if not idxs:
            machine_arcs.append({})
            continue

        local = {i: pos + 1 for pos, i in enumerate(idxs)}  # head=0
        arc_specs = []  # list of (u_local, v_local, lit)
        arcs: dict = {}

        # 自环 i->i：lit = NOT assign[i,m]，未分配则脱离 circuit
        for i in idxs:
            self_lit = assign[i][m].Not()
            arc_specs.append((local[i], local[i], self_lit))
            arcs[(i, i)] = self_lit

        # head -> i：i 是该机首单（蕴含 i 在此机）
        for i in idxs:
            lit = model.NewBoolVar(f"h_{m}_{i}")
            arc_specs.append((0, local[i], lit))
            arcs[("head", i)] = lit
            model.AddImplication(lit, assign[i][m])
            # 首单时序：start[i] >= setup_head(m, i)
            model.Add(start[i] >= setup_head[m][i]).OnlyEnforceIf(lit)

        # i -> head：i 是该机末单
        for i in idxs:
            lit = model.NewBoolVar(f"t_{m}_{i}")
            arc_specs.append((local[i], 0, lit))
            arcs[(i, "head")] = lit
            model.AddImplication(lit, assign[i][m])

        # i -> j：j 紧接 i 在此机
        for i in idxs:
            for j in idxs:
                if i == j:
                    continue
                lit = model.NewBoolVar(f"e_{m}_{i}_{j}")
                arc_specs.append((local[i], local[j], lit))
                arcs[(i, j)] = lit
                model.AddImplication(lit, assign[i][m])
                model.AddImplication(lit, assign[j][m])
                model.Add(start[j] >= end[i] + setup_oo[i][j]).OnlyEnforceIf(lit)

        # head 自环（机台空跑）：iff 没有任何订单在此机
        idle_m = model.NewBoolVar(f"idle_{m}")
        s_assigned = sum(assign[i][m] for i in idxs)
        model.Add(s_assigned == 0).OnlyEnforceIf(idle_m)
        model.Add(s_assigned >= 1).OnlyEnforceIf(idle_m.Not())
        arc_specs.append((0, 0, idle_m))
        arcs[("head", "head")] = idle_m

        model.AddCircuit(arc_specs)
        machine_arcs.append(arcs)

    # ----- 延期 -----
    late = [model.NewIntVar(0, horizon, f"late_{i}") for i in range(n)]
    for i in range(n):
        # late[i] >= end[i] - due_min[i]，下界 0 由域保证 → late = max(0, end - due)
        model.Add(late[i] >= end[i] - due_min[i])

    # ----- 目标：alpha × Σsetup + beta × Σlate -----
    setup_terms = []
    for m in range(M):
        idxs = orders_for_machine[m]
        if not idxs:
            continue
        for i in idxs:
            setup_terms.append(setup_head[m][i] * machine_arcs[m][("head", i)])
            for j in idxs:
                if i == j:
                    continue
                setup_terms.append(setup_oo[i][j] * machine_arcs[m][(i, j)])

    total_setup = sum(setup_terms) if setup_terms else 0
    total_late = sum(late)
    model.Minimize(A * total_setup + B * total_late)

    # ----- 求解 -----
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = float(time_limit_seconds)
    solver.parameters.log_search_progress = False
    solver.parameters.num_search_workers = 8

    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise RuntimeError(
            f"OR-Tools 未在 {time_limit_seconds}s 内找到可行解"
            f"（status={solver.StatusName(status)}）。"
            "可尝试加大超时或检查数据校验。"
        )

    # ----- 回填结果 -----
    results = []
    for i in range(n):
        chosen_m: Optional[int] = None
        for m, av in assign[i].items():
            if solver.Value(av) == 1:
                chosen_m = m
                break
        assert chosen_m is not None, f"订单 {i} 未分配机台"

        # 找前驱：在 chosen_m 的 arcs 中，谁的 ?->i 字面量为 1
        prev = None  # 'head' or order index
        for u, v in machine_arcs[chosen_m]:
            if v == i and u != i:
                if solver.Value(machine_arcs[chosen_m][(u, v)]) == 1:
                    prev = u
                    break

        if prev == "head":
            t = setup_head[chosen_m][i]
            ttype = setup_head_type[chosen_m][i]
        else:
            assert isinstance(prev, int), f"订单 {i} 在机 {chosen_m} 找不到前驱"
            t = setup_oo[prev][i]
            ttype = setup_oo_type[prev][i]

        results.append({
            "order_id": o.at[i, "order_id"],
            "product_name": o.at[i, "product_name"],
            "machine_id": machine_ids[chosen_m],
            "mold_id": mold[i],
            "color": color[i],
            "quantity": int(o.at[i, "quantity"]),
            "priority": o.at[i, "priority"],
            "due_date": pd.Timestamp(o.at[i, "due_date"]),
            "transition_minutes": int(t),
            "transition_type": ttype,
            "processing_minutes": int(proc[i]),
            "start_min": int(solver.Value(start[i])),
            "end_min": int(solver.Value(end[i])),
            "due_min": int(due_min[i]),
            "late_minutes": int(solver.Value(late[i])),
        })

    schedule_df = (
        pd.DataFrame(results)
        .sort_values(["machine_id", "start_min"])
        .reset_index(drop=True)
    )
    return schedule_df
