# -*- coding: utf-8 -*-
"""资金流向分析模块 - 基于 pytdx 真实资金流向数据

利用 DataProvider 四层数据获取策略中的 L4 pytdx 资金流向数据，
提供超大单/大单/中单/小单四维资金流向分析、机构散户博弈、资金集中度等。

版本：1.0.0
"""
import pandas as pd
import numpy as np
from typing import Dict, Any, Optional, List
from ..core.base_module import BaseAnalysisModule, AnalysisResult


class FundFlowModule(BaseAnalysisModule):
    """资金流向分析：超大单/大单/中单/小单四维分析 + 机构散户博弈"""
    MODULE_NAME = "fund_flow"
    MODULE_DESC = "资金流向分析（真实逐笔聚合）"
    VERSION = "1.0.0"

    DEFAULT_CONFIG = {
        "watchlist_limit": 10,
        "big_order_threshold": 1000000,  # 大单阈值（元）
        "super_big_threshold": 5000000,  # 超大单阈值（元）
    }

    def _get_fund_flow(self, code: str) -> pd.DataFrame:
        """通过 DataProvider 获取资金流向"""
        try:
            import sys
            sys.path.insert(0, '/mnt/agents/output')
            from market_analyzer.data.data_provider import DataProvider
            provider = DataProvider(enable_online=False, enable_pytdx=True)
            return provider.get_fund_flow(code)
        except Exception as e:
            print(f"[FundFlow] 获取资金流向失败 {code}: {e}")
            return pd.DataFrame()

    def _get_history_fund_flow(self, code: str) -> pd.DataFrame:
        """通过 DataProvider 获取历史资金流向"""
        try:
            import sys
            sys.path.insert(0, '/mnt/agents/output')
            from market_analyzer.data.data_provider import DataProvider
            provider = DataProvider(enable_online=False, enable_pytdx=True)
            return provider.get_history_fund_flow(code)
        except Exception as e:
            print(f"[FundFlow] 获取历史资金流向失败 {code}: {e}")
            return pd.DataFrame()

    def analyze(self, df: pd.DataFrame, context: Optional[Dict[str, Any]] = None) -> AnalysisResult:
        """资金流向分析主入口"""
        watchlist = (context or {}).get("watchlist", [
            "sh600519", "sz000001", "sz300750", "sh601127", "sh601398",
            "sh600036", "sz002594", "sz000858", "sh600900", "sh601899",
        ])
        limit = self.config.get("watchlist_limit", 10)
        watchlist = watchlist[:limit]

        data = {}
        signals = []
        stock_analysis = []

        for code in watchlist:
            # 获取当日资金流向
            ff = self._get_fund_flow(code)
            if ff.empty:
                continue

            row = ff.iloc[0] if len(ff) == 1 else ff.iloc[-1]
            analysis = {"code": code}

            # 提取资金流向字段（根据 pytdx 实际返回字段调整）
            analysis["super_big_in"] = row.get("超大单流入", row.get("super_big_in", 0))
            analysis["super_big_out"] = row.get("超大单流出", row.get("super_big_out", 0))
            analysis["big_in"] = row.get("大单流入", row.get("big_in", 0))
            analysis["big_out"] = row.get("大单流出", row.get("big_out", 0))
            analysis["medium_in"] = row.get("中单流入", row.get("medium_in", 0))
            analysis["medium_out"] = row.get("中单流出", row.get("medium_out", 0))
            analysis["small_in"] = row.get("小单流入", row.get("small_in", 0))
            analysis["small_out"] = row.get("小单流出", row.get("small_out", 0))

            # 计算净流入
            analysis["super_big_net"] = analysis["super_big_in"] - analysis["super_big_out"]
            analysis["big_net"] = analysis["big_in"] - analysis["big_out"]
            analysis["medium_net"] = analysis["medium_in"] - analysis["medium_out"]
            analysis["small_net"] = analysis["small_in"] - analysis["small_out"]
            analysis["total_net"] = analysis["super_big_net"] + analysis["big_net"] + analysis["medium_net"] + analysis["small_net"]

            # 机构资金（超大单+大单）vs 散户资金（中单+小单）
            analysis["institution_net"] = analysis["super_big_net"] + analysis["big_net"]
            analysis["retail_net"] = analysis["medium_net"] + analysis["small_net"]
            analysis["institution_ratio"] = round(
                analysis["institution_net"] / (abs(analysis["institution_net"]) + abs(analysis["retail_net"])) * 100, 2
            ) if (abs(analysis["institution_net"]) + abs(analysis["retail_net"])) > 0 else 0

            # 资金博弈判断
            if analysis["institution_net"] > 0 and analysis["retail_net"] < 0:
                analysis["game_status"] = "机构吸筹"
            elif analysis["institution_net"] < 0 and analysis["retail_net"] > 0:
                analysis["game_status"] = "机构出货"
            elif analysis["institution_net"] > 0 and analysis["retail_net"] > 0:
                analysis["game_status"] = "共振流入"
            else:
                analysis["game_status"] = "共振流出"

            stock_analysis.append(analysis)

        if not stock_analysis:
            return AnalysisResult(self.MODULE_NAME, {}, "无法获取资金流向数据", [])

        # 汇总统计
        data["stock_analysis"] = stock_analysis

        # 全市场资金统计
        total_institution = sum(s["institution_net"] for s in stock_analysis)
        total_retail = sum(s["retail_net"] for s in stock_analysis)
        data["total_institution_net"] = round(total_institution, 2)
        data["total_retail_net"] = round(total_retail, 2)
        data["institution_dominance"] = round(
            total_institution / (abs(total_institution) + abs(total_retail)) * 100, 2
        ) if (abs(total_institution) + abs(total_retail)) > 0 else 0

        # 资金集中度（前3只吸金占比）
        sorted_by_net = sorted(stock_analysis, key=lambda x: abs(x["total_net"]), reverse=True)
        top3_net = sum(abs(s["total_net"]) for s in sorted_by_net[:3])
        total_net_abs = sum(abs(s["total_net"]) for s in stock_analysis)
        data["concentration_top3"] = round(top3_net / total_net_abs * 100, 2) if total_net_abs > 0 else 0

        # 信号生成
        inflow_stocks = [s for s in stock_analysis if s["total_net"] > 0]
        outflow_stocks = [s for s in stock_analysis if s["total_net"] < 0]

        if data["institution_dominance"] > 60:
            signals.append(f"机构资金主导（{data['institution_dominance']:.0f}%），观察清单整体机构净流入{data['total_institution_net']:.0f}万")
        elif data["institution_dominance"] < 40:
            signals.append(f"散户资金主导（{100-data['institution_dominance']:.0f}%），机构净流出{abs(data['total_institution_net']):.0f}万")

        if data["concentration_top3"] > 50:
            signals.append(f"资金高度集中，前3只吸金占比{data['concentration_top3']:.0f}%，注意分化风险")

        # 个股信号
        for s in stock_analysis[:3]:
            if s["game_status"] == "机构吸筹":
                signals.append(f"{s['code']} 机构吸筹({s['institution_net']:.0f}万)，散户卖出({s['retail_net']:.0f}万)")
            elif s["game_status"] == "机构出货":
                signals.append(f"{s['code']} 机构出货({abs(s['institution_net']):.0f}万)，散户接盘({s['retail_net']:.0f}万)")

        # 表格
        display_cols = ["code", "total_net", "institution_net", "retail_net", "game_status", "institution_ratio"]
        available_cols = [c for c in display_cols if c in stock_analysis[0]]
        tables = {
            "资金流向排名": pd.DataFrame(stock_analysis)[available_cols].sort_values("total_net", ascending=False),
        }

        summary = (
            f"机构净流入{data['total_institution_net']:.0f}万，"
            f"散户净流入{data['total_retail_net']:.0f}万，"
            f"机构主导度{data['institution_dominance']:.0f}%，"
            f"资金集中度{data['concentration_top3']:.0f}%，"
            f"流入{len(inflow_stocks)}只/流出{len(outflow_stocks)}只"
        )

        return AnalysisResult(self.MODULE_NAME, data, summary, signals, tables)
