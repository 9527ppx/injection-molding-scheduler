# 算法设计

> 这份文档面向想了解"算法到底怎么算的"的读者：变量、约束、目标、为什么这么选、踩过哪些坑。

---

## 0. 总览

| 算法 | 文件 | 用途 |
|---|---|---|
| 朴素启发式 | `src/scheduler_heuristic.py::schedule_heuristic` | 反面教材：贪心忽略同模具互斥，作为"看似最优实则不可行"的对照 |
| 严格启发式 | `src/scheduler_heuristic.py::schedule_heuristic_strict` | 生产可用：贪心 + 同模具硬约束 |
| CP-SAT | `src/scheduler_ortools.py::schedule_cpsat` | 全局最优：OR-Tools 约束规划求解器 |

三个算法**共享同一份输出 schema**（`order_id, machine_id, mold_id, color, start_min, end_min, transition_minutes, transition_type, late_minutes` 等），所以 `metrics.py` 和 `visualizer.py` 不需要分支。

---

## 1. 公共定义

### 1.1 时间单位

所有时间内部用"工作分钟"（每天 22 小时 = 1320 分钟），从规划起点 0 开始累加。

```python
WORK_MINUTES_PER_DAY = 22 * 60
```

日历时间换算集中在 `src/time_utils.py`：

- `due_date_to_work_min(due_date, today)`：交期当天 22:00 截止 → `(days_diff + 1) × 1320`
- `work_min_to_calendar(work_min, start)`：跳过每天 22:00–24:00 还原日历时间

### 1.2 加工时长

```
processing_minutes(i) = ceil(quantity[i] / cavities[i]) × cycle_seconds[i] / 60
```

向上取整两次：第一次保证生产够数量，第二次保证整分钟。

### 1.3 过渡时间（换模 / 洗料）

```python
def _transition_minutes(prev_mold, prev_color, next_mold, next_color, changeover):
    if prev_mold == next_mold:
        if prev_color == next_color:
            return 0,  'none'      # 同模同色
        return 20,     'purge'     # 同模换色：洗料 20 分钟
    return changeover[prev, next], 'mold'   # 异模：查矩阵
```

矩阵生成时已经把"跨材料 +30"合并进去（`src/data_loader.py::_generate_changeover_matrix`），算法层不重复加。

### 1.4 订单优先级综合分

```
score(o) = priority_weight × 0.4 + urgency × 0.6
        priority_weight: 高=3, 中=2, 低=1
        urgency = 1 / max(剩余天数, 1)
```

启发式按 score 降序处理；CP-SAT 不用这个分（全局优化自带）。

---

## 2. 朴素启发式

### 2.1 算法步骤

```
1. 订单按综合分降序排
2. 对每个订单 o：
   a. 找兼容机台集合 candidates
   b. 对每台候选机 m：
      transition = 过渡时间(m.current_mold/color, o.mold/color)
      completion = m.free_at + transition + processing(o)
      score = 0.5 × transition + 1.0 × completion
   c. 选 score 最小的机 m*：
      安排 o 在 m* 上从 m*.free_at + transition 开始
      更新 m*.free_at = end, m*.current_mold = o.mold
```

### 2.2 评分权重 0.5 / 1.0 的来源

- 过渡时间最大 ~180 分钟，完工时间是累计值（数千~万分钟级别），数量级差太多
- 直接相加完工占绝对主导 → 选机会优先选"最早能空"的，无视换模代价
- 但完全只看过渡又会忽视交期 → 完工时间得保留主导地位
- 0.5 倍过渡只是把"过渡变高 100 分钟"等价于"完工延后 50 分钟"的小信号，不让机不动也不让乱跳

### 2.3 已知缺陷：未约束同模具互斥

朴素启发式只跟踪"机台何时空"，没跟踪"模具何时空"。
当多个订单复用同一套模具但分到不同机时，会在时间上重叠 → 物理不可行。

示例数据 30 单跑出来违规 12 对（M-A02、M-A04、M-B02、M-B03、M-C01 多模具均有跨机重叠）。

**保留它的原因**：作为对照，让用户直观看到"贪心忽略隐性约束 → KPI 看似很好但方案废"，这是工具的教学价值之一。

---

## 3. 严格启发式

只在朴素启发式基础上加了**一行关键修改**：

```python
# 朴素：
actual_start = m.free_at + transition

# 严格：
mold_busy_until = max{end_min(o') : o' 已排, o'.mold == o.mold}
actual_start = max(m.free_at + transition, mold_busy_until)
```

每排完一单，更新该模具的 `mold_busy_until`。这样下一单要用同模具时，
即使想要的机台是空的，也得等模具从其它机上"卸下来"。

**代价**：
- makespan 比朴素长（合理，因为去掉了不可行的并行）
- 准时率可能降低（贪心顺序下，硬约束让某些急单只能"靠后排队"）

**和 CP-SAT 对比**（30 单示例）：过渡分钟几乎相同（1082 vs 1084），但严格启发式准时率 80% < CP-SAT 86.7%、平均延期 1463 > 991 分钟。说明对延期/全局指标，贪心很难追上全局优化。

---

## 4. CP-SAT 模型

文件：`src/scheduler_ortools.py`

### 4.1 决策变量

| 变量 | 类型 | 含义 |
|---|---|---|
| `assign[i][m]` | BoolVar | 订单 i 是否分配到机 m（仅在 m 兼容时建） |
| `start[i]`, `end[i]` | IntVar (0 ~ horizon) | 订单 i 的工作分钟开始/结束 |
| `arc[(u, v)]` per machine | BoolVar | 每机一张图，u→v 弧是否选中（路径建模） |
| `late[i]` | IntVar (0 ~ horizon) | 订单 i 的延期分钟数 |

`end[i] = start[i] + processing[i]`（确定性约束，processing 提前算好）。

`horizon = sum(processing) + (n + M) × 300 + 1000`，给充足上界以防求解器误剪枝。

### 4.2 约束

#### a) 唯一分配
```python
for i in orders:
    AddExactlyOne([assign[i][m] for m in compatible_machines(i)])
```

#### b) 机台不重叠（OptionalIntervalVar）
```python
for m in machines:
    intervals = [
        NewOptionalIntervalVar(start[i], proc[i], end[i],
                               assign[i][m])  # 可选：仅当 i 分到 m 时存在
        for i in orders if m compatible with i
    ]
    AddNoOverlap(intervals)
```

#### c) 同模具跨机不并行（关键硬约束）
```python
for mold_id in molds:
    intervals = [
        NewIntervalVar(start[i], proc[i], end[i])  # 无条件：订单永远占用其模具
        for i in orders if i.mold == mold_id
    ]
    AddNoOverlap(intervals)
```

注意这里不是 OptionalInterval —— 订单只要存在就占用模具，跟它分到哪台机无关。

#### d) 过渡时间（路径建模 / AddCircuit）

这是 CP-SAT 模型最难的一块。我用了 OR-Tools 的 `AddCircuit`：每台机一张图，
节点 = head（虚拟初始状态） + 该机所有候选订单。弧的字面量决定相邻关系：

```python
for machine m:
    # 自环：i→i 的字面量 = NOT assign[i, m]
    #   未分配到 m 的订单，自环为 True，从 circuit 中"脱出"
    arc[(i, i, m)] = assign[i][m].Not()

    # head→i：i 是 m 的首单
    arc[(head, i, m)] = NewBoolVar()
    AddImplication(arc[head, i], assign[i][m])
    # 时序：start[i] >= setup_head(m, i) when head→i selected
    Add(start[i] >= setup_head[m][i]).OnlyEnforceIf(arc[head, i])

    # i→j：j 紧接 i 在 m
    arc[(i, j, m)] = NewBoolVar()
    AddImplication(arc[i, j], assign[i][m])
    AddImplication(arc[i, j], assign[j][m])
    Add(start[j] >= end[i] + setup(i, j)).OnlyEnforceIf(arc[i, j])

    # i→head：i 是 m 的末单
    arc[(i, head, m)] = NewBoolVar()
    AddImplication(arc[i, head], assign[i][m])

    # head 自环（机台空跑）：iff 该机无任何分配订单
    idle_m = NewBoolVar()
    Add(sum(assign[i][m]) == 0).OnlyEnforceIf(idle_m)
    Add(sum(assign[i][m]) >= 1).OnlyEnforceIf(idle_m.Not())
    arc[(head, head, m)] = idle_m

    AddCircuit(arcs)
```

**为什么用 AddCircuit 而不是 N×N 后继布尔变量 + 独立约束**：
- AddCircuit 内部用专门的电路约束传播，比手写"每节点一前一后"的等价约束剪枝快
- 对自环字面量 = True 的节点自动从环里剔除，天然支持"未分配到此机的订单不参与此机循环"

#### e) 延期下界
```python
late[i] >= end[i] - due_min[i]   # 域 [0, horizon] 自带 late >= 0
```

### 4.3 目标函数

```python
total_setup = sum(arc[(u, v, m)] × setup_minutes(u → v) for all u, v, m)
total_late  = sum(late[i])

minimize(A × total_setup + B × total_late)
```

α / β 来自 UI 滑块（默认 α=1, β=10），各 ×10 转成整数（CP-SAT 系数必须 int）：
```python
A = round(alpha × 10)
B = round(beta × 10)
```

β 默认 10 倍权重的业务理由：宁可多换一次模（150 分钟），也比让一张订单延期 1 天（22 小时 = 1320 分钟）划算。

### 4.4 求解参数

```python
solver.parameters.max_time_in_seconds = 30      # 默认 30s 超时
solver.parameters.log_search_progress = False
solver.parameters.num_search_workers = 8        # 多线程加速
```

返回 OPTIMAL 或 FEASIBLE 都接受当前解；只有 INFEASIBLE / UNKNOWN 才报错。

### 4.5 结果回填

CP-SAT 解完后：
1. 每个订单 i 找到 `solver.Value(assign[i][m]) == 1` 的 m
2. 在 m 的 arcs 里找 `solver.Value(arc[(u, i, m)]) == 1` 的前驱 u
3. 由前驱（head 或某订单）和 i 计算 transition_minutes 和 transition_type
4. 组装成与启发式同 schema 的 DataFrame

---

## 5. 三算法选型建议

| 场景 | 推荐 | 理由 |
|---|---|---|
| **课堂/教学**：理解贪心的盲点 | 朴素 + 严格 | 直观看到"加一条硬约束代价是什么" |
| **每日重排（< 1 分钟内出结果）** | 严格启发式 | 9ms 出方案，KPI 80% 接近 CP-SAT |
| **周排程 / 紧急拍板** | CP-SAT | 30 秒拿全局最优，准时率/延期/makespan 全面更好 |
| **POC / 面试演示** | 三个一起 | 在算法对比 tab 里展示完整价值链 |

---

## 6. 实测数据（30 单 / 6 机 / 10 模具）

| 指标 | 朴素 | 严格 | CP-SAT | CP-SAT vs 严格 |
|---|---|---|---|---|
| 同模具违规 | 12 对 | 0 | 0 | — |
| 过渡总分钟 | 1963 | 1082 | 1084 | 持平 |
| 准时率 | 86.7% \* | 80.0% | 86.7% | **+6.7 pp** |
| 平均延期 | 688 \* | 1463 min | 991 min | **-32%** |
| Makespan | 16.0d \* | 25.0d | 22.3d | **-11%** |
| 求解耗时 | 9 ms | 9 ms | 3.3 s | 慢 370× |

\* 朴素启发式 KPI 基于物理不可行解

**结论**：CP-SAT 在过渡时间持平的前提下，把准时率/延期/makespan 三项全部拉了一个台阶 —— 这个差距正是"全局最优"对"贪心"的标准价值。

---

## 7. 进一步可探索方向

### 7.1 启发式增强
- 改"贪心放置"为"贪心 + 局部搜索"（2-opt 交换相邻订单）
- 加 "洗料合并"启发式：把同模异色单 cluster 后再批量塞

### 7.2 CP-SAT 模型增强
- 加机台技能/认证差异（不是所有机都能跑高精度模具）
- 多目标 Pareto：分别看 makespan / 总过渡 / 准时率
- 滚动规划：每天重排时考虑"已开工不能停"
- 加 setup 时间随机性（蒙特卡洛 → 鲁棒解）

### 7.3 工程化
- 数据库替代 Excel I/O
- WebSocket 实时推送车间状态变更，触发重排
- 与 MES 系统集成（订单/工序/设备状态）

这些都不是 MVP 范围 —— 列出来是为了说明"边界在哪、下一步可以去哪"。
