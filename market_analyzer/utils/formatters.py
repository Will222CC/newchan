# -*- coding: utf-8 -*-
"""格式化与工具函数"""
import pandas as pd
import numpy as np


def format_pct(val: float, digits: int = 2) -> str:
    if pd.isna(val):
        return "N/A"
    return f"{val:.{digits}f}%"


def format_amount(val: float) -> str:
    if pd.isna(val):
        return "N/A"
    if val >= 10000:
        return f"{val/10000:.2f}万亿"
    return f"{val:.2f}亿"


def safe_div(a, b, default=0):
    try:
        return a / b if b != 0 else default
    except:
        return default


def winsorize(series: pd.Series, lower=0.01, upper=0.99):
    q_low = series.quantile(lower)
    q_high = series.quantile(upper)
    return series.clip(q_low, q_high)
