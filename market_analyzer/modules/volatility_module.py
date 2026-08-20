# -*- coding: utf-8 -*-
"""波动率与价格位置分析模块"""
import pandas as pd
import numpy as np
from typing import Dict, Any, Optional
from ..core.base_module import BaseAnalysisModule, AnalysisResult


class VolatilityModule(BaseAnalysisModule):
    """波动率分析：振幅分布、开盘缺口、日内价格位置、极端波动检测"""
    MODULE_NAME = "volatility"
    MODULE_DESC = "波动率与价格位置分析"
    VERSION = "1.0.0"

    DEFAULT_CONFIG = {
        "amp_bins": [0, 3, 5, 8, 12, float('inf')],
        "amp_labels": ["低波动<3%", "温和3-5%", "正常5-8%", "高波动8-12%", "极端>12%"],
        "gap_bins": [-float('inf'), -3, -1, 1, 3, float('inf')],
        "gap_labels": ["大幅低开<-3%", "低开-3~-1%", "平开±1%", "高开1-3%", "大幅高开>3%"],
    }

    def analyze(self, df: pd.DataFrame, context: Optional[Dict[str, Any]] = None) -> AnalysisResult:
        stock_df = self.pre_process(df)
        data = {}
        signals = []

        if len(stock_df) == 0:
            return AnalysisResult(self.MODULE_NAME, {}, "无股票数据", [])

        cfg = self.config
        s = stock_df.copy()

        # 计算日内振幅
        if '最高价' in s.columns and '最低价' in s.columns and "昨收" in s.columns:
            s["amplitude_calc"] = (s['最高价'] - s['最低价']) / s["昨收"] * 100
        else:
            s["amplitude_calc"] = s.get("振幅", 0)

        # 1. 振幅分布
        s['振幅分层'] = pd.cut(
            s["amplitude_calc"],
            bins=cfg["amp_bins"],
            labels=cfg["amp_labels"],
            include_lowest=True
        )
        amp_dist = s.groupby("振幅分层", observed=False).agg({
            "名称": "count",
            "涨跌幅": "mean",
            "成交额(亿)": "sum"
        }).rename(columns={"名称": "count"})
        data["amplitude_distribution"] = amp_dist.to_dict("index")

        # 2. 开盘缺口
        if '开盘价' in s.columns and "昨收" in s.columns:
            s['缺口幅度'] = (s['开盘价'] - s["昨收"]) / s["昨收"] * 100
        else:
            s['缺口幅度'] = 0

        s['缺口类型'] = pd.cut(
            s['缺口幅度'],
            bins=cfg["gap_bins"],
            labels=cfg["gap_labels"],
            include_lowest=True
        )
        gap_dist = s.groupby("缺口类型", observed=False).agg({
            "名称": "count",
            "涨跌幅": "mean"
        }).rename(columns={"名称": "count"})
        data["gap_distribution"] = gap_dist.to_dict("index")

        # 3. 日内价格位置
        if '最高价' in s.columns and '最低价' in s.columns and '现价' in s.columns:
            s["price_position"] = np.where(
                s['最高价'] == s['最低价'], 0.5,
                (s['现价'] - s['最低价']) / (s['最高价'] - s['最低价'])
            )
        else:
            s["price_position"] = 0.5

        pos_bins = [0, 0.1, 0.3, 0.5, 0.7, 0.9, 1.0]
        pos_labels = ["日内最低", "低位", "中低位", "中高位", "高位", "日内最高"]
        s['价格位置'] = pd.cut(s["price_position"], bins=pos_bins, labels=pos_labels, include_lowest=True)
        pos_dist = s.groupby("价格位置", observed=False).agg({
            "名称": "count",
            "涨跌幅": "mean"
        }).rename(columns={"名称": "count"})
        data["price_position_distribution"] = pos_dist.to_dict("index")

        # 4. 关键统计
        data["lowest_close_ratio"] = round((s["price_position"] < 0.1).sum() / len(s) * 100, 1)
        data["highest_close_ratio"] = round((s["price_position"] > 0.9).sum() / len(s) * 100, 1)
        data["avg_amplitude"] = round(s["amplitude_calc"].mean(), 2)
        data["std_amplitude"] = round(s["amplitude_calc"].std(), 2)

        # 5. 缺口修复率
        gap_down = s[s['缺口幅度'] < -3]
        gap_up = s[s['缺口幅度'] > 3]
        data["gap_down_count"] = len(gap_down)
        data["gap_down_recovery"] = round((gap_down['涨跌幅'] - gap_down['缺口幅度']).mean(), 2) if len(gap_down) > 0 else 0
        data["gap_up_count"] = len(gap_up)
        data["gap_up_after"] = round(gap_up['涨跌幅'].mean(), 2) if len(gap_up) > 0 else 0

        # 信号
        extreme_amp = (s["amplitude_calc"] > 12).sum()
        if extreme_amp > 100:
            signals.append(f"极端波动(>12%)个股达{extreme_amp}只，市场处于高波动状态")

        if data["gap_down_count"] > 200:
            signals.append(f"大幅低开个股{data['gap_down_count']}只，隔夜利空消化不充分")

        if data["lowest_close_ratio"] > 30:
            signals.append(f"{data['lowest_close_ratio']:.1f}%个股收在日内低位，抛压集中释放")

        summary = f"平均振幅{data['avg_amplitude']:.2f}%，收低位{data['lowest_close_ratio']:.1f}%、高位{data['highest_close_ratio']:.1f}%"

        tables = {
            "振幅分布": amp_dist.reset_index() if len(amp_dist) > 0 else pd.DataFrame(),
            "开盘缺口": gap_dist.reset_index() if len(gap_dist) > 0 else pd.DataFrame()
        }

        return AnalysisResult(self.MODULE_NAME, data, summary, signals, tables)
