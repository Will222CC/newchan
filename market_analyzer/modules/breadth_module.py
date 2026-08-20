# -*- coding: utf-8 -*-
"""市场宽度分析模块"""
import pandas as pd
import numpy as np
from typing import Dict, Any, Optional
from ..core.base_module import BaseAnalysisModule, AnalysisResult


class BreadthModule(BaseAnalysisModule):
    """市场宽度指标：上涨宽度、新高新低、站上均线、板块宽度"""
    MODULE_NAME = "breadth"
    MODULE_DESC = "市场宽度分析"
    VERSION = "1.0.0"

    DEFAULT_CONFIG = {
        "new_high_pct": 5.0,
        "new_low_pct": -5.0,
    }

    def analyze(self, df: pd.DataFrame, context: Optional[Dict[str, Any]] = None) -> AnalysisResult:
        stock_df = self.pre_process(df)
        data = {}
        signals = []

        if len(stock_df) == 0:
            return AnalysisResult(self.MODULE_NAME, {}, "无股票数据", [])

        s = stock_df.copy()
        cfg = self.config
        n_total = len(s)

        # 1. 上涨宽度
        up = s[s['涨跌幅'] > 0]
        down = s[s['涨跌幅'] < 0]
        data["up_breadth"] = round(len(up) / n_total * 100, 1)
        data["down_breadth"] = round(len(down) / n_total * 100, 1)

        # 2. 阶段新高/新低（基于当日高低点与昨收比较）
        if '最高价' in s.columns and '最低价' in s.columns and "昨收" in s.columns:
            new_high = s[s['最高价'] > s["昨收"] * (1 + cfg["new_high_pct"] / 100)]
            new_low = s[s['最低价'] < s["昨收"] * (1 + cfg["new_low_pct"] / 100)]
            data["new_high_count"] = len(new_high)
            data["new_low_count"] = len(new_low)
            data["new_high_low_ratio"] = round(len(new_high) / max(len(new_low), 1), 2)

        # 3. 站上昨收
        if '现价' in s.columns and "昨收" in s.columns:
            above_yesterday = s[s['现价'] > s["昨收"]]
            data["above_yesterday_ratio"] = round(len(above_yesterday) / n_total * 100, 1)

        # 4. 站上开盘价
        if '现价' in s.columns and '开盘价' in s.columns:
            above_open = s[s['现价'] > s['开盘价']]
            data["above_open_ratio"] = round(len(above_open) / n_total * 100, 1)

        # 5. 板块宽度
        if '板块' in s.columns:
            board_breadth = s.groupby("板块", observed=False).agg({
                "涨跌幅": lambda x: (x > 0).sum() / max(len(x), 1) * 100,
                "名称": "count"
            }).round(1)
            board_breadth.columns = ["up_breadth_pct", "count"]
            data["board_breadth"] = board_breadth.to_dict("index")

        # 6. 市值宽度
        if '市值档' in s.columns:
            cap_breadth = s.groupby("市值档", observed=False).agg({
                "涨跌幅": lambda x: (x > 0).sum() / max(len(x), 1) * 100,
                "名称": "count"
            }).round(1)
            cap_breadth.columns = ["up_breadth_pct", "count"]
            data["cap_breadth"] = cap_breadth.to_dict("index")

        # 7. 涨跌中位数 vs 均值
        data["median_change"] = round(s['涨跌幅'].median(), 2)
        data["mean_change"] = round(s['涨跌幅'].mean(), 2)
        data["mean_median_diff"] = round(data["mean_change"] - data["median_change"], 2)

        # 8. 涨跌分布偏度
        data["skewness"] = round(s['涨跌幅'].skew(), 3)

        # 信号
        if data["up_breadth"] < 20:
            signals.append(f"上涨宽度仅{data['up_breadth']:.1f}%，市场普跌")
        if data["up_breadth"] > 80:
            signals.append(f"上涨宽度达{data['up_breadth']:.1f}%，市场普涨")

        if "new_high_low_ratio" in data and data["new_high_low_ratio"] < 0.2:
            signals.append(f"新高/新低比仅{data['new_high_low_ratio']:.2f}，创阶段新低个股占优")

        if data.get("mean_median_diff", 0) > 1:
            signals.append(f"均值({data['mean_change']:+.2f}%)显著高于中位数({data['median_change']:+.2f}%)，权重股护盘")
        elif data.get("mean_median_diff", 0) < -1:
            signals.append(f"均值({data['mean_change']:+.2f}%)显著低于中位数({data['median_change']:+.2f}%)，权重股砸盘")

        summary = f"上涨宽度{data['up_breadth']:.1f}%，新高{data.get('new_high_count',0)}家/新低{data.get('new_low_count',0)}家"

        tables = {
            "板块宽度": board_breadth.reset_index() if '板块' in s.columns else pd.DataFrame(),
            "市值宽度": cap_breadth.reset_index() if '市值档' in s.columns else pd.DataFrame()
        }

        return AnalysisResult(self.MODULE_NAME, data, summary, signals, tables)
