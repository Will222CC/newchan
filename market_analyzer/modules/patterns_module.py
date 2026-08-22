# -*- coding: utf-8 -*-
"""技术形态识别模块"""
import pandas as pd
import numpy as np
from typing import Dict, Any, Optional
from ..core.base_module import BaseAnalysisModule, AnalysisResult


class PatternsModule(BaseAnalysisModule):
    """技术形态分析：K线形态识别、特殊信号检测、光头光脚统计"""
    MODULE_NAME = "patterns"
    MODULE_DESC = "技术形态信号识别"
    VERSION = "1.0.0"

    DEFAULT_CONFIG = {
        "top_n": 100,
    }

    @staticmethod
    def _kline_pattern(row) -> str:
        """K线形态识别"""
        if row['最高价'] == row['最低价']:
            return "一字线"
        body = abs(row['现价'] - row['开盘价'])
        range_ = row['最高价'] - row['最低价']
        if range_ == 0:
            return "一字线"
        body_ratio = body / range_
        upper = (row['最高价'] - max(row['现价'], row['开盘价'])) / range_
        lower = (min(row['现价'], row['开盘价']) - row['最低价']) / range_

        if body_ratio < 0.1 and upper > 0.4 and lower > 0.4:
            return "十字星"
        elif row['现价'] > row['开盘价'] and lower > 0.5 and body_ratio > 0.3:
            return "锤子线"
        elif row['现价'] < row['开盘价'] and upper > 0.5 and body_ratio > 0.3:
            return "倒锤子"
        elif row['现价'] < row['开盘价'] and body_ratio > 0.6:
            return "大阴线"
        elif row['现价'] > row['开盘价'] and body_ratio > 0.6:
            return "大阳线"
        return "常态"

    def analyze(self, df: pd.DataFrame, context: Optional[Dict[str, Any]] = None) -> AnalysisResult:
        stock_df = self.pre_process(df)
        data = {}
        signals = []

        if len(stock_df) == 0:
            return AnalysisResult(self.MODULE_NAME, {}, "无股票数据", [])

        s = stock_df.copy()
        cfg = self.config

        # 1. K线形态分布
        s['K线形态'] = s.apply(self._kline_pattern, axis=1)
        pattern_dist = s['K线形态'].value_counts().to_dict()
        data["kline_patterns"] = {str(k): int(v) for k, v in pattern_dist.items()}

        # 2. 特殊形态
        # 光头光脚阴线
        bald_bear = s[(s['现价'] == s['最低价']) & (s['现价'] < s['开盘价'])]
        # 光头光脚阳线
        bald_bull = s[(s['现价'] == s['最高价']) & (s['现价'] > s['开盘价'])]
        # 长下影线
        long_lower = s[(s["price_position"] > 0.6) & (s['涨跌幅'] < -3)] if "price_position" in s.columns else pd.DataFrame()
        # 长上影线
        long_upper = s[(s["price_position"] < 0.3) & (s['涨跌幅'] > 3)] if "price_position" in s.columns else pd.DataFrame()

        data["bald_bearish"] = len(bald_bear)
        data["bald_bullish"] = len(bald_bull)
        data["long_lower_shadow"] = len(long_lower)
        data["long_upper_shadow"] = len(long_upper)

        # 3. 形态与板块关系
        if '板块' in s.columns:
            board_patterns = s.groupby(['板块', 'K线形态']).size().unstack(fill_value=0)
            data["board_patterns"] = board_patterns.to_dict()

        # 4. 大阳线/大阴线TOP
        big_yang = s[s['K线形态'] == "大阳线"].nlargest(cfg["top_n"], "成交额(亿)")
        big_yin = s[s['K线形态'] == "大阴线"].nsmallest(cfg["top_n"], "涨跌幅")

        data["big_yang_top"] = big_yang[['名称', '代码', '涨跌幅', '成交额(亿)', '板块']].to_dict("records") if len(big_yang) > 0 else []
        data["big_yin_top"] = big_yin[['名称', '代码', '涨跌幅', '成交额(亿)', '板块']].to_dict("records") if len(big_yin) > 0 else []

        # 5. 十字星信号（变盘信号）
        doji = s[s['K线形态'] == "十字星"]
        data["doji_count"] = len(doji)
        data["doji_large"] = doji[doji['成交额(亿)'] > 5][['名称', '代码', '涨跌幅', '成交额(亿)']].to_dict("records") if len(doji) > 0 else []

        # 信号
        if data["bald_bearish"] > 100:
            signals.append(f"光头光脚阴线{data['bald_bearish']}只，空头力量集中释放")
        if data["long_lower_shadow"] > 50:
            signals.append(f"长下影线{data['long_lower_shadow']}只，盘中存在承接力量")
        if data["doji_count"] > 200:
            signals.append(f"十字星{data['doji_count']}只，多空分歧加大，变盘信号增强")

        summary = f"形态：大阳线{pattern_dist.get('大阳线',0)}只、大阴线{pattern_dist.get('大阴线',0)}只、十字星{pattern_dist.get('十字星',0)}只"

        tables = {
            "K线形态分布": pd.DataFrame(list(pattern_dist.items()), columns=["形态", "家数"]),
            "大阳线TOP": big_yang[['名称', '代码', '涨跌幅', '成交额(亿)']].head(10) if len(big_yang) > 0 else pd.DataFrame(),
            "大阴线TOP": big_yin[['名称', '代码', '涨跌幅', '成交额(亿)']].head(10) if len(big_yin) > 0 else pd.DataFrame()
        }

        return AnalysisResult(self.MODULE_NAME, data, summary, signals, tables)
