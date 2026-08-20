# -*- coding: utf-8 -*-
"""财务质量评分模块 - 基于 pytdx 财务数据

利用 DataProvider 四层数据获取策略中的 L4 pytdx 财务数据，
提供盈利能力、现金流质量、偿债能力、成长能力、风险预警等多维度财务分析。

版本：1.0.0
"""
import pandas as pd
import numpy as np
from typing import Dict, Any, Optional, List
from ..core.base_module import BaseAnalysisModule, AnalysisResult


class FinancialQualityModule(BaseAnalysisModule):
    """财务质量评分：ROE/现金流/偿债能力/成长能力/风险预警"""
    MODULE_NAME = "financial_quality"
    MODULE_DESC = "财务质量评分"
    VERSION = "1.0.0"

    DEFAULT_CONFIG = {
        "min_roe": 10,
        "max_debt_ratio": 70,
        "min_cashflow_ratio": 0.5,
        "watchlist_limit": 5,
    }

    # 财务字段中文映射
    FIELD_MAP = {
        "liutongguben": "流通股本",
        "zongguben": "总股本",
        "guojiagu": "国家股",
        "faqirenfarengu": "发起人法人股",
        "farengu": "法人股",
        "bgu": "B股",
        "hgu": "H股",
        "zhigonggu": "职工股",
        "zongzichan": "总资产",
        "liudongzichan": "流动资产",
        "gudingzichan": "固定资产",
        "wuxingzichan": "无形资产",
        "gudongrenshu": "股东人数",
        "liudongfuzhai": "流动负债",
        "changqifuzhai": "长期负债",
        "zibengongjijin": "资本公积金",
        "jingzichan": "净资产",
        "zhuyingshouru": "主营收入",
        "zhuyinglirun": "主营利润",
        "yingshouzhangkuan": "应收账款",
        "yingyelirun": "营业利润",
        "touzishouyu": "投资收益",
        "jingyingxianjinliu": "经营现金流",
        "zongxianjinliu": "总现金流",
        "cunhuo": "存货",
        "lirunzonghe": "利润总和",
        "shuihoulirun": "税后利润",
        "jinglirun": "净利润",
        "weifenlirun": "未分利润",
        "meigujing_zichan": "每股净资产",
    }

    def _get_finance(self, code: str) -> pd.DataFrame:
        """通过 DataProvider 获取财务数据"""
        try:
            import sys
            sys.path.insert(0, '/mnt/agents/output')
            from market_analyzer.data.data_provider import DataProvider
            provider = DataProvider(enable_online=False, enable_pytdx=True)
            return provider.get_finance(code)
        except Exception as e:
            print(f"[FinancialQuality] 获取财务数据失败 {code}: {e}")
            return pd.DataFrame()

    def _safe_get(self, row: pd.Series, keys: List[str], default: Any = np.nan) -> Any:
        """安全获取字段值（支持多字段名匹配）"""
        for key in keys:
            if key in row.index and pd.notna(row[key]):
                return row[key]
        return default

    def analyze(self, df: pd.DataFrame, context: Optional[Dict[str, Any]] = None) -> AnalysisResult:
        """财务质量分析主入口"""
        watchlist = (context or {}).get("watchlist", ["sh600519", "sz000001", "sz300750", "sh601127", "sh601398"])
        limit = self.config.get("watchlist_limit", 5)
        watchlist = watchlist[:limit]

        data = {}
        signals = []
        stock_analysis = []

        for code in watchlist:
            fin = self._get_finance(code)
            if fin.empty:
                continue

            row = fin.iloc[0]
            analysis = {"code": code}

            # 1. 盈利能力
            # pytdx返回拼音字段，尝试多种字段名
            analysis["roe"] = self._safe_get(row, ["净资产收益率", "ROE", "roe"])
            analysis["gross_margin"] = self._safe_get(row, ["毛利率", "gross_margin"])
            analysis["net_margin"] = self._safe_get(row, ["净利率", "net_margin"])
            analysis["operating_margin"] = self._safe_get(row, ["营业利润率", "operating_margin"])

            # 如果ROE未获取到，尝试用净利润/净资产自行计算
            if pd.isna(analysis["roe"]):
                net_profit = self._safe_get(row, ["净利润", "jinglirun", "net_profit"])
                net_asset = self._safe_get(row, ["净资产", "jingzichan", "net_asset", "total_equity"])
                if pd.notna(net_profit) and pd.notna(net_asset) and net_asset != 0:
                    analysis["roe"] = round(net_profit / net_asset * 100, 2)

            # 2. 现金流质量
            analysis["operating_cf"] = self._safe_get(row, ["经营现金流", "jingyingxianjinliu", "operating_cashflow"])
            analysis["total_cf"] = self._safe_get(row, ["总现金流", "zongxianjinliu", "total_cashflow"])
            net_profit = self._safe_get(row, ["净利润", "jinglirun", "net_profit"])
            if net_profit and net_profit != 0:
                analysis["cf_to_profit"] = round(analysis.get("operating_cf", 0) / net_profit, 2)
            else:
                analysis["cf_to_profit"] = np.nan

            # 3. 偿债能力
            analysis["total_assets"] = self._safe_get(row, ["总资产", "zongzichan", "total_assets"])
            current_liab = self._safe_get(row, ["流动负债", "liudongfuzhai", "current_liabilities"])
            long_term_liab = self._safe_get(row, ["长期负债", "changqifuzhai", "long_term_liabilities"])
            if current_liab is not None and long_term_liab is not None:
                total_liab = current_liab + long_term_liab
                analysis["total_liabilities"] = total_liab
                if analysis.get("total_assets", 0) > 0:
                    analysis["debt_ratio"] = round(total_liab / analysis["total_assets"] * 100, 2)
                else:
                    analysis["debt_ratio"] = np.nan
            else:
                analysis["debt_ratio"] = np.nan

            # 4. 成长能力
            analysis["revenue"] = self._safe_get(row, ["主营收入", "zhuyingshouru", "revenue"])
            analysis["operating_profit"] = self._safe_get(row, ["营业利润", "yingyelirun", "operating_profit"])
            analysis["total_profit"] = self._safe_get(row, ["利润总和", "lirunzonghe", "total_profit"])

            # 5. 股东结构（筹码集中度）
            analysis["shareholder_count"] = self._safe_get(row, ["股东人数", "gudongrenshu", "shareholder_count"])
            analysis["total_equity"] = self._safe_get(row, ["净资产", "jingzichan", "total_equity"])
            analysis["float_cap"] = self._safe_get(row, ["流通股本", "liutongguben", "float_cap"])
            analysis["total_cap"] = self._safe_get(row, ["总股本", "zongguben", "total_cap"])

            # 6. 风险预警
            risks = []
            if analysis.get("debt_ratio", 0) > self.config["max_debt_ratio"]:
                risks.append("资产负债率过高")
            if analysis.get("cf_to_profit", 1) < self.config["min_cashflow_ratio"] and analysis.get("cf_to_profit", 1) > 0:
                risks.append("现金流质量差")
            if analysis.get("operating_cf", 0) < 0:
                risks.append("经营现金流为负")
            if analysis.get("shareholder_count", 0) > 100000:
                risks.append("股东人数过多，筹码分散")
            analysis["risks"] = risks

            # 7. 综合评分（1-10分）
            score = 5
            # ROE
            roe = analysis.get("roe", 0)
            if pd.notna(roe):
                if roe > 20:
                    score += 2
                elif roe > 15:
                    score += 1.5
                elif roe > 10:
                    score += 1
                elif roe < 5:
                    score -= 1
                elif roe < 0:
                    score -= 2

            # 现金流
            cf_ratio = analysis.get("cf_to_profit", 1)
            if pd.notna(cf_ratio):
                if cf_ratio > 1:
                    score += 1
                elif cf_ratio < 0.5:
                    score -= 1

            # 偿债
            debt = analysis.get("debt_ratio", 50)
            if pd.notna(debt):
                if debt < 40:
                    score += 1
                elif debt > 70:
                    score -= 1

            # 毛利率
            gm = analysis.get("gross_margin", 0)
            if pd.notna(gm):
                if gm > 50:
                    score += 1
                elif gm < 10:
                    score -= 0.5

            analysis["score"] = min(10, max(1, round(score, 1)))
            analysis["grade"] = (
                "优秀" if analysis["score"] >= 8 else
                "良好" if analysis["score"] >= 6 else
                "一般" if analysis["score"] >= 4 else
                "较差"
            )

            stock_analysis.append(analysis)

        if not stock_analysis:
            return AnalysisResult(self.MODULE_NAME, {}, "无法获取财务数据", [])

        # 汇总统计
        data["stock_analysis"] = stock_analysis
        scores = [s["score"] for s in stock_analysis]
        data["avg_score"] = round(np.mean(scores), 2)
        data["max_score"] = max(scores)
        data["min_score"] = min(scores)

        # 风险统计
        risk_count = sum(len(s["risks"]) for s in stock_analysis)
        data["total_risks"] = risk_count
        data["high_risk_count"] = sum(1 for s in stock_analysis if s["score"] <= 3)

        # 信号生成
        if data["high_risk_count"] > 0:
            signals.append(f"{data['high_risk_count']}只股财务评分≤3，存在基本面风险")
        if data["avg_score"] >= 8:
            signals.append(f"观察清单财务质量优秀，平均评分{data['avg_score']:.1f}分")
        elif data["avg_score"] <= 4:
            signals.append(f"观察清单财务质量堪忧，平均评分{data['avg_score']:.1f}分")

        # 最优/最差
        best = max(stock_analysis, key=lambda x: x["score"])
        worst = min(stock_analysis, key=lambda x: x["score"])

        summary = (
            f"财务质量平均{data['avg_score']:.1f}分"
            f"(最高{best['code']}:{best['score']}分/最低{worst['code']}:{worst['score']}分)，"
            f"{data['high_risk_count']}只高风险"
        )

        # 表格
        display_cols = ["code", "score", "grade", "roe", "debt_ratio", "cf_to_profit", "gross_margin", "risks"]
        available_cols = [c for c in display_cols if c in stock_analysis[0]]
        tables = {
            "财务评分排名": pd.DataFrame(stock_analysis)[available_cols].sort_values("score", ascending=False),
        }

        return AnalysisResult(self.MODULE_NAME, data, summary, signals, tables)
