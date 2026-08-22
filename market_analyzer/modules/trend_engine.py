# -*- coding: utf-8 -*-
"""趋势引擎模块 - 基于历史K线的技术分析

利用 DataProvider 四层数据获取策略中的 L4 pytdx 历史K线数据，
提供均线排列、MACD、支撑压力、趋势评分等多维度技术分析。

版本：1.0.0
"""
import pandas as pd
import numpy as np
from typing import Dict, Any, Optional, List
from ..core.base_module import BaseAnalysisModule, AnalysisResult


class TrendEngineModule(BaseAnalysisModule):
    """趋势引擎：基于历史K线的多维度技术分析

    输入：历史日K线（通过 DataProvider.get_kline() 获取）
    输出：
      - 均线系统（5/10/20/60/120/250日）
      - MACD（DIF/DEA/柱状图）
      - 趋势评分（1-10分）
      - 支撑压力位
      - 量价背离检测
    """
    MODULE_NAME = "trend_engine"
    MODULE_DESC = "趋势引擎（历史K线技术分析）"
    VERSION = "1.0.0"

    DEFAULT_CONFIG = {
        "kline_period": "day",
        "kline_num": 250,
        "ma_periods": [5, 10, 20, 60, 120, 250],
        "trend_score_threshold": 7,
    }

    def _get_kline(self, code: str) -> pd.DataFrame:
        """通过 DataProvider 获取历史K线"""
        try:
            import sys
            sys.path.insert(0, '/mnt/agents/output')
            from market_analyzer.data.data_provider import DataProvider
            provider = DataProvider(enable_online=False, enable_pytdx=True)
            df = provider.get_kline(code, period=self.config["kline_period"], num=self.config["kline_num"])
            return df
        except Exception as e:
            print(f"[TrendEngine] 获取K线失败 {code}: {e}")
            return pd.DataFrame()

    def _calc_ma(self, df: pd.DataFrame) -> pd.DataFrame:
        """计算均线系统"""
        for period in self.config["ma_periods"]:
            if len(df) >= period:
                df[f"ma{period}"] = df["close"].rolling(window=period).mean().round(2)
        return df

    def _calc_macd(self, df: pd.DataFrame, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
        """计算MACD"""
        ema_fast = df["close"].ewm(span=fast, adjust=False).mean()
        ema_slow = df["close"].ewm(span=slow, adjust=False).mean()
        df["macd_dif"] = (ema_fast - ema_slow).round(2)
        df["macd_dea"] = df["macd_dif"].ewm(span=signal, adjust=False).mean().round(2)
        df["macd_bar"] = (2 * (df["macd_dif"] - df["macd_dea"])).round(2)
        return df

    def _calc_bollinger(self, df: pd.DataFrame, period: int = 20, std: int = 2) -> pd.DataFrame:
        """计算布林带"""
        if len(df) >= period:
            df["boll_mid"] = df["close"].rolling(window=period).mean().round(2)
            df["boll_std"] = df["close"].rolling(window=period).std().round(2)
            df["boll_up"] = (df["boll_mid"] + std * df["boll_std"]).round(2)
            df["boll_down"] = (df["boll_mid"] - std * df["boll_std"]).round(2)
        return df

    def _calc_kdj(self, df: pd.DataFrame, n: int = 9, m1: int = 3, m2: int = 3) -> pd.DataFrame:
        """计算KDJ"""
        if len(df) < n:
            return df
        low_list = df["low"].rolling(window=n, min_periods=n).min()
        high_list = df["high"].rolling(window=n, min_periods=n).max()
        rsv = (df["close"] - low_list) / (high_list - low_list) * 100
        df["kdj_k"] = rsv.ewm(alpha=1/m1, adjust=False).mean().round(2)
        df["kdj_d"] = df["kdj_k"].ewm(alpha=1/m2, adjust=False).mean().round(2)
        df["kdj_j"] = (3 * df["kdj_k"] - 2 * df["kdj_d"]).round(2)
        return df

    def _detect_divergence(self, df: pd.DataFrame) -> Dict[str, Any]:
        """检测量价背离"""
        if len(df) < 20:
            return {}

        # 价涨量缩
        recent = df.tail(10)
        price_up = recent["close"].iloc[-1] > recent["close"].iloc[0]
        vol_shrink = recent["volume"].mean() < df["volume"].tail(30).head(20).mean()

        # 价跌量增
        price_down = recent["close"].iloc[-1] < recent["close"].iloc[0]
        vol_expand = recent["volume"].mean() > df["volume"].tail(30).head(20).mean()

        return {
            "price_up_volume_shrink": price_up and vol_shrink,
            "price_down_volume_expand": price_down and vol_expand,
            "recent_price_change": round((recent["close"].iloc[-1] / recent["close"].iloc[0] - 1) * 100, 2),
            "recent_volume_ratio": round(recent["volume"].mean() / df["volume"].tail(30).head(20).mean(), 2) if df["volume"].tail(30).head(20).mean() > 0 else 1,
        }

    def _calc_support_pressure(self, df: pd.DataFrame) -> Dict[str, float]:
        """计算支撑压力位"""
        if len(df) < 20:
            return {}

        recent = df.tail(60)
        return {
            "support_1": round(recent["low"].min(), 2),
            "support_2": round(recent["low"].quantile(0.1), 2),
            "pressure_1": round(recent["high"].max(), 2),
            "pressure_2": round(recent["high"].quantile(0.9), 2),
            "current": round(df["close"].iloc[-1], 2),
            "distance_to_support_pct": round((df["close"].iloc[-1] / recent["low"].min() - 1) * 100, 2),
            "distance_to_pressure_pct": round((recent["high"].max() / df["close"].iloc[-1] - 1) * 100, 2),
        }

    def _trend_score(self, df: pd.DataFrame) -> Dict[str, Any]:
        """趋势评分（1-10分）"""
        score = 5
        reasons = []

        if len(df) < 60:
            return {"score": score, "reasons": ["数据不足"], "trend": "未知"}

        latest = df.iloc[-1]

        # 1. 均线排列（多头排列+2，空头排列-2）
        ma_cols = [c for c in df.columns if c.startswith("ma") and c[2:].isdigit()]
        if len(ma_cols) >= 3:
            ma_values = [latest.get(c, 0) for c in sorted(ma_cols, key=lambda x: int(x.replace("ma", "")))]
            if all(ma_values[i] <= ma_values[i+1] for i in range(len(ma_values)-1)):
                score += 2
                reasons.append("均线多头排列")
            elif all(ma_values[i] >= ma_values[i+1] for i in range(len(ma_values)-1)):
                score -= 2
                reasons.append("均线空头排列")

        # 2. MACD（金叉+1，死叉-1）
        if "macd_dif" in latest and "macd_dea" in latest:
            if latest["macd_dif"] > latest["macd_dea"]:
                score += 1
                reasons.append("MACD金叉区域")
            else:
                score -= 1
                reasons.append("MACD死叉区域")

        # 3. 股价在布林带上轨/下轨
        if "boll_up" in latest and "boll_down" in latest:
            if latest["close"] > latest["boll_up"]:
                score -= 1
                reasons.append("股价突破布林上轨，超买")
            elif latest["close"] < latest["boll_down"]:
                score += 1
                reasons.append("股价跌破布林下轨，超卖反弹")

        # 4. KDJ
        if "kdj_j" in latest:
            if latest["kdj_j"] > 80:
                score -= 1
                reasons.append("KDJ超买")
            elif latest["kdj_j"] < 20:
                score += 1
                reasons.append("KDJ超卖")

        # 5. 近期涨跌幅
        recent_change = (latest["close"] / df["close"].iloc[-20] - 1) * 100 if len(df) >= 20 else 0
        if recent_change > 15:
            score -= 1
            reasons.append("近20日涨幅过大")
        elif recent_change < -15:
            score += 1
            reasons.append("近20日跌幅过大，超跌")

        score = max(1, min(10, score))

        trend = "多头" if score >= 7 else ("空头" if score <= 3 else "震荡")

        return {
            "score": score,
            "reasons": reasons,
            "trend": trend,
            "recent_20d_change": round(recent_change, 2),
        }

    def analyze(self, df: pd.DataFrame, context: Optional[Dict[str, Any]] = None) -> AnalysisResult:
        """趋势引擎主分析入口

        注意：输入df为当日快照，历史K线通过 DataProvider 内部获取
        """
        data = {}
        signals = []

        if context is None:
            context = {}

        # 获取观察清单（从strategy_generator或其他模块传入）
        watchlist = context.get("watchlist", ["sh600519", "sz000001", "sz300750"])

        all_scores = []
        stock_analysis = []

        for code in watchlist[:5]:  # 限制前5只，避免请求过多
            kline = self._get_kline(code)
            if kline.empty or len(kline) < 20:
                continue

            # 计算技术指标
            kline = self._calc_ma(kline)
            kline = self._calc_macd(kline)
            kline = self._calc_bollinger(kline)
            kline = self._calc_kdj(kline)

            # 最新数据
            latest = kline.iloc[-1]

            # 趋势评分
            trend = self._trend_score(kline)
            all_scores.append(trend["score"])

            # 支撑压力
            sp = self._calc_support_pressure(kline)

            # 量价背离
            div = self._detect_divergence(kline)

            stock_analysis.append({
                "code": code,
                "trend_score": trend["score"],
                "trend": trend["trend"],
                "reasons": trend["reasons"],
                "recent_20d_change": trend["recent_20d_change"],
                "macd_dif": latest.get("macd_dif"),
                "macd_dea": latest.get("macd_dea"),
                "macd_bar": latest.get("macd_bar"),
                "kdj_k": latest.get("kdj_k"),
                "kdj_d": latest.get("kdj_d"),
                "kdj_j": latest.get("kdj_j"),
                "boll_position": "上轨" if latest.get("close", 0) > latest.get("boll_up", float('inf')) else (
                    "下轨" if latest.get("close", 0) < latest.get("boll_down", 0) else "中轨"
                ),
                "support": sp.get("support_1"),
                "pressure": sp.get("pressure_1"),
                "distance_to_support_pct": sp.get("distance_to_support_pct"),
                "distance_to_pressure_pct": sp.get("distance_to_pressure_pct"),
                "price_up_vol_shrink": div.get("price_up_volume_shrink", False),
                "price_down_vol_expand": div.get("price_down_volume_expand", False),
            })

        if not stock_analysis:
            return AnalysisResult(self.MODULE_NAME, {}, "无法获取历史K线数据", [])

        # 汇总统计
        data["stock_analysis"] = stock_analysis
        data["avg_trend_score"] = round(np.mean(all_scores), 2)
        data["max_trend_score"] = max(all_scores)
        data["min_trend_score"] = min(all_scores)

        # 多头/空头/震荡统计
        trends = [s["trend"] for s in stock_analysis]
        data["bull_count"] = trends.count("多头")
        data["bear_count"] = trends.count("空头")
        data["neutral_count"] = trends.count("震荡")

        # 量价背离统计
        data["divergence_up"] = sum(1 for s in stock_analysis if s["price_up_vol_shrink"])
        data["divergence_down"] = sum(1 for s in stock_analysis if s["price_down_vol_expand"])

        # 信号生成
        if data["avg_trend_score"] >= self.config["trend_score_threshold"]:
            signals.append(f"观察清单平均趋势评分{data['avg_trend_score']:.1f}分，整体偏多")
        elif data["avg_trend_score"] <= 4:
            signals.append(f"观察清单平均趋势评分{data['avg_trend_score']:.1f}分，整体偏空")

        if data["divergence_up"] > 0:
            signals.append(f"{data['divergence_up']}只股出现价涨量缩背离，警惕回调")
        if data["divergence_down"] > 0:
            signals.append(f"{data['divergence_down']}只股出现价跌量增，恐慌盘涌出")

        # 最强/最弱
        strongest = max(stock_analysis, key=lambda x: x["trend_score"])
        weakest = min(stock_analysis, key=lambda x: x["trend_score"])

        summary = (f"趋势：平均评分{data['avg_trend_score']:.1f}分，"
                   f"多头{data['bull_count']}只/空头{data['bear_count']}只/震荡{data['neutral_count']}只，"
                   f"最强{strongest['code']}({strongest['trend_score']}分)，"
                   f"最弱{weakest['code']}({weakest['trend_score']}分)")

        tables = {
            "趋势评分排名": pd.DataFrame(stock_analysis)[["code", "trend_score", "trend", "recent_20d_change", "support", "pressure"]].sort_values("trend_score", ascending=False),
            "MACD状态": pd.DataFrame(stock_analysis)[["code", "macd_dif", "macd_dea", "macd_bar", "kdj_j"]],
        }

        return AnalysisResult(self.MODULE_NAME, data, summary, signals, tables)
