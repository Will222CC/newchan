# -*- coding: utf-8 -*-
"""相对强度分析模块"""
import pandas as pd
import numpy as np
from typing import Dict, Any, Optional
from ..core.base_module import BaseAnalysisModule, AnalysisResult


class RelativeStrengthModule(BaseAnalysisModule):
    """相对强度分析：个股相对市场均值、板块内相对强度、市值分层相对强度"""
    MODULE_NAME = '相对强度'
    MODULE_DESC = "个股相对强度分析"
    VERSION = "1.0.0"

    DEFAULT_CONFIG = {
        "top_n": 100,
        "zscore_threshold": 2.0,
    }

    def analyze(self, df: pd.DataFrame, context: Optional[Dict[str, Any]] = None) -> AnalysisResult:
        stock_df = self.pre_process(df)
        data = {}
        signals = []

        if len(stock_df) == 0:
            return AnalysisResult(self.MODULE_NAME, {}, "无股票数据", [])

        s = stock_df.copy()
        cfg = self.config

        # 1. 市场平均涨跌幅
        market_avg = s['涨跌幅'].mean()
        data["market_avg_change"] = round(market_avg, 3)
        data["market_median_change"] = round(s['涨跌幅'].median(), 3)
        data["market_std"] = round(s['涨跌幅'].std(), 3)

        # 2. 个股相对强度
        s['相对强度'] = s['涨跌幅'] - market_avg
        s["涨跌幅Z分"] = (s['涨跌幅'] - market_avg) / s['涨跌幅'].std() if s['涨跌幅'].std() > 0 else 0

        # 3. 最强/最弱个股
        strong = s.nlargest(cfg["top_n"], "相对强度")
        weak = s.nsmallest(cfg["top_n"], "相对强度")

        data["strongest_top5"] = strong.head(5)[['名称', '代码', '涨跌幅', '相对强度', '板块']].to_dict("records")
        data["weakest_top5"] = weak.head(5)[['名称', '代码', '涨跌幅', '相对强度', '板块']].to_dict("records")

        # 4. 板块内相对强度
        if '板块' in s.columns:
            board_avg = s.groupby("板块", observed=False)['涨跌幅'].mean()
            s["板块相对强度"] = s.apply(lambda r: r['涨跌幅'] - board_avg.get(r['板块'], market_avg), axis=1)
            board_strong = s.nlargest(10, "板块相对强度")
            data["board_strong"] = board_strong[['名称', '代码', '板块', '涨跌幅', '板块相对强度']].to_dict("records")

        # 5. 市值分层相对强度
        if '市值档' in s.columns:
            cap_avg = s.groupby("市值档", observed=False)['涨跌幅'].mean()
            data["cap_relative"] = cap_avg.round(2).to_dict()

        # 6. Z-Score极端值
        extreme = s[abs(s["涨跌幅Z分"]) > cfg["zscore_threshold"]]
        data["extreme_zscore_count"] = len(extreme)
        data["extreme_positive"] = extreme[extreme["涨跌幅Z分"] > 0].nlargest(10, "涨跌幅Z分")[['名称', '代码', '涨跌幅', '涨跌幅Z分']].to_dict("records")
        data["extreme_negative"] = extreme[extreme["涨跌幅Z分"] < 0].nsmallest(10, "涨跌幅Z分")[['名称', '代码', '涨跌幅', '涨跌幅Z分']].to_dict("records")

        # 7. 成交额相对强度
        if '成交额(亿)' in s.columns:
            s["amount_zscore"] = (s['成交额(亿)'] - s['成交额(亿)'].mean()) / s['成交额(亿)'].std() if s['成交额(亿)'].std() > 0 else 0
            vol_extreme = s[s["amount_zscore"] > 2]
            data["volume_extreme"] = len(vol_extreme)

        # 信号
        if data["extreme_zscore_count"] > 100:
            signals.append(f"统计极端值(Z>{cfg['zscore_threshold']})个股达{data['extreme_zscore_count']}只，市场分化极端")

        large_small_spread = 0
        if "cap_relative" in data and "大盘" in data["cap_relative"] and "小盘" in data["cap_relative"]:
            large_small_spread = data["cap_relative"]["大盘"] - data["cap_relative"]["小盘"]
            if large_small_spread > 2:
                signals.append(f"大盘较小盘超额{large_small_spread:.1f}%，风格极端偏向蓝筹防御")
            elif large_small_spread < -2:
                signals.append(f"小盘较大盘超额{abs(large_small_spread):.1f}%，成长风格占优")

        summary = f"市场均值{market_avg:+.2f}%，最强相对强度{strong['相对强度'].iloc[0]:+.2f}%"

        tables = {
            "最强相对强度": strong[['名称', '代码', '涨跌幅', '相对强度']].head(10),
            "最弱相对强度": weak[['名称', '代码', '涨跌幅', '相对强度']].head(10)
        }

        return AnalysisResult(self.MODULE_NAME, data, summary, signals, tables)
