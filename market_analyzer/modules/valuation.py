# -*- coding: utf-8 -*-
"""估值分析模块"""
import pandas as pd
import numpy as np
from typing import Dict, Any, Optional
from ..core.base_module import BaseAnalysisModule, AnalysisResult


class ValuationModule(BaseAnalysisModule):
    """估值分析：全市场估值水位、破净股、高估值风险"""
    MODULE_NAME = "valuation"
    MODULE_DESC = "估值与定价分析"
    VERSION = "1.0.0"

    DEFAULT_CONFIG = {
        "pb_threshold": 1.0,
        "pe_high_threshold": 100,
        "min_cap": 50,
    }

    def analyze(self, df: pd.DataFrame, context: Optional[Dict[str, Any]] = None) -> AnalysisResult:
        stock_df = self.pre_process(df)
        data = {}
        signals = []

        valid_pe = stock_df[(stock_df['PE(TTM)'].notna()) & (stock_df['PE(TTM)'] > 0)]
        valid_pb = stock_df[stock_df['PB'].notna()]

        if len(valid_pe) > 0:
            data['pe_median'] = round(valid_pe['PE(TTM)'].median(), 2)
            data['pe_mean'] = round(valid_pe['PE(TTM)'].mean(), 2)
            data['pe_10pct'] = round(valid_pe['PE(TTM)'].quantile(0.1), 2)
            data['pe_90pct'] = round(valid_pe['PE(TTM)'].quantile(0.9), 2)

        if len(valid_pb) > 0:
            data['pb_median'] = round(valid_pb['PB'].median(), 2)
            data['pb_mean'] = round(valid_pb['PB'].mean(), 2)

        if len(valid_pb) > 0:
            pb_stocks = valid_pb[valid_pb['PB'] < self.config['pb_threshold']]
            data['pb_stocks_count'] = len(pb_stocks)
            data['pb_stocks_pct'] = round(len(pb_stocks) / len(valid_pb) * 100, 2)
            data['pb_stocks'] = pb_stocks.nsmallest(10, 'PB')[['名称', '代码', 'PB', '涨跌幅', '流通市值(亿)']].to_dict('records')

            if data['pb_stocks_pct'] > 10:
                signals.append(f"破净股占比达{data['pb_stocks_pct']:.1f}%，市场进入深度价值区间")

        high_val = stock_df[
            (stock_df['PE(TTM)'] > self.config['pe_high_threshold']) |
            (stock_df['PE(TTM)'] < 0)
        ]
        high_val_large = high_val[high_val['流通市值(亿)'] > self.config['min_cap']]
        data['high_val_count'] = len(high_val)
        data['high_val_large'] = high_val_large[['名称', '代码', 'PE(TTM)', '流通市值(亿)', '涨跌幅']].to_dict('records')

        if len(valid_pe) > 0:
            valid_pe_copy = valid_pe.copy()
            valid_pe_copy['pe_group'] = pd.qcut(valid_pe_copy['PE(TTM)'], q=5, labels=['极低', '较低', '中等', '较高', '极高'])
            pe_vs_change = valid_pe_copy.groupby('pe_group', observed=False)['涨跌幅'].mean().round(2).to_dict()
            data['pe_vs_change'] = pe_vs_change

            if pe_vs_change.get('极高', 0) < pe_vs_change.get('极低', 0) - 2:
                signals.append("高估值组跌幅显著大于低估值组，市场处于杀估值阶段")

        summary = f"PE中位数{data.get('pe_median', 'N/A')}倍，破净股{data.get('pb_stocks_count', 0)}只({data.get('pb_stocks_pct', 0)}%)"

        return AnalysisResult(self.MODULE_NAME, data, summary, signals)
