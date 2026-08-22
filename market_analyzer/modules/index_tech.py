# -*- coding: utf-8 -*-
"""指数技术分析模块"""
import pandas as pd
import numpy as np
from typing import Dict, Any, Optional
from ..core.base_module import BaseAnalysisModule, AnalysisResult


class IndexTechModule(BaseAnalysisModule):
    """指数技术分析：核心指数表现、宽基对比、技术位"""
    MODULE_NAME = "index_tech"
    MODULE_DESC = "指数技术面分析"
    VERSION = "1.0.0"

    DEFAULT_CONFIG = {
        "core_indices": ['上证指数', '深证成指', '创业板指', '科创50', '上证50', '沪深300', '中证500', '中证1000', '北证50']
    }

    def analyze(self, df: pd.DataFrame, context: Optional[Dict[str, Any]] = None) -> AnalysisResult:
        idx_df = df[df['分类'] == 'index'].copy()
        data = {}
        signals = []

        if len(idx_df) == 0:
            return AnalysisResult(self.MODULE_NAME, {}, "无指数数据", [])

        core_names = self.config['core_indices']
        core_idx = idx_df[idx_df['名称'].isin(core_names)].copy()
        core_idx = core_idx.sort_values('涨跌幅')
        data['core_performance'] = core_idx[['名称', '代码', '涨跌幅', '成交额(亿)', '换手率']].to_dict('records')

        if len(core_idx) > 0:
            large = core_idx[core_idx['名称'].isin(['上证50', '沪深300'])]['涨跌幅'].mean()
            small = core_idx[core_idx['名称'].isin(['中证1000', '国证2000'])]['涨跌幅'].mean()
            if not pd.isna(large) and not pd.isna(small):
                data['large_small_spread'] = round(large - small, 2)
                if data['large_small_spread'] > 2:
                    signals.append(f"大盘较小盘超额{data['large_small_spread']:.1f}%，风格极端偏向蓝筹防御")

        data['total_index_amount'] = round(core_idx['成交额(亿)'].sum(), 2)

        data['max_index'] = core_idx.loc[core_idx['涨跌幅'].idxmax(), ['名称', '涨跌幅']].to_dict() if len(core_idx) > 0 else {}
        data['min_index'] = core_idx.loc[core_idx['涨跌幅'].idxmin(), ['名称', '涨跌幅']].to_dict() if len(core_idx) > 0 else {}

        worst = data.get('min_index', {})
        best = data.get('max_index', {})
        summary = f"指数分化：{worst.get('名称', 'N/A')}领跌{worst.get('涨跌幅', 0):.2f}%，{best.get('名称', 'N/A')}抗跌{best.get('涨跌幅', 0):.2f}%"

        tables = {
            "核心指数": core_idx[['名称', '涨跌幅', '成交额(亿)', '换手率']].sort_values('涨跌幅')
        }

        return AnalysisResult(self.MODULE_NAME, data, summary, signals, tables)
