# -*- coding: utf-8 -*-
"""筹码结构分析模块 - 换手率分层、成交额分层、筹码状态诊断"""
import pandas as pd
import numpy as np
from typing import Dict, Any, Optional
from ..core.base_module import BaseAnalysisModule, AnalysisResult


class ChipsModule(BaseAnalysisModule):
    """筹码结构分析：换手率分层、成交额分层、筹码锁定/松动/恐慌抛售诊断

    核心逻辑：
    - 换手率分层 → 判断筹码活跃程度
    - 成交额分层 → 判断资金参与度
    - 筹码状态 → 结合换手+振幅+涨跌幅判断筹码是锁定、松动还是恐慌抛售
    """
    MODULE_NAME = "chips"
    MODULE_DESC = "筹码结构分析"
    VERSION = "1.0.0"

    DEFAULT_CONFIG = {
        "turnover_bins": [0, 1, 3, 8, 15, 30, 100],
        "turnover_labels": ["极低<1%", "低1-3%", "正常3-8%", "活跃8-15%", "高换手15-30%", "超高>30%"],
        "amount_bins": [0, 0.5, 2, 10, 50, float('inf')],
        "amount_labels": ["地量<0.5亿", "小量0.5-2亿", "中等2-10亿", "大量10-50亿", "天量>50亿"],
    }

    def analyze(self, df: pd.DataFrame, context: Optional[Dict[str, Any]] = None) -> AnalysisResult:
        stock_df = self.pre_process(df)
        data = {}
        signals = []

        if len(stock_df) == 0:
            return AnalysisResult(self.MODULE_NAME, {}, "无股票数据", [])

        cfg = self.config
        s = stock_df.copy()

        # 1. 换手率分层统计
        s['换手分层'] = pd.cut(
            s['换手率'],
            bins=cfg["turnover_bins"],
            labels=cfg["turnover_labels"],
            include_lowest=True
        )
        to_dist = s.groupby("换手分层", observed=False).agg({
            "名称": "count",
            "涨跌幅": "mean",
            "成交额(亿)": "sum"
        }).rename(columns={"名称": "count"})
        to_dist["amount_pct"] = (to_dist['成交额(亿)'] / s['成交额(亿)'].sum() * 100).round(2)
        data["turnover_distribution"] = to_dist.to_dict("index")

        # 2. 成交额分层统计
        s['成交额分层'] = pd.cut(
            s['成交额(亿)'],
            bins=cfg["amount_bins"],
            labels=cfg["amount_labels"],
            include_lowest=True
        )
        amt_dist = s.groupby("成交额分层", observed=False).agg({
            "名称": "count",
            "涨跌幅": "mean",
            "换手率": "mean"
        }).rename(columns={"名称": "count"})
        data["amount_distribution"] = amt_dist.to_dict("index")

        # 3. 筹码状态诊断
        if '最高价' in s.columns and '最低价' in s.columns and "昨收" in s.columns:
            s["amplitude_calc"] = (s['最高价'] - s['最低价']) / s["昨收"] * 100
        else:
            s["amplitude_calc"] = s.get("振幅", 0)

        def diagnose_chip(row):
            to = row['换手率']
            amp = row["amplitude_calc"]
            chg = row['涨跌幅']
            if to < 2 and amp < 4:
                return "筹码锁定"
            elif to > 15 and amp > 10 and chg < -5:
                return "恐慌抛售"
            elif to > 15 and amp > 10:
                return "筹码松动"
            elif to > 8 and amp > 6:
                return "活跃换手"
            else:
                return "正常换手"

        s['筹码状态'] = s.apply(diagnose_chip, axis=1)
        chip_dist = s['筹码状态'].value_counts().to_dict()
        data['筹码状态'] = {str(k): int(v) for k, v in chip_dist.items()}

        chip_perf = s.groupby("筹码状态", observed=False)['涨跌幅'].mean().round(2).to_dict()
        data["chip_perf"] = chip_perf

        # 4. 板块筹码对比
        if '板块' in s.columns:
            board_chips = s.groupby("板块", observed=False).agg({
                "换手率": "mean",
                "amplitude_calc": "mean",
                "成交额(亿)": "sum"
            }).round(2)
            data["board_chips"] = board_chips.to_dict("index")

        # 5. 市值分层筹码
        if '市值档' in s.columns:
            cap_chips = s.groupby("市值档", observed=False).agg({
                "换手率": "mean",
                "amplitude_calc": "mean",
                "涨跌幅": "mean"
            }).round(2)
            data["cap_chips"] = cap_chips.to_dict("index")

        # 信号
        panic_count = chip_dist.get("恐慌抛售", 0)
        if panic_count > 50:
            signals.append(f"恐慌抛售个股达{panic_count}只，筹码高位松动，警惕多杀多")

        lock_ratio = chip_dist.get("筹码锁定", 0) / len(s) * 100
        if lock_ratio > 60:
            signals.append(f"筹码锁定比例高达{lock_ratio:.1f}%，市场观望情绪浓厚")

        high_to = to_dist.loc[to_dist.index[-1], "count"] if len(to_dist) > 0 else 0
        if high_to > 100:
            signals.append(f"超高换手(>30%)个股{high_to}只，投机情绪过热")

        summary = f"筹码：锁定{chip_dist.get('筹码锁定',0)}只、松动{chip_dist.get('筹码松动',0)}只、恐慌{panic_count}只"

        tables = {
            "换手率分层": to_dist.reset_index() if len(to_dist) > 0 else pd.DataFrame(),
            "筹码状态分布": pd.DataFrame(list(chip_dist.items()), columns=["状态", "家数"])
        }

        return AnalysisResult(self.MODULE_NAME, data, summary, signals, tables)
