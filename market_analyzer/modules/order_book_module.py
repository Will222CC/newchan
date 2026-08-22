# -*- coding: utf-8 -*-
"""盘口微观结构分析模块 - 基于当前快照的内外盘、量比数据"""
import pandas as pd
import numpy as np
from typing import Dict, Any, Optional
from ..core.base_module import BaseAnalysisModule, AnalysisResult


class OrderBookModule(BaseAnalysisModule):
    """盘口微观结构：内外盘力量、量比异动、大单博弈痕迹

    可用字段：bid_volume(外盘), ask_volume(内盘), volume_ratio(量比)
    """
    MODULE_NAME = "order_book"
    MODULE_DESC = "盘口微观结构分析"
    VERSION = "1.0.0"

    DEFAULT_CONFIG = {
        "volume_ratio_threshold": 3.0,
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

        # 1. 内外盘力量比
        if '外盘' in s.columns and '内盘' in s.columns:
            valid = s[(s['外盘'] > 0) | (s['内盘'] > 0)]
            if len(valid) > 0:
                total_bid = valid['外盘'].sum()
                total_ask = valid['内盘'].sum()
                data["bid_ask_ratio"] = round(total_bid / total_ask, 2) if total_ask > 0 else None
                data["total_bid_wan"] = round(total_bid / 10000, 2)  # 万手
                data["total_ask_wan"] = round(total_ask / 10000, 2)

                # 内外盘分层
                s["bid_ask_ratio_indiv"] = np.where(
                    s['内盘'] > 0,
                    s['外盘'] / s['内盘'],
                    np.nan
                )
                # 外盘主导（主动买入多）
                bid_dominant = s[s["bid_ask_ratio_indiv"] > 2]
                # 内盘主导（主动卖出多）
                ask_dominant = s[s["bid_ask_ratio_indiv"] < 0.5]
                data["bid_dominant_count"] = len(bid_dominant)
                data["ask_dominant_count"] = len(ask_dominant)
                data["bid_dominant_avg_change"] = round(bid_dominant['涨跌幅'].mean(), 2) if len(bid_dominant) > 0 else 0
                data["ask_dominant_avg_change"] = round(ask_dominant['涨跌幅'].mean(), 2) if len(ask_dominant) > 0 else 0

        # 2. 量比异动分析
        if '量比' in s.columns:
            vr = s['量比']
            data["volume_ratio_mean"] = round(vr.mean(), 2)
            data["volume_ratio_median"] = round(vr.median(), 2)

            # 量比分层
            s['量比分层'] = pd.cut(
                vr,
                bins=[0, 0.5, 1, 2, 3, 5, 10, float('inf')],
                labels=["极度缩量<0.5", "缩量0.5-1", "正常1-2", "放量2-3", "显著放量3-5", "巨量5-10", "天量>10"],
                include_lowest=True
            )
            vr_dist = s.groupby("量比分层", observed=False).agg({
                "名称": "count",
                "涨跌幅": "mean",
                "成交额(亿)": "sum"
            }).rename(columns={"名称": "count"})
            data["volume_ratio_distribution"] = vr_dist.to_dict("index")

            # 量比异动TOP
            vr_extreme = s[s['量比'] > cfg["volume_ratio_threshold"]].nlargest(cfg["top_n"], "量比")
            data["volume_ratio_top"] = vr_extreme[['名称', '代码', '量比', '涨跌幅', '成交额(亿)', '换手率']].to_dict("records")

            # 缩量异动（量比<0.5但涨跌幅大）
            dry_vol = s[(s['量比'] < 0.5) & (abs(s['涨跌幅']) > 3)]
            data["dry_volume_anomaly"] = dry_vol[['名称', '代码', '量比', '涨跌幅', '换手率']].to_dict("records")

        # 3. 量价配合度
        s['量价配合度'] = s['涨跌幅'] * np.log1p(s.get("量比", 1))
        vp_strong = s.nlargest(10, "量价配合度")
        vp_weak = s.nsmallest(10, "量价配合度")
        data["volume_price_strong"] = vp_strong[['名称', '代码', '涨跌幅', '量比', '量价配合度']].to_dict("records")
        data["volume_price_weak"] = vp_weak[['名称', '代码', '涨跌幅', '量比', '量价配合度']].to_dict("records")

        # 4. 板块内外盘对比
        if '板块' in s.columns and "bid_ask_ratio_indiv" in s.columns:
            board_ba = s.groupby("板块", observed=False).agg({
                "bid_ask_ratio_indiv": "mean",
                "涨跌幅": "mean",
                "量比": "mean"
            }).round(2)
            data["board_bid_ask"] = board_ba.to_dict("index")

        # 信号
        if data.get("bid_ask_ratio") is not None:
            if data["bid_ask_ratio"] > 1.5:
                signals.append(f"外盘/内盘比{data['bid_ask_ratio']:.2f}，主动买入力量占优")
            elif data["bid_ask_ratio"] < 0.7:
                signals.append(f"外盘/内盘比{data['bid_ask_ratio']:.2f}，主动卖出力量占优")

        if "volume_ratio_distribution" in data:
            huge_vol = data["volume_ratio_distribution"].get("天量>10", {}).get("count", 0)
            if huge_vol > 50:
                signals.append(f"天量(量比>10)个股达{huge_vol}只，资金博弈极端激烈")

        dry_count = len(data.get("dry_volume_anomaly", []))
        if dry_count > 20:
            signals.append(f"缩量异动个股{dry_count}只，筹码锁定或流动性枯竭")

        summary = f"盘口：外盘/内盘={data.get('bid_ask_ratio','N/A')}，量比均值{data.get('volume_ratio_mean','N/A')}，放量{data.get('bid_dominant_count',0)}只"

        tables = {
            "量比异动TOP": vr_extreme[['名称', '代码', '量比', '涨跌幅']].head(10) if '量比' in s.columns else pd.DataFrame(),
            "缩量异动": dry_vol[['名称', '代码', '量比', '涨跌幅']].head(10) if "dry_vol" in dir() else pd.DataFrame()
        }

        return AnalysisResult(self.MODULE_NAME, data, summary, signals, tables)
