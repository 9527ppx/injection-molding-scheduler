# 注塑排产助手

> **日用品注塑厂 PMC 排产工具 MVP** —— 启发式 + 运筹优化双算法，对抗换模、吨位、模具争抢三大隐性成本。

![演示动图占位](docs/demo.gif)

> *演示 GIF 待录制，路径 `docs/demo.gif`*

---

## 这是什么

我是一名 PMC（生产计划员），主战场是日用品注塑厂（牙刷柄、瓶盖、收纳盒、餐具）。
每天面对的现实是：**6 台机、10 套模具、30 张订单**，每次换模 45–150 分钟、洗料 20–50 分钟，
排产排得好不好，直接决定订单是按时交付还是被客户骂。

这个工具是我把日常痛点用 Python + Streamlit 实现一遍，作为**作品集** —— 既展示我的排产业务理解，也展示我把业务变成代码的能力。

---

## 痛点

排产远不只是"分配订单到机器"。日用品注塑厂常见的 4 个隐性成本：

| 痛点 | 业务现象 | 工具如何应对 |
|---|---|---|
| **换模成本** | 异模换模 45–150 分钟，跨材料还要 +30 分钟洗料 | 算法目标函数把"过渡总分钟"作为一等公民优化 |
| **洗料成本（同模换色）** | 即使不换模，换色也要 20 分钟洗料；常被忽略 | KPI 卡片单独列出洗料次数与分钟 |
| **吨位错配** | 老板看「机器够多」，但中件模具上不了 80T 小机；扩产采购小机白花钱 | 「吨位档」分析图表暴露"哪一档机器才是真瓶颈" |
| **模具争抢** | 一套模具物理上同一时刻只能挂一台机；贪心算法常忽略 → 解不可执行 | 内置硬约束校验，违反方案整行标红、KPI 卡红字 |

---

## 解决方案

### 三种算法对比展示

| 算法 | 用途 | 速度 | 物理可执行 |
|---|---|---|---|
| **朴素启发式** | 反面教材：贪心忽略同模具互斥 | <10ms | ❌ 不可执行 |
| **严格启发式** | 生产可用的快速近似 | <10ms | ✅ |
| **CP-SAT (OR-Tools)** | 全局最优 / 离线规划 | 30 秒以内 | ✅ |

### 业务洞察可视化

- **甘特图**：按机台分行，订单按模具着色，换模/洗料用灰色窄条，每天 22:00–24:00 用浅灰背景标"保养时段"
- **机台利用率**：暴露 IMM-05/06 长期 100% 而 IMM-01/02 长期 25% 的兼容性失衡
- **模具瓶颈**：每模具"摊薄工作日 = 总工时 ÷ 兼容机台数"超过交期天数 → 调度算法救不了，必须从订单或采购侧解
- **吨位档**：按"最低需求吨位"分档，可装该档的机台数量越少越是真瓶颈
- **兼容机台**：每订单展示物理上可用的所有机台清单

---

## 效果（示例数据，30 单 / 6 机 / 10 模具）

| 指标 | 朴素启发式 | 严格启发式 | **CP-SAT** |
|---|---|---|---|
| 同模具违规 | **12 对（不可行）** | 0 | 0 |
| 过渡总分钟 | 1963 | 1082 | **1084** |
| 准时率 | 86.7% \* | 80.0% | **86.7%** |
| 平均延期 | 688 \* | 1463 分钟 | **991 分钟** |
| Makespan | 16.0d \* | 25.0d | **22.3d** |
| 求解耗时 | 9 ms | 9 ms | 3.3 s |

\* 朴素启发式 KPI 基于物理不可行解，仅作反面教材

**业务结论**：严格启发式与 CP-SAT 在过渡时间上接近，但 CP-SAT 在准时率上 **+6.7 个百分点**、
平均延期 **-32%**、makespan **-11%** —— 这就是全局优化（一次性看全部订单）vs 局部贪心（一单接一单）的标准差距。

---

## 截图

> 截图文件统一放在 `docs/screenshots/`，待补充

- `01_main.png` 主界面 + 5 卡 KPI
- `02_gantt.png` 排产甘特图
- `03_bottleneck.png` 瓶颈分析（吨位档）
- `04_compare.png` 三算法对比 tab

---

## 快速开始

```bash
# 1. 装依赖（推荐阿里源）
pip install -r requirements.txt --index-url https://mirrors.aliyun.com/pypi/simple/

# 2. 启动应用
streamlit run app.py

# 浏览器打开 http://localhost:8501
# 左侧点「使用示例数据」→ 选算法 → 「开始排产」
```

Windows PowerShell / cmd 用户跑命令行脚本时若中文乱码，前面加：

```bash
$env:PYTHONIOENCODING="utf-8"; $env:PYTHONUTF8="1"
```

### 命令行冒烟测试

```bash
# 重新生成示例数据
python src/data_loader.py

# 跑启发式 + 看 KPI
python tests/check_heuristic.py

# 三算法 KPI 对比
python tests/check_ortools.py

# 单独画甘特图（输出 output/gantt_heuristic.html）
python tests/check_visualization.py
```

---

## 技术栈

Python 3.10+ · pandas · numpy · openpyxl · **OR-Tools (CP-SAT)** · Plotly · Streamlit

无数据库，所有 I/O 走 Excel。

---

## 文档

- [业务背景与设计动机](docs/business_background.md) —— 为什么是这些约束，行业是怎么算账的
- [算法设计](docs/algorithm_design.md) —— 三种算法的模型与权衡

---

## 项目结构

```
injection-molding-scheduler/
├── app.py                          # Streamlit 主入口（5 KPI 卡 + 4 个 tab）
├── requirements.txt
├── data/                           # 示例 Excel 输入
│   ├── sample_orders.xlsx
│   ├── sample_machines.xlsx
│   └── sample_changeover.xlsx
├── src/
│   ├── data_loader.py              # I/O + 示例数据生成
│   ├── data_validator.py           # 中文友好的输入校验
│   ├── time_utils.py               # 22h/天工作分钟换算
│   ├── scheduler_heuristic.py      # 朴素 + 严格 启发式
│   ├── scheduler_ortools.py        # CP-SAT 求解器（AddCircuit 路径建模）
│   ├── metrics.py                  # 12+ 项 KPI 函数
│   ├── visualizer.py               # Plotly 甘特图
│   └── bottleneck.py               # 模具/吨位档/兼容机分析
├── tests/                          # 命令行冒烟脚本
└── docs/                           # 业务与算法文档
```

---

## 关于作者

我是一名 PMC，主业是注塑车间生产计划。
本项目希望体现的能力：

- **业务洞察**：能看见同行容易忽略的成本（洗料、吨位错配、模具争抢）
- **建模能力**：把车间约束翻译成 OR-Tools CP-SAT 可解的形式
- **工程落地**：从 Excel 输入到 Streamlit 交付，端到端跑通
- **文档表达**：把业务逻辑、算法决策、权衡用 README + docs 讲清楚

求职意向：PMC、生产计划、供应链规划，或制造业数据/算法岗。

---

> 项目按需求文档分 8 步增量开发，每步都有可验证产物。
> 详细开发过程见 [`PROGRESS.md`](PROGRESS.md)。
