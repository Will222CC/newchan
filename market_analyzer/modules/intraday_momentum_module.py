# -*- coding: utf-8 -*-
"""日内动能分析模块 - 基于OHLC挖掘日内趋势与转折"""
import pandas as pd
import numpy as np
from typing import Dict, Any, Optional
from ..core.base_module import BaseAnalysisModule, AnalysisResult


class IntradayMomentumModule(BaseAnalysisModule):
    """日内动能：开盘动能、实体效率、尾盘方向、趋势强度

    可用字段：open, high, low, price, close_yesterday
    核心逻辑：
    - 开盘动能 = (开盘-昨收)/昨收 → 判断隔夜情绪
    - 实体效率 = |实体|/振幅 → 判断趋势纯度
    - 尾盘方向 = 收在高位/低位/中位 → 判断收盘前多空力量
    - 趋势强度 = (收盘-开盘)/振幅 → 判断日内趋势延续性
    """
    MODULE_NAME = "intraday_momentum"
    MODULE_DESC = "日内动能与趋势分析"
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

        # 需要OHLC完整数据
        required = ['开盘价', '最高价', '最低价', '现价', "昨收"]
        if not all(c in s.columns for c in required):
            return AnalysisResult(self.MODULE_NAME, {}, "缺少OHLC数据", [])

        # 1. 开盘动能
        s['开盘动能'] = (s['开盘价'] - s["昨收"]) / s["昨收"] * 100
        data["open_momentum_mean"] = round(s['开盘动能'].mean(), 2)
        data["open_momentum_median"] = round(s['开盘动能'].median(), 2)

        # 2. 实体与振幅
        s["body"] = s['现价'] - s['开盘价']
        s['实体幅度'] = s["body"] / s["昨收"] * 100
        s["range_"] = s['最高价'] - s['最低价']
        s['振幅'] = s["range_"] / s["昨收"] * 100

        # 实体效率 = |实体| / 振幅 (越接近1说明趋势越纯粹)
        s['实体效率'] = np.where(
            s["range_"] == 0, 0,
            abs(s["body"]) / s["range_"]
        )
        data["avg_body_efficiency"] = round(s['实体效率'].mean(), 2)

        # 3. 趋势强度 = (收盘-开盘)/振幅 (正向=多头趋势，负向=空头趋势)
        s['趋势强度'] = np.where(
            s["range_"] == 0, 0,
            s["body"] / s["range_"]
        )
        data["avg_trend_strength"] = round(s['趋势强度'].mean(), 2)

        # 4. 尾盘方向（收在日内什么位置）
        s['收盘位置'] = np.where(
            s["range_"] == 0, 0.5,
            (s['现价'] - s['最低价']) / s["range_"]
        )
        data["close_position_mean"] = round(s['收盘位置'].mean(), 2)

        # 尾盘拉升（收盘位置>0.8且实体为正）
        late_rally = s[(s['收盘位置'] > 0.8) & (s["body"] > 0)]
        # 尾盘砸盘（收盘位置<0.2且实体为负）
        late_dump = s[(s['收盘位置'] < 0.2) & (s["body"] < 0)]
        data["late_rally_count"] = len(late_rally)
        data["late_dump_count"] = len(late_dump)

        # 5. 开盘跳空回补率
        gap_up = s[s['开盘动能'] > 1]
        gap_down = s[s['开盘动能'] < -1]

        if len(gap_up) > 0:
            gap_up = gap_up.copy()
            gap_up["回落幅度"] = s.loc[gap_up.index, '涨跌幅'] - gap_up['开盘动能']
            data["gap_up_fade_rate"] = round((gap_up['回落幅度'] < 0).sum() / len(gap_up) * 100, 1)
            data["gap_up_strong"] = gap_up[gap_up['回落幅度'] > 1].nlargest(10, "回落幅度")[['名称', '代码', '开盘动能', '涨跌幅', '回落幅度']].to_dict("records")

        if len(gap_down) > 0:
            gap_down = gap_down.copy()
            gap_down["修复幅度"] = s.loc[gap_down.index, '涨跌幅'] - gap_down['开盘动能']
            data["gap_down_recover_rate"] = round((gap_down['修复幅度'] > 0).sum() / len(gap_down) * 100, 1)
            data["gap_down_recover"] = gap_down[gap_down['修复幅度'] > 1].nlargest(10, "修复幅度")[['名称', '代码', '开盘动能', '涨跌幅', '修复幅度']].to_dict("records")

        # 6. 实体效率极端值
        efficient_bull = s[(s['实体效率'] > 0.8) & (s["body"] > 0)].nlargest(cfg["top_n"], "实体效率")
        efficient_bear = s[(s['实体效率'] > 0.8) & (s["body"] < 0)].nlargest(cfg["top_n"], "实体效率")

        data["efficient_bull"] = efficient_bull[['名称', '代码', '实体效率', '实体幅度', '振幅']].to_dict("records")
        data["efficient_bear"] = efficient_bear[['名称', '代码', '实体效率', '实体幅度', '振幅']].to_dict("records")

        # 7. 板块日内动能
        if '板块' in s.columns:
            board_momentum = s.groupby("板块", observed=False).agg({
                "开盘动能": "mean",
                "实体效率": "mean",
                "趋势强度": "mean",
                "收盘位置": "mean"
            }).round(2)
            data["board_momentum"] = board_momentum.to_dict("index")

        # 信号
        if data["avg_trend_strength"] > 0.3:
            signals.append(f"平均趋势强度{data['avg_trend_strength']:.2f}，日内多头趋势明确")
        elif data["avg_trend_strength"] < -0.3:
            signals.append(f"平均趋势强度{data['avg_trend_strength']:.2f}，日内空头趋势明确")

        if data["late_rally_count"] > 200:
            signals.append(f"尾盘拉升个股{data['late_rally_count']}只，资金抢筹迹象")
        if data["late_dump_count"] > 200:
            signals.append(f"尾盘砸盘个股{data['late_dump_count']}只，资金出逃迹象")

        if data.get("gap_up_fade_rate", 0) > 60:
            signals.append(f"高开低走率{data['gap_up_fade_rate']:.1f}%，追涨资金被套")
        if data.get("gap_down_recover_rate", 0) > 60:
            signals.append(f"低开高走率{data['gap_down_recover_rate']:.1f}%，承接力量强劲")

        summary = f"动能：开盘{data['open_momentum_mean']:+.2f}%，实体效率{data['avg_body_efficiency']:.2f}，尾盘拉升{data['late_rally_count']}只"

        tables = {
            "尾盘拉升": late_rally[['名称', '代码', '涨跌幅', '收盘位置']].head(10) if len(late_rally) > 0 else pd.DataFrame(),
            "尾盘砸盘": late_dump[['名称', '代码', '涨跌幅', '收盘位置']].head(10) if len(late_dump) > 0 else pd.DataFrame(),
            "趋势最强": efficient_bull[['名称', '代码', '实体幅度', '振幅']].head(10) if len(efficient_bull) > 0 else pd.DataFrame()
        }

        return AnalysisResult(self.MODULE_NAME, data, summary, signals, tables)
