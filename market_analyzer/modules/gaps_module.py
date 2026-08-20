# -*- coding: utf-8 -*-
"""开盘缺口分析模块"""
import pandas as pd
import numpy as np
from typing import Dict, Any, Optional
from ..core.base_module import BaseAnalysisModule, AnalysisResult


class GapsModule(BaseAnalysisModule):
    """开盘缺口深度分析：缺口分布、缺口修复率、缺口方向与板块关系"""
    MODULE_NAME = "gaps"
    MODULE_DESC = "开盘缺口分析"
    VERSION = "1.0.0"

    DEFAULT_CONFIG = {
        "gap_threshold": 3.0,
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

        # 计算开盘缺口
        if '开盘价' in s.columns and "昨收" in s.columns:
            s['缺口幅度'] = (s['开盘价'] - s["昨收"]) / s["昨收"] * 100
        else:
            return AnalysisResult(self.MODULE_NAME, {}, "缺少开盘/昨收数据", [])

        # 1. 缺口分类
        gap_down = s[s['缺口幅度'] < -cfg["gap_threshold"]]
        gap_up = s[s['缺口幅度'] > cfg["gap_threshold"]]
        gap_flat = s[abs(s['缺口幅度']) <= cfg["gap_threshold"]]

        data["gap_down_count"] = len(gap_down)
        data["gap_up_count"] = len(gap_up)
        data["gap_flat_count"] = len(gap_flat)
        data["gap_down_avg"] = round(gap_down['缺口幅度'].mean(), 2) if len(gap_down) > 0 else 0
        data["gap_up_avg"] = round(gap_up['缺口幅度'].mean(), 2) if len(gap_up) > 0 else 0

        # 2. 缺口修复率
        # 修复 = 收盘价相对开盘价的变动，抵消了缺口
        if len(gap_down) > 0:
            gap_down = gap_down.copy()
            gap_down["修复幅度"] = gap_down['涨跌幅'] - gap_down['缺口幅度']
            data["gap_down_recovery"] = round(gap_down['修复幅度'].mean(), 2)
            data["gap_down_recovery_rate"] = round((gap_down['修复幅度'] > 0).sum() / len(gap_down) * 100, 1)
            data["gap_down_top"] = gap_down.nsmallest(cfg["top_n"], "缺口幅度")[['名称', '代码', '缺口幅度', '涨跌幅', '修复幅度', '成交额(亿)']].to_dict("records")

        if len(gap_up) > 0:
            gap_up = gap_up.copy()
            gap_up["after"] = gap_up['涨跌幅']
            data["gap_up_after"] = round(gap_up["after"].mean(), 2)
            data["gap_up_fade_rate"] = round((gap_up["after"] < gap_up['缺口幅度']).sum() / len(gap_up) * 100, 1)
            data["gap_up_top"] = gap_up.nlargest(cfg["top_n"], "缺口幅度")[['名称', '代码', '缺口幅度', '涨跌幅', '成交额(亿)']].to_dict("records")

        # 3. 缺口与板块
        if '板块' in s.columns:
            board_gap = s.groupby("板块", observed=False).agg({
                "缺口幅度": "mean",
                "涨跌幅": "mean"
            }).round(2)
            data["board_gap"] = board_gap.to_dict("index")

        # 4. 缺口与市值
        if '市值档' in s.columns:
            cap_gap = s.groupby("市值档", observed=False).agg({
                "缺口幅度": "mean",
                "涨跌幅": "mean"
            }).round(2)
            data["cap_gap"] = cap_gap.to_dict("index")

        # 5. 大幅低开后修复的标的（V型反转候选）
        if len(gap_down) > 0:
            v_reversal = gap_down[gap_down['修复幅度'] > 3]
            data["v_reversal"] = v_reversal.nlargest(10, "修复幅度")[['名称', '代码', '缺口幅度', '涨跌幅', '修复幅度', '成交额(亿)']].to_dict("records")

        # 信号
        if data["gap_down_count"] > 200:
            signals.append(f"大幅低开个股{data['gap_down_count']}只，隔夜利空消化不充分")
        if data.get("gap_down_recovery_rate", 0) > 50:
            signals.append(f"低开修复率{data['gap_down_recovery_rate']:.1f}%，盘中承接力较强")
        if data.get("gap_up_fade_rate", 0) > 60:
            signals.append(f"高开低走率{data['gap_up_fade_rate']:.1f}%，追涨资金被套")

        summary = f"缺口：低开{data['gap_down_count']}只(均{data['gap_down_avg']:+.2f}%)、高开{data['gap_up_count']}只(均{data['gap_up_avg']:+.2f}%)"

        tables = {
            "大幅低开TOP": gap_down[['名称', '代码', '缺口幅度', '涨跌幅']].nsmallest(10, "缺口幅度") if len(gap_down) > 0 else pd.DataFrame(),
            "大幅高开TOP": gap_up[['名称', '代码', '缺口幅度', '涨跌幅']].nlargest(10, "缺口幅度") if len(gap_up) > 0 else pd.DataFrame()
        }

        return AnalysisResult(self.MODULE_NAME, data, summary, signals, tables)
