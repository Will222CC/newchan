# -*- coding: utf-8 -*-
"""成本偏离分析模块 - 基于avg_cost(均价)与现价对比"""
import pandas as pd
import numpy as np
from typing import Dict, Any, Optional
from ..core.base_module import BaseAnalysisModule, AnalysisResult


class CostDeviationModule(BaseAnalysisModule):
    """成本偏离分析：当前价与日内均价偏离度、成本支撑/压力判断

    可用字段：avg_cost(均价), price(现价), open, high, low
    核心逻辑：
    - 价格 > 均价 → 日内获利盘占优
    - 价格 < 均价 → 日内套牢盘占优
    - 偏离度大 → 日内趋势强/弱
    """
    MODULE_NAME = '成本偏离'
    MODULE_DESC = "成本偏离与日内筹码分析"
    VERSION = "1.0.0"

    DEFAULT_CONFIG = {
        "deviation_threshold": 2.0,
        "top_n": 50,
    }

    def analyze(self, df: pd.DataFrame, context: Optional[Dict[str, Any]] = None) -> AnalysisResult:
        stock_df = self.pre_process(df)
        data = {}
        signals = []

        if len(stock_df) == 0:
            return AnalysisResult(self.MODULE_NAME, {}, "无股票数据", [])

        s = stock_df.copy()
        cfg = self.config

        if '均价' not in s.columns or s['均价'].isna().all():
            return AnalysisResult(self.MODULE_NAME, {}, "无均价数据", [])

        # 1. 成本偏离度计算
        s['成本偏离'] = (s['现价'] - s['均价']) / s['均价'] * 100
        s['成本偏离'] = s['成本偏离'].replace([np.inf, -np.inf], np.nan)

        data["avg_deviation"] = round(s['成本偏离'].mean(), 2)
        data["median_deviation"] = round(s['成本偏离'].median(), 2)
        data["std_deviation"] = round(s['成本偏离'].std(), 2)

        # 2. 成本偏离分层
        s['偏离分层'] = pd.cut(
            s['成本偏离'],
            bins=[-float('inf'), -5, -2, 0, 2, 5, float('inf')],
            labels=["大幅低于成本<-5%", "低于成本-5~-2%", "略低于成本-2~0%", "略高于成本0~2%", "高于成本2~5%", "大幅高于成本>5%"],
            include_lowest=True
        )
        dev_dist = s.groupby("偏离分层", observed=False).agg({
            "名称": "count",
            "涨跌幅": "mean",
            "成交额(亿)": "sum"
        }).rename(columns={"名称": "count"})
        data["deviation_distribution"] = dev_dist.to_dict("index")

        # 3. 成本上方/下方比例
        above_cost = s[s['成本偏离'] > 0]
        below_cost = s[s['成本偏离'] < 0]
        data["above_cost_ratio"] = round(len(above_cost) / len(s) * 100, 1)
        data["below_cost_ratio"] = round(len(below_cost) / len(s) * 100, 1)
        data["above_cost_avg_change"] = round(above_cost['涨跌幅'].mean(), 2) if len(above_cost) > 0 else 0
        data["below_cost_avg_change"] = round(below_cost['涨跌幅'].mean(), 2) if len(below_cost) > 0 else 0

        # 4. 极端偏离标的
        dev_up = s[s['成本偏离'] > cfg["deviation_threshold"]].nlargest(cfg["top_n"], "成本偏离")
        dev_down = s[s['成本偏离'] < -cfg["deviation_threshold"]].nsmallest(cfg["top_n"], "成本偏离")

        data["dev_up_top"] = dev_up[['名称', '代码', '成本偏离', '涨跌幅', '成交额(亿)']].to_dict("records")
        data["dev_down_top"] = dev_down[['名称', '代码', '成本偏离', '涨跌幅', '成交额(亿)']].to_dict("records")

        # 5. 板块成本偏离
        if '板块' in s.columns:
            board_dev = s.groupby("板块", observed=False).agg({
                "成本偏离": "mean",
                "涨跌幅": "mean"
            }).round(2)
            data["board_deviation"] = board_dev.to_dict("index")

        # 6. 市值分层成本偏离
        if '市值档' in s.columns:
            cap_dev = s.groupby("市值档", observed=False).agg({
                "成本偏离": "mean",
                "涨跌幅": "mean"
            }).round(2)
            data["cap_deviation"] = cap_dev.to_dict("index")

        # 7. 成本偏离与收盘位置关系
        # 收在均价上方但日内振幅大 → 冲高回落
        # 收在均价下方但日内振幅大 → 探底回升
        if '最高价' in s.columns and '最低价' in s.columns:
            s["amp"] = (s['最高价'] - s['最低价']) / s["昨收"] * 100
            pullback = s[(s['成本偏离'] > 0) & (s["amp"] > 8) & (s['涨跌幅'] < s['成本偏离'])]
            bounce = s[(s['成本偏离'] < 0) & (s["amp"] > 8) & (s['涨跌幅'] > s['成本偏离'])]
            data["pullback_count"] = len(pullback)
            data["bounce_count"] = len(bounce)

        # 信号
        if data["above_cost_ratio"] > 70:
            signals.append(f"{data['above_cost_ratio']:.1f}%个股收在均价上方，日内多头主导")
        elif data["above_cost_ratio"] < 30:
            signals.append(f"仅{data['above_cost_ratio']:.1f}%个股收在均价上方，日内空头主导")

        if data.get("pullback_count", 0) > 50:
            signals.append(f"冲高回落个股{data['pullback_count']}只，上方抛压沉重")
        if data.get("bounce_count", 0) > 50:
            signals.append(f"探底回升个股{data['bounce_count']}只，下方承接有力")

        summary = f"成本偏离：均价上方{data['above_cost_ratio']:.1f}%，平均偏离{data['avg_deviation']:+.2f}%"

        tables = {
            "高于成本TOP": dev_up[['名称', '代码', '成本偏离', '涨跌幅']].head(10) if len(dev_up) > 0 else pd.DataFrame(),
            "低于成本TOP": dev_down[['名称', '代码', '成本偏离', '涨跌幅']].head(10) if len(dev_down) > 0 else pd.DataFrame()
        }

        return AnalysisResult(self.MODULE_NAME, data, summary, signals, tables)
