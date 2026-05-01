"""
数据加载与示例数据生成模块

- load_orders / load_machines / load_changeover：从 Excel 读取
- generate_sample_data：按需求文档规则生成三份示例 Excel
"""

from __future__ import annotations

import os
import random
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd


# ----------------------------- 静态主数据 -----------------------------

# 模具主数据：模具编号 -> (材料, 腔数, 单件工时秒, 产品名)
MOLD_MASTER = {
    "M-A01": ("PP", 16, 12, "PP瓶盖-28mm"),
    "M-A02": ("PP", 8, 18, "PP牙刷柄-成人款"),
    "M-A03": ("PE", 12, 14, "PE化妆品瓶盖-圆形"),
    "M-A04": ("PP", 6, 20, "PP刷子柄-清洁刷"),
    "M-B01": ("PP", 8, 16, "PP餐具-勺子"),
    "M-B02": ("ABS", 4, 22, "ABS牙刷盒"),
    "M-B03": ("PP", 2, 28, "PP小收纳盒-1L"),
    "M-B04": ("PS", 4, 20, "PS透明饭盒盖"),
    "M-C01": ("PP", 1, 45, "PP收纳箱-15L"),
    "M-C02": ("PP", 1, 38, "PP脸盆-标准款"),
}

# 6 台注塑机配置
MACHINE_MASTER = [
    # (机台编号, 吨位, 兼容模具列表, 初始挂模, 初始颜色)
    ("IMM-01", 80,  ["M-A01", "M-A02", "M-A03", "M-A04"],                       "M-A01", "白色"),
    ("IMM-02", 100, ["M-A01", "M-A02", "M-A03", "M-A04"],                       "M-A02", "黑色"),
    ("IMM-03", 120, ["M-A01", "M-A02", "M-A03", "M-A04", "M-B01", "M-B02"],     "M-A03", "红色"),
    ("IMM-04", 160, ["M-B01", "M-B02", "M-B03", "M-B04"],                       "M-B01", "蓝色"),
    ("IMM-05", 200, ["M-B01", "M-B02", "M-B03", "M-B04", "M-C01"],              "M-B03", "绿色"),
    ("IMM-06", 250, ["M-B03", "M-B04", "M-C01", "M-C02"],                       "M-C01", "透明"),
]

COLORS = ["白色", "黑色", "透明", "红色", "蓝色", "绿色"]


def _series_of(mold_id: str) -> str:
    """从模具编号取系列字母，如 M-A01 -> 'A'"""
    return mold_id.split("-")[1][0]


# ----------------------------- 加载函数 -----------------------------

def load_orders(path: str | os.PathLike) -> pd.DataFrame:
    """读取订单表"""
    df = pd.read_excel(path, dtype={"order_id": str, "mold_id": str})
    df["due_date"] = pd.to_datetime(df["due_date"])
    return df


def load_machines(path: str | os.PathLike) -> pd.DataFrame:
    """读取机台表"""
    df = pd.read_excel(path, dtype={"machine_id": str})
    return df


def load_changeover(path: str | os.PathLike) -> pd.DataFrame:
    """读取换模时间矩阵（行列均为模具编号）"""
    df = pd.read_excel(path, index_col=0)
    return df


# ----------------------------- 示例数据生成 -----------------------------

def _generate_changeover_matrix(seed: int) -> pd.DataFrame:
    """生成换模时间矩阵：同模具=0，同系列45~75，跨系列90~150，跨材料+30"""
    rng = random.Random(seed)
    molds = list(MOLD_MASTER.keys())
    n = len(molds)
    matrix = np.zeros((n, n), dtype=int)

    for i, m1 in enumerate(molds):
        for j, m2 in enumerate(molds):
            if i == j:
                matrix[i][j] = 0
                continue
            same_series = _series_of(m1) == _series_of(m2)
            base = rng.randint(45, 75) if same_series else rng.randint(90, 150)
            mat1 = MOLD_MASTER[m1][0]
            mat2 = MOLD_MASTER[m2][0]
            if mat1 != mat2:
                base += 30  # 跨材料额外洗料
            matrix[i][j] = base

    return pd.DataFrame(matrix, index=molds, columns=molds)


def _generate_orders(seed: int) -> pd.DataFrame:
    """按规则生成 30 个订单"""
    rng = random.Random(seed)
    today = datetime.now().date()

    a_molds = [m for m in MOLD_MASTER if _series_of(m) == "A"]
    b_molds = [m for m in MOLD_MASTER if _series_of(m) == "B"]
    c_molds = [m for m in MOLD_MASTER if _series_of(m) == "C"]

    # 1) 批量分布：12 小 + 14 中 + 4 大
    batch_pools = (
        [("小", 5000, 10000)] * 12
        + [("中", 10000, 30000)] * 14
        + [("大", 30000, 80000)] * 4
    )
    rng.shuffle(batch_pools)

    # 2) 模具分配：A 18 / B 9 / C 3，并约束「大批量不落到 C 系列」
    #    （C 系列单腔，大批量会占机一个多月，与真实派工不符）
    non_large_idx = [i for i, b in enumerate(batch_pools) if b[0] != "大"]
    c_slots = rng.sample(non_large_idx, 3)
    remaining = [i for i in range(30) if i not in c_slots]
    ab_labels = ["A"] * 18 + ["B"] * 9
    rng.shuffle(ab_labels)
    mold_assignments: list[str] = [""] * 30
    for i in c_slots:
        mold_assignments[i] = rng.choice(c_molds)
    for i, label in zip(remaining, ab_labels):
        mold_assignments[i] = rng.choice(a_molds if label == "A" else b_molds)

    # 3) 交期分布：5 急 + 18 正常 + 7 远期
    due_buckets = (
        [("急", 1, 3)] * 5
        + [("正常", 5, 7)] * 18
        + [("远期", 10, 14)] * 7
    )
    rng.shuffle(due_buckets)

    # 4) 优先级：急单全高，正常单中，远期低（再各加一点扰动）
    rows = []
    for idx in range(30):
        mold_id = mold_assignments[idx]
        material, cavities, cycle, product_base = MOLD_MASTER[mold_id]
        color = rng.choice(COLORS)

        _, qmin, qmax = batch_pools[idx]
        # 数量取整百，避免太碎
        quantity = rng.randint(qmin // 100, qmax // 100) * 100

        bucket, dmin, dmax = due_buckets[idx]
        due = today + timedelta(days=rng.randint(dmin, dmax))

        if bucket == "急":
            priority = "高"
        elif bucket == "远期":
            priority = "低" if rng.random() < 0.7 else "中"
        else:
            priority = "中" if rng.random() < 0.7 else ("高" if rng.random() < 0.5 else "低")

        # 产品名：材料-颜色-规格（取模具 product_base 的尾段做规格）
        spec = product_base.split("-", 1)[1] if "-" in product_base else product_base
        product_name = f"{material}{spec.split('-')[0]}-{color}-{spec.split('-')[-1]}" \
            if "-" in spec else f"{material}{spec}-{color}"
        # 简化：直接用 模具产品名 + 颜色
        product_name = f"{product_base}-{color}"

        order_id = f"SO{today.strftime('%Y%m%d')}-{idx + 1:03d}"

        rows.append({
            "order_id": order_id,
            "product_name": product_name,
            "quantity": quantity,
            "mold_id": mold_id,
            "cavities": cavities,
            "material": material,
            "color": color,
            "cycle_time_seconds": float(cycle),
            "due_date": pd.Timestamp(due),
            "priority": priority,
        })

    return pd.DataFrame(rows)


def _generate_machines() -> pd.DataFrame:
    """生成机台表"""
    rows = []
    for mid, ton, comp, cur_mold, cur_color in MACHINE_MASTER:
        rows.append({
            "machine_id": mid,
            "tonnage": ton,
            "compatible_molds": ",".join(comp),
            "daily_hours": 22,
            "current_mold": cur_mold,
            "current_color": cur_color,
        })
    return pd.DataFrame(rows)


def build_sample_data(seed: int = 42) -> dict:
    """生成示例三张表（不落盘）。交期始终按"今天"为基准计算，演示数据不会过期。
    返回：{"orders": df, "machines": df, "changeover": df}
    """
    return {
        "orders": _generate_orders(seed),
        "machines": _generate_machines(),
        "changeover": _generate_changeover_matrix(seed),
    }


def generate_sample_data(output_dir: str | os.PathLike, seed: int = 42) -> dict:
    """生成示例三张表并落盘到 output_dir。"""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    data = build_sample_data(seed)
    data["orders"].to_excel(out / "sample_orders.xlsx", index=False)
    data["machines"].to_excel(out / "sample_machines.xlsx", index=False)
    data["changeover"].to_excel(out / "sample_changeover.xlsx")

    return data


if __name__ == "__main__":
    here = Path(__file__).resolve().parents[1] / "data"
    data = generate_sample_data(here)
    pd.set_option("display.width", 180)
    pd.set_option("display.max_columns", 20)

    print("\n=== sample_orders.xlsx (前 10 行) ===")
    print(data["orders"].head(10).to_string(index=False))
    print(f"\n订单总数: {len(data['orders'])}")
    print("优先级分布:", dict(data["orders"]["priority"].value_counts()))
    print("模具系列分布:", dict(data["orders"]["mold_id"].str[2].value_counts()))
    print("数量分布: min={}, max={}, mean={:.0f}".format(
        data["orders"]["quantity"].min(),
        data["orders"]["quantity"].max(),
        data["orders"]["quantity"].mean(),
    ))

    print("\n=== sample_machines.xlsx (全部 6 行) ===")
    print(data["machines"].to_string(index=False))

    print("\n=== sample_changeover.xlsx (10x10 矩阵) ===")
    print(data["changeover"].to_string())
