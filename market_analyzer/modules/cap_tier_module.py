# -*- coding: utf-8 -*-
"""市值分层分析模块 - 微盘/小盘/中盘/大盘/超大盘 各自表现与资金分布"""
import pandas as pd
import numpy as np
from typing import Dict, Any, Optional
from ..core.base_module import BaseAnalysisModule, AnalysisResult


class CapTierModule(BaseAnalysisModule):
    """市值分层分析：各市值层级表现、资金集中度、护盘/砸盘检测

    可用字段：mkt_cap_float_yi(流通市值亿), cap_tier(市值分档)
    核心逻辑：
    - 超大盘表现 → 机构资金动向
    - 微盘表现 → 游资/散户情绪
    - 市值-涨跌幅相关性 → 风格偏好
    """
    MODULE_NAME = '市值档'
    MODULE_DESC = "市值分层与风格分析"
    VERSION = "1.0.0"

    DEFAULT_CONFIG = {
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

        # 1. 市值分层统计
        if '市值档' in s.columns:
            cap_stats = s.groupby("市值档", observed=False).agg({
                "名称": "count",
                "涨跌幅": ["mean", "median", "std"],
                "成交额(亿)": ["sum", "mean"],
                "换手率": "mean"
            }).round(2)
            cap_stats.columns = ["count", "avg_change", "median_change", "std_change", "total_amount", "avg_amount", "avg_turnover"]
            data["cap_stats"] = cap_stats.to_dict("index")

            # 市值层级涨跌宽度
            cap_breadth = s.groupby("市值档", observed=False).apply(
                lambda x: round((x['涨跌幅'] > 0).sum() / max(len(x), 1) * 100, 1),
                include_groups=False
            ).to_dict()
            data["cap_breadth"] = cap_breadth

            # 资金集中度
            total_amount = s['成交额(亿)'].sum()
            cap_amount_pct = s.groupby("市值档", observed=False)['成交额(亿)'].sum() / total_amount * 100
            data["cap_amount_pct"] = cap_amount_pct.round(1).to_dict()

        # 2. 市值-涨跌幅相关性
        if '流通市值(亿)' in s.columns:
            corr = s['流通市值(亿)'].corr(s['涨跌幅'])
            data["市值涨跌相关"] = round(corr, 3)

            # 超大盘TOP
            mega = s[s['市值档'] == "超大盘"] if '市值档' in s.columns else s.nlargest(50, "流通市值(亿)")
            if len(mega) > 0:
                data["mega_avg_change"] = round(mega['涨跌幅'].mean(), 2)
                data["mega_up_ratio"] = round((mega['涨跌幅'] > 0).sum() / len(mega) * 100, 1)
                data["mega_strong"] = mega.nlargest(5, "涨跌幅")[['名称', '代码', '涨跌幅', '流通市值(亿)']].to_dict("records")
                data["mega_weak"] = mega.nsmallest(5, "涨跌幅")[['名称', '代码', '涨跌幅', '流通市值(亿)']].to_dict("records")

            # 微盘TOP
            micro = s[s['市值档'] == "微盘"] if '市值档' in s.columns else s.nsmallest(200, "流通市值(亿)")
            if len(micro) > 0:
                data["micro_avg_change"] = round(micro['涨跌幅'].mean(), 2)
                data["micro_up_ratio"] = round((micro['涨跌幅'] > 0).sum() / len(micro) * 100, 1)

        # 3. 大市值护盘/砸盘检测
        if '流通市值(亿)' in s.columns:
            large_cap = s[s['流通市值(亿)'] > 500]  # 流通市值>500亿
            if len(large_cap) > 0:
                data["large_cap_count"] = len(large_cap)
                data["large_cap_avg"] = round(large_cap['涨跌幅'].mean(), 2)
                data["large_cap_amount"] = round(large_cap['成交额(亿)'].sum(), 2)

                # 大市值涨 vs 小市值涨
                small_cap = s[s['流通市值(亿)'] < 50] if '流通市值(亿)' in s.columns else pd.DataFrame()
                if len(small_cap) > 0:
                    data["small_cap_avg"] = round(small_cap['涨跌幅'].mean(), 2)
                    data["large_small_spread"] = round(data["large_cap_avg"] - data["small_cap_avg"], 2)

        # 4. 市值与换手率关系
        if '市值档' in s.columns and '换手率' in s.columns:
            cap_turnover = s.groupby("市值档", observed=False)['换手率'].mean().round(2).to_dict()
            data["cap_turnover"] = cap_turnover

        # 5. 市值与估值关系
        if '市值档' in s.columns and 'PE(TTM)' in s.columns:
            cap_pe = s.groupby("市值档", observed=False)['PE(TTM)'].median().round(2).to_dict()
            data["cap_pe"] = cap_pe

        # 信号
        if data.get("large_small_spread", 0) > 2:
            signals.append(f"大盘({data['large_cap_avg']:+.2f}%)较小盘({data['small_cap_avg']:+.2f}%)超额{data['large_small_spread']:.1f}%，机构护盘")
        elif data.get("large_small_spread", 0) < -2:
            signals.append(f"小盘({data['small_cap_avg']:+.2f}%)较大盘({data['large_cap_avg']:+.2f}%)超额{abs(data['large_small_spread']):.1f}%，游资活跃")

        if data.get("市值涨跌相关", 0) > 0.3:
            signals.append(f"市值与涨跌幅正相关({data['cap_change_corr']:.2f})，大盘股占优")
        elif data.get("市值涨跌相关", 0) < -0.3:
            signals.append(f"市值与涨跌幅负相关({data['cap_change_corr']:.2f})，小盘股占优")

        if data.get("mega_up_ratio", 50) > 80 and data.get("micro_up_ratio", 50) < 30:
            signals.append("超大盘普涨但微盘普跌，极端二八分化")

        lca = data.get('large_cap_avg', 0)
        sca = data.get('small_cap_avg', 0)
        lca_str = f"{lca:+.2f}" if isinstance(lca, (int, float)) else str(lca)
        sca_str = f"{sca:+.2f}" if isinstance(sca, (int, float)) else str(sca)
        corr = data.get('cap_change_corr', 'N/A')
        summary = f"市值：大盘{lca_str}% vs 小盘{sca_str}%，相关{corr}"

        tables = {
            "市值分层统计": cap_stats.reset_index() if "cap_stats" in dir() or "cap_stats" in data else pd.DataFrame(),
            "大市值强弱": mega[['名称', '代码', '涨跌幅', '流通市值(亿)']].head(10) if "mega" in dir() and len(mega) > 0 else pd.DataFrame()
        }

        return AnalysisResult(self.MODULE_NAME, data, summary, signals, tables)
