# 项目进度（明天接着干用）

> 这是给 Claude 用的状态档。打开新会话时，让它先读 `需求文档.md`（在 `E:/Users/Piano/Desktop/test/`），再读这个文件，就能无缝续上。

## 项目位置
- 工作目录：`E:/Users/Piano/Desktop/test/injection-molding-scheduler/`
- 需求文档：`E:/Users/Piano/Desktop/test/需求文档.md`（权威，按里面 8 步走，每步停下等用户确认）
- Python venv：`E:/Users/Piano/Desktop/test/.venv/Scripts/python.exe`（Python 3.14.4）

## 运行命令（Windows 终端必须 UTF-8 否则中文乱码）
```bash
# 命令行测试（重新生成数据 / 跑算法 / 跑可视化 / 跑瓶颈分析）
PYTHONIOENCODING=utf-8 PYTHONUTF8=1 \
  "E:/Users/Piano/Desktop/test/.venv/Scripts/python.exe" <脚本路径>

# Streamlit 启动
cd "E:/Users/Piano/Desktop/test/injection-molding-scheduler"
PYTHONIOENCODING=utf-8 PYTHONUTF8=1 \
  "E:/Users/Piano/Desktop/test/.venv/Scripts/streamlit.exe" run app.py \
  --server.headless true --server.port 8501 \
  --browser.gatherUsageStats false --server.runOnSave true
# 浏览器访问 http://localhost:8501
```

## 步骤进度

| # | 内容 | 状态 |
|---|------|------|
| 1 | 生成模拟数据（3 份 Excel）| ✅ 完成（用户已确认） |
| 2 | data_loader + data_validator + 加载校验脚本 | ✅ 完成（用户已确认） |
| 3 | 启发式调度算法 `scheduler_heuristic.py` | ✅ 完成（用户已确认） |
| 4 | 可视化 + 指标（甘特图、KPI、延期红边、瓶颈脚本） | ✅ 完成（用户已确认） |
| 5 | Streamlit 界面（启发式 + 瓶颈分析 + 兼容机台 + 吨位档） | ✅ 完成（用户已确认） |
| 6 | OR-Tools CP-SAT 算法 + 严格启发式 + app 接入 | ✅ 完成（用户已确认） |
| 7 | 算法对比 tab4（同时跑三种、并排展示 KPI） | ✅ 完成（用户已确认） |
| 8 | README + docs（业务背景 + 算法设计 + requirements） | ⏳ 待用户验收（项目最后一步） |

## 第 6 步关键发现（用户确认前先记着）

**朴素启发式有隐藏 bug**：贪心选机时没考虑「同模具同时只能挂一台机器」的物理硬约束。
检测后示例数据出现 **12 对**违规（M-A02/A04/B02/B03/C01 跨机时间重叠）。

**用户决策**：保留朴素启发式（反面教材），新增严格启发式 `schedule_heuristic_strict`，
三算法在 app.py 都可选，KPI 区会自动检测并提示违规。

**三算法对比（示例数据）**：

| 指标 | 朴素启发式 | 严格启发式 | CP-SAT |
|---|---|---|---|
| 同模具违规 | **12 (不可行)** | 0 | 0 |
| 过渡总分钟 | 1963 | 1082 | 1084 |
| 准时率 | 86.7% (虚假) | 80.0% | **86.7%** |
| 平均延期分钟 | 688 | 1463 | **991** |
| makespan | 16d (不可行) | 25d | **22d** |
| 求解耗时 | 9ms | 9ms | 3.3s |

**业务卖点（写 README 用）**：
- 启发式只能压过渡时间，对全局延期/利用率乏力
- CP-SAT 同样过渡水平下显著降低延期（-32%）和 makespan（-11%）
- 这是全局优化 vs 局部贪心的典型差距，可作作品集亮点

## 已建文件树
```
injection-molding-scheduler/
├── app.py                          # Streamlit 主入口
├── data/
│   ├── sample_orders.xlsx          # 30 单
│   ├── sample_machines.xlsx        # 6 台
│   └── sample_changeover.xlsx      # 10×10 矩阵
├── output/
│   └── gantt_heuristic.html        # 命令行生成的甘特图
├── src/
│   ├── __init__.py
│   ├── data_loader.py              # MOLD_MASTER / MACHINE_MASTER / generate_sample_data
│   ├── data_validator.py           # validate_all + DataValidationError
│   ├── time_utils.py               # 22h/天 工作分钟换算
│   ├── scheduler_heuristic.py      # 启发式调度 + basic_metrics
│   ├── metrics.py                  # 8 个 KPI 函数 + summary_metrics
│   ├── visualizer.py               # gantt_chart + save_html (Plotly)
│   └── bottleneck.py               # analyze_bottleneck + tonnage_tier_summary + diagnose_text + compatible_machines_map
└── tests/
    ├── check_load.py               # 第 2 步冒烟
    ├── check_heuristic.py          # 第 3 步冒烟
    ├── check_visualization.py      # 第 4 步冒烟
    └── analyze_bottleneck.py       # 第 4 步分析（命令行）
```

## 已装依赖（venv 状态）
- pandas 3.0.2, numpy 2.4.4, openpyxl 3.1.5
- plotly 6.7.0
- streamlit 1.56.0
- **ortools** 已装通，`from ortools.sat.python import cp_model` import OK（Python 3.14 上确认有 wheel）
- 包源：清华源 403，全部用阿里源装的 `--index-url https://mirrors.aliyun.com/pypi/simple/`

## 关键决策记录（避免明天重复讨论）

1. **大批量不分配到 C 系列模具**（已实现于 `_generate_orders`）
   - 原因：C 系列 1 腔 + 38-45 秒/件，76000 件大批量会占机 43 天

2. **时间单位**：算法内部统一"工作分钟"（每天 22 小时 = 1320 分钟），日历换算放 `src/time_utils.py`
   - `due_date_to_work_min`：交期当天 22:00 截止 → `(days+1) × 22 × 60`
   - `work_min_to_calendar`：跳过每天 22:00~24:00 还原日历时间（甘特图用）

3. **过渡时间公式**（已确认）：
   - 同模同色 = 0
   - 同模异色 = 20 分钟（洗料）
   - 异模 = 矩阵基础值（**跨材料 +30 已在矩阵生成时合并，算法里不重复加**）

4. **启发式评分权重**：`score = 0.5 × transition + 1.0 × completion`（完工时间为主、换模为辅）

5. **订单综合分**：`优先级×0.4 + 紧急度×0.6`（高=3/中=2/低=1，紧急度=1/max(剩余天数,1)）

6. **延期硬瓶颈红线**：摊薄工作日 > 5 天 = 硬瓶颈（`bottleneck.diagnose_text` 用此阈值）

7. **吨位约束是物理硬约束**（用户 2026-04-28 重要洞察）
   - M-B03 不能上 IMM-01/02/03 是因为锁模力不够，不是数据问题
   - 已在 app.py tab1 加「兼容机台」列，tab3 加吨位档分析
   - 业务结论：扩产应该加大吨位机器，不能加小吨位机

## 当前 KPI 基线（启发式跑示例数据）
- 总过渡分钟 1963（21 次换模 + 6 次洗料）
- 准时率 80%（6 单延期，全部落在 M-B03 + M-C01 硬瓶颈）
- 平均机台利用率 59%，但极不均（IMM-05/06 ≈100%，IMM-01/02/03 ≈ 21~25%）
- 总跨度 21088 分钟 ≈ 16 工作日
- 硬瓶颈：M-C01（11.11 摊薄日）、M-B03（6.06 摊薄日）

## 下次（第 7 步）具体动作

1. **完善 app.py 的算法对比 tab4**：
   - 一键跑严格启发式 + CP-SAT，并排两列展示 KPI
   - 加上「过渡总分钟」「准时率」「平均延期」「makespan」对比柱状图
   - 突出 CP-SAT 在准时率/延期上的优势
   - 朴素启发式仅在主区下拉里保留，不进对比 tab（已知不可行）

2. **可视化层补强**（可选）：
   - 甘特图增加按算法切换或并排（plotly subplots）
   - 算法切换不丢失之前结果（用 ss.schedule_by_algo 字典存）

3. **第 6 步遗留代码注解**（已都加好，留意）：
   - app.py 已有 `_count_mold_parallel_violations` 检测函数
   - tests/check_ortools.py 已是三算法对比脚本
   - src/scheduler_heuristic.py 有 `schedule_heuristic_strict` 新函数
   - src/scheduler_ortools.py 是新文件，使用 AddCircuit 路径建模

## 第 6 步实现的旧规划（已完成，留作参考）

1. ~~**写 `src/scheduler_ortools.py`**~~ ✅ 已实现，签名：
   ```python
   def schedule_cpsat(orders, machines, changeover, today=None,
                     alpha=1, beta=10, time_limit_seconds=30) -> pd.DataFrame
   ```
   - 输出格式与 `schedule_heuristic` 完全一致（machine_id、start_min、end_min、transition_minutes、transition_type、late_minutes 等），方便共用 metrics 和 visualizer
   - **目标函数**：`minimize(alpha × 总过渡分钟 + beta × 总延期分钟)`
   - **关键约束**：
     - 每订单恰好一台兼容机（`AddExactlyOne`）
     - 每机 NoOverlap（`OptionalIntervalVar` + `AddNoOverlap`）
     - **同模具跨机不并行**（每模具一组 `IntervalVar`，`AddNoOverlap`）
     - 加工时长 = `ceil(数量/腔数) × 单件工时秒 / 60`
   - **过渡时间建模**（最难一块，挑一种实现）：
     - 方案 A：每对 (i, j on machine m) 引入 `successor_var`，约束 `start[j] ≥ end[i] + setup(i,j) - M·(1-succ)`，外加路径约束（每订单恰一前一后）
     - 方案 B：`AddCircuit` 路径建模（每机一个 circuit），更优雅但学习成本高
     - **建议先做方案 A 简化版**：只对同机内的相邻对加 setup，不强求最优，30 秒求解能拿到合理解
   - **机器初始状态**：每台机器加一个虚拟"起始订单"（duration=0，固定 start=0），其 mold/color 取 `current_mold`/`current_color`，参与同机紧邻关系，让算法考虑首单换模
   - **求解参数**：`solver.parameters.max_time_in_seconds = time_limit_seconds`、`log_search_progress = False`、不收敛取当前 best

2. **写 `tests/check_ortools.py`** 冒烟脚本：跑示例数据 → 打印 KPI → 与启发式对比

3. **接入 `app.py`**：
   - 算法选择改成可用：`["启发式", "OR-Tools (CP-SAT)"]`
   - α、β、超时滑块解禁
   - 结果展示同启发式（KPI + 甘特图 + 明细）

4. **完成第 6 步后停下汇报**，等用户确认再进第 7 步算法对比

## 用户工作偏好
- **每完成一步必须暂停等用户确认**，不要连跑多步
- MVP 优先能跑、不要过度工程化
- 业务函数加中文注释，关键函数加 docstring
- 异常给中文友好提示

## 已知坑 / 经验

1. **改 src/*.py 后 streamlit 必须重启进程**：streamlit 默认 watcher 只 rerun app.py，不会重新 import 子模块（已加缓存，新增函数会报 `ImportError`）。改 src 文件后用 TaskStop 杀进程再起。

2. **Python 字符串嵌套双引号易踩坑**：app.py 写 `st.markdown("**按"最低需求吨位"分档**")` 会语法错。用单引号外层 `'**按"X"分档**'` 或中文「」括号。

3. **streamlit 1.56 弃用 `use_container_width`**：全部改成 `width="stretch"`（已在 app.py 全替换）。

4. **清华源 PyPI 403**：装包统一用 `--index-url https://mirrors.aliyun.com/pypi/simple/`。
