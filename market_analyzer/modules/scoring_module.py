# -*- coding: utf-8 -*-
"""综合评分模块"""
import pandas as pd
import numpy as np
from typing import Dict, Any, Optional
from ..core.base_module import BaseAnalysisModule, AnalysisResult


class ScoringModule(BaseAnalysisModule):
    """综合评分模型：多因子打分 -100 ~ +100

    评分维度：
    - 涨跌幅 (权重40%)
    - 相对强度 (权重20%)
    - 价格位置 (权重30%)
    - 换手率 (权重10%)
    - 成交额 (权重10%)
    - K线形态 (权重5%)
    """
    MODULE_NAME = "scoring"
    MODULE_DESC = "综合评分模型"
    VERSION = "1.0.0"

    DEFAULT_CONFIG = {
        "top_n": 50,
    }

    def _score_stock(self, row, market_avg: float, amount_median: float) -> float:
        """单股综合评分 -100 ~ +100"""
        score = 0
        # 涨跌幅 (±40分)
        score += min(max(row['涨跌幅'] * 4, -40), 40)
        # 相对强度 (±20分)
        rs = row['涨跌幅'] - market_avg
        score += min(max(rs * 2, -20), 20)
        # 价格位置 (±30分)
        if "price_position" in row and not pd.isna(row["price_position"]):
            score += (row["price_position"] - 0.5) * 30
        # 换手率 (±10分)
        to = row.get("换手率", 0)
        if 3 < to < 15:
            score += 10
        elif to > 30:
            score -= 10
        # 成交额 (±10分)
        if row.get("成交额(亿)", 0) > amount_median:
            score += 10
        # K线形态 (±5分)
        pattern = row.get("kline_pattern", "常态")
        if pattern == "大阳线":
            score += 5
        elif pattern == "大阴线":
            score -= 5
        elif pattern == "锤子线":
            score += 5

        return max(-100, min(100, score))

    def analyze(self, df: pd.DataFrame, context: Optional[Dict[str, Any]] = None) -> AnalysisResult:
        stock_df = self.pre_process(df)
        data = {}
        signals = []

        if len(stock_df) == 0:
            return AnalysisResult(self.MODULE_NAME, {}, "无股票数据", [])

        s = stock_df.copy()
        cfg = self.config

        market_avg = s['涨跌幅'].mean()
        amount_median = s['成交额(亿)'].median() if '成交额(亿)' in s.columns else 0

        # 计算价格位置
        if '最高价' in s.columns and '最低价' in s.columns and '现价' in s.columns:
            s["price_position"] = np.where(
                s['最高价'] == s['最低价'], 0.5,
                (s['现价'] - s['最低价']) / (s['最高价'] - s['最低价'])
            )
        else:
            s["price_position"] = 0.5

        # K线形态（简化）
        def simple_pattern(row):
            if row['最高价'] == row['最低价']:
                return "一字线"
            body = abs(row['现价'] - row['开盘价']) if '开盘价' in row else 0
            range_ = row['最高价'] - row['最低价']
            if range_ == 0:
                return "一字线"
            body_ratio = body / range_
            if body_ratio > 0.6:
                return "大阳线" if row['现价'] > row.get("开盘价", row['现价']) else "大阴线"
            return "常态"

        if 'K线形态' not in s.columns:
            s['K线形态'] = s.apply(simple_pattern, axis=1)

        # 计算综合评分
        s['综合评分'] = s.apply(lambda r: self._score_stock(r, market_avg, amount_median), axis=1)

        # 1. 评分分布
        score_bins = [-100, -50, -20, 0, 20, 50, 100]
        score_labels = ["极差<-50", "较差-50~-20", "偏弱-20~0", "偏强0~20", "较好20~50", "极好>50"]
        s['评分分层'] = pd.cut(s['综合评分'], bins=score_bins, labels=score_labels, include_lowest=True)
        score_dist = s.groupby("评分分层", observed=False).agg({
            "名称": "count",
            "涨跌幅": "mean"
        }).rename(columns={"名称": "count"})
        data["score_distribution"] = score_dist.to_dict("index")

        # 2. 最佳/最差
        best = s.nlargest(cfg["top_n"], "综合评分")
        worst = s.nsmallest(cfg["top_n"], "综合评分")

        data["best_top10"] = best.head(10)[['名称', '代码', '涨跌幅', '综合评分', '板块']].to_dict("records")
        data["worst_top10"] = worst.head(10)[['名称', '代码', '涨跌幅', '综合评分', '板块']].to_dict("records")
        data["avg_score"] = round(s['综合评分'].mean(), 1)
        data["median_score"] = round(s['综合评分'].median(), 1)

        # 3. 板块评分
        if '板块' in s.columns:
            board_score = s.groupby("板块", observed=False)['综合评分'].mean().round(1).to_dict()
            data["board_score"] = board_score

        # 4. 市值评分
        if '市值档' in s.columns:
            cap_score = s.groupby("市值档", observed=False)['综合评分'].mean().round(1).to_dict()
            data["cap_score"] = cap_score

        # 信号
        if data["avg_score"] < -20:
            signals.append(f"全市场平均评分{data['avg_score']:.1f}分，系统性弱势")
        if data["avg_score"] > 20:
            signals.append(f"全市场平均评分{data['avg_score']:.1f}分，系统性强势")

        excellent = len(s[s['综合评分'] > 50])
        terrible = len(s[s['综合评分'] < -50])
        if excellent > terrible * 3:
            signals.append(f"极好评分个股{excellent}只远超极差{terrible}只，多头主导")
        elif terrible > excellent * 3:
            signals.append(f"极差评分个股{terrible}只远超极好{excellent}只，空头主导")

        summary = f"平均评分{data['avg_score']:.1f}分，最佳{best['综合评分'].iloc[0]:.1f}分，最差{worst['综合评分'].iloc[0]:.1f}分"

        tables = {
            "评分TOP10": best[['名称', '代码', '涨跌幅', '综合评分']].head(10),
            "评分BOTTOM10": worst[['名称', '代码', '涨跌幅', '综合评分']].head(10)
        }

        return AnalysisResult(self.MODULE_NAME, data, summary, signals, tables)
