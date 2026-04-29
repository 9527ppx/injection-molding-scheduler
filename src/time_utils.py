"""
工作时间换算工具

约定：注塑车间每天工作 22 小时（剩余 2 小时为机台保养、休息），
算法内部统一用"工作分钟数"作为时间单位（从规划起点 0 开始累加），
日历时间和工作分钟之间的换算集中在此模块。
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd

# 每天有效工作分钟数（22 小时 × 60）
WORK_MINUTES_PER_DAY = 22 * 60


def calendar_to_work_min(target_dt, start_dt) -> int:
    """日历时间 -> 累计工作分钟数

    简化模型：每天 0:00~22:00 计入工作时间，22:00~24:00 视为休息。
    若 target_dt 落在休息区间，按当天 22:00 截断。
    """
    target = pd.Timestamp(target_dt)
    start = pd.Timestamp(start_dt)
    days = (target.date() - start.date()).days
    minute_of_day = target.hour * 60 + target.minute
    minute_of_day = min(minute_of_day, WORK_MINUTES_PER_DAY)
    return days * WORK_MINUTES_PER_DAY + minute_of_day


def due_date_to_work_min(due_date, start_dt) -> int:
    """交期（日历日）-> "当天结束前必须完工"对应的工作分钟上限

    示例数据中 due_date 通常只有日期部分（00:00:00），
    业务上"交期=4 月 30 日"是指当天下班前交付。
    所以截止点取该日的 22:00（当天工作结束），等价于 (days_diff + 1) 个完整工作日。
    """
    due = pd.Timestamp(due_date)
    start = pd.Timestamp(start_dt)
    days = (due.date() - start.date()).days
    return (days + 1) * WORK_MINUTES_PER_DAY


def work_min_to_calendar(work_min: int, start_dt) -> datetime:
    """累计工作分钟数 -> 日历时间

    对甘特图展示用。把每天 22:00~次日 0:00 的 2 小时空隙跳过。
    """
    start = pd.Timestamp(start_dt)
    full_days = work_min // WORK_MINUTES_PER_DAY
    remainder = work_min % WORK_MINUTES_PER_DAY
    return (start + timedelta(days=full_days, minutes=remainder)).to_pydatetime()
