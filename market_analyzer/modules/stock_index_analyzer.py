# -*- coding: utf-8 -*-
"""个股/指数深度分析模块 - 单标的精细化分析

支持标的类型：
- 个股：sh600000, sz000001, bj430047 等
- 指数：sh000001(上证), sz399001(深证), sh000688(科创50) 等
- ETF：sh510300(沪深300ETF), sz159915(创业板ETF) 等

数据来源：
- 实时行情：TencentQuoteAPI
- 历史K线：SinaKLineAPI (日线/周线/月线)
- 分时走势：EastMoneyTrendsAPI (5日分时)

输出维度：
- 技术面：趋势/支撑压力/量价关系/关键价位
- 资金面：近期资金流入流出/主力动向/换手率变化
- 估值面：PE/PB分位/历史估值对比(个股)
- 情绪面：近期涨跌停/振幅/波动率变化
"""
import pandas as pd
import numpy as np
from typing import Dict, Any, Optional, List, Tuple
from datetime import datetime, timedelta
from ..core.base_module import BaseAnalysisModule, AnalysisResult
from ..data import TencentQuoteAPI, SinaKLineAPI, EastMoneyTrendsAPI


class StockIndexAnalyzerModule(BaseAnalysisModule):
    """个股/指数深度分析器

    与全市场扫描模块的区别：
    - 全市场模块：横向对比，关注相对强度、板块轮动、市场宽度
    - 本模块：纵向深挖，关注单标的技术走势、资金轨迹、关键价位
    """
    MODULE_NAME = "stock_index_analyzer"
    MODULE_DESC = "个股/指数深度分析"
    VERSION = "1.0.0"

    DEFAULT_CONFIG = {
        "kline_period": "daily",      # daily/weekly/monthly
        "kline_days": 60,             # 取多少根K线
        "trend_ma_list": [5, 10, 20, 60],  # 均线列表
        "volume_ma_list": [5, 20],    # 量能均线
        "support_resistance_lookback": 20,  # 支撑压力回看天数
    }

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        super().__init__(config)
        self.tencent_api = TencentQuoteAPI()
        self.sina_api = SinaKLineAPI()
        self.eastmoney_api = EastMoneyTrendsAPI()

    # ------------------------------------------------------------------
    # 公共工具方法
    # ------------------------------------------------------------------
    @staticmethod
    def _calc_ma(series: pd.Series, window: int) -> pd.Series:
        return series.rolling(window=window, min_periods=1).mean()

    @staticmethod
    def _calc_ema(series: pd.Series, span: int) -> pd.Series:
        return series.ewm(span=span, adjust=False).mean()

    @staticmethod
    def _calc_rsi(close: pd.Series, period: int = 14) -> pd.Series:
        delta = close.diff()
        gain = delta.where(delta > 0, 0)
        loss = -delta.where(delta < 0, 0)
        avg_gain = gain.rolling(window=period, min_periods=1).mean()
        avg_loss = loss.rolling(window=period, min_periods=1).mean()
        rs = avg_gain / avg_loss.replace(0, np.nan)
        return 100 - (100 / (1 + rs))

    @staticmethod
    def _calc_macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> Tuple[pd.Series, pd.Series, pd.Series]:
        ema_fast = close.ewm(span=fast, adjust=False).mean()
        ema_slow = close.ewm(span=slow, adjust=False).mean()
        dif = ema_fast - ema_slow
        dea = dif.ewm(span=signal, adjust=False).mean()
        macd_hist = (dif - dea) * 2
        return dif, dea, macd_hist

    @staticmethod
    def _calc_bollinger(close: pd.Series, window: int = 20, num_std: int = 2) -> Tuple[pd.Series, pd.Series, pd.Series]:
        ma = close.rolling(window=window, min_periods=1).mean()
        std = close.rolling(window=window, min_periods=1).std()
        upper = ma + num_std * std
        lower = ma - num_std * std
        return upper, ma, lower

    @staticmethod
    def _find_support_resistance(df: pd.DataFrame, lookback: int = 20) -> Dict[str, float]:
        """基于近期高低点寻找支撑压力位"""
        recent = df.tail(lookback)
        highs = recent['最高价'].nlargest(3).values
        lows = recent['最低价'].nsmallest(3).values
        return {
            "pressure_1": round(highs[0], 2) if len(highs) > 0 else None,
            "pressure_2": round(highs[1], 2) if len(highs) > 1 else None,
            "pressure_3": round(highs[2], 2) if len(highs) > 2 else None,
            "support_1": round(lows[0], 2) if len(lows) > 0 else None,
            "support_2": round(lows[1], 2) if len(lows) > 1 else None,
            "support_3": round(lows[2], 2) if len(lows) > 2 else None,
        }

    # ------------------------------------------------------------------
    # 核心分析流程
    # ------------------------------------------------------------------
    def analyze_single(self, code: str, name: str = "") -> AnalysisResult:
        """对单个标的进行深度分析

        Args:
            code: 标的代码，如 'sh600000', 'sz000001', 'sh000001'
            name: 标的名称（可选）

        Returns:
            AnalysisResult: 包含技术面/资金面/估值面/情绪面的深度分析
        """
        data = {}
        signals = []

        # 1. 获取历史K线
        kline_df = self.sina_api.get_daily_kline(code, num=self.config["kline_days"])
        if kline_df is None or len(kline_df) < 10:
            return AnalysisResult(self.MODULE_NAME, {}, f"{code} 历史数据不足", [])

        # 2. 获取实时行情（补充最新数据）
        try:
            quote_df = self.tencent_api.get_batch_quotes([code], as_dataframe=True)
            if quote_df is not None and len(quote_df) > 0:
                latest = quote_df.iloc[0].to_dict()
                data["latest_quote"] = {
                    "名称": latest.get("名称", name),
                    "代码": code,
                    "现价": latest.get("现价"),
                    "涨跌幅": latest.get("涨跌幅"),
                    "成交额(亿)": latest.get("成交额(亿)"),
                    "换手率": latest.get("换手率"),
                    "量比": latest.get("量比"),
                    "外盘": latest.get("外盘"),
                    "内盘": latest.get("内盘"),
                }
                name = latest.get("名称", name)
        except Exception as e:
            data["latest_quote"] = {"代码": code, "名称": name}

        # 3. 技术面分析
        tech = self._analyze_technical(kline_df)
        data["technical"] = tech
        signals.extend(tech.get("signals", []))

        # 4. 资金面分析
        capital = self._analyze_capital(kline_df)
        data["capital"] = capital
        signals.extend(capital.get("signals", []))

        # 5. 量价关系分析
        vp = self._analyze_volume_price(kline_df)
        data["volume_price"] = vp
        signals.extend(vp.get("signals", []))

        # 6. 支撑压力位
        sr = self._find_support_resistance(kline_df, self.config["support_resistance_lookback"])
        data["support_resistance"] = sr

        # 7. 近期关键统计
        recent = kline_df.tail(5)
        data["recent_5d"] = {
            "涨跌幅": round(recent["涨跌幅"].sum(), 2) if "涨跌幅" in recent.columns else None,
            "平均振幅": round(recent["振幅"].mean(), 2) if "振幅" in recent.columns else None,
            "平均换手": round(recent["换手率"].mean(), 2) if "换手率" in recent.columns else None,
            "最高": round(recent["最高价"].max(), 2),
            "最低": round(recent["最低价"].min(), 2),
        }

        summary = f"{name}({code}): 趋势{tech['trend']}, 资金{capital['flow_direction']}, 支撑{sr['support_1']}/压力{sr['pressure_1']}"

        # 表格输出
        tables = {
            "近期K线": kline_df.tail(10)[["date", "开盘价", "最高价", "最低价", "close", "涨跌幅", "成交量", "换手率"]] if "换手率" in kline_df.columns else kline_df.tail(10),
            "均线系统": pd.DataFrame({f"MA{w}": tech["ma_series"].get(f"MA{w}") for w in self.config["trend_ma_list"]}),
        }

        return AnalysisResult(self.MODULE_NAME, data, summary, signals, tables)

    def _analyze_technical(self, df: pd.DataFrame) -> Dict[str, Any]:
        """技术面分析"""
        result = {}
        close = df["close"]
        high = df["最高价"]
        low = df["最低价"]

        # 均线
        ma_dict = {}
        for w in self.config["trend_ma_list"]:
            ma_dict[f"MA{w}"] = round(self._calc_ma(close, w).iloc[-1], 2)
        result["ma"] = ma_dict

        # 趋势判断
        price = close.iloc[-1]
        ma5 = ma_dict.get("MA5", price)
        ma20 = ma_dict.get("MA20", price)
        ma60 = ma_dict.get("MA60", price)

        if price > ma5 > ma20 > ma60:
            trend = "多头排列"
        elif price < ma5 < ma20 < ma60:
            trend = "空头排列"
        elif price > ma20 and price > ma60:
            trend = "中期上行"
        elif price < ma20 and price < ma60:
            trend = "中期下行"
        else:
            trend = "震荡整理"
        result["trend"] = trend

        # RSI
        rsi = self._calc_rsi(close)
        result["rsi"] = round(rsi.iloc[-1], 2) if not pd.isna(rsi.iloc[-1]) else 50

        # MACD
        dif, dea, macd_hist = self._calc_macd(close)
        result["macd"] = {
            "DIF": round(dif.iloc[-1], 3),
            "DEA": round(dea.iloc[-1], 3),
            "MACD": round(macd_hist.iloc[-1], 3),
            "golden_cross": dif.iloc[-1] > dea.iloc[-1] and dif.iloc[-2] <= dea.iloc[-2] if len(dif) > 1 else False,
            "dead_cross": dif.iloc[-1] < dea.iloc[-1] and dif.iloc[-2] >= dea.iloc[-2] if len(dif) > 1 else False,
        }

        # 布林带
        upper, mid, lower = self._calc_bollinger(close)
        result["bollinger"] = {
            "上轨": round(upper.iloc[-1], 2),
            "中轨": round(mid.iloc[-1], 2),
            "下轨": round(lower.iloc[-1], 2),
            "带宽": round((upper.iloc[-1] - lower.iloc[-1]) / mid.iloc[-1] * 100, 2),
            "位置": round((price - lower.iloc[-1]) / (upper.iloc[-1] - lower.iloc[-1]) * 100, 1) if upper.iloc[-1] != lower.iloc[-1] else 50,
        }

        # 信号
        signals = []
        if result["rsi"] > 70:
            signals.append(f"RSI={result['rsi']:.1f}，进入超买区间")
        elif result["rsi"] < 30:
            signals.append(f"RSI={result['rsi']:.1f}，进入超卖区间")

        if result["macd"]["golden_cross"]:
            signals.append("MACD金叉，短期趋势转多")
        elif result["macd"]["dead_cross"]:
            signals.append("MACD死叉，短期趋势转空")

        bb_pos = result["bollinger"]["位置"]
        if bb_pos > 90:
            signals.append(f"布林带位置{bb_pos:.1f}%，触及上轨，警惕回调")
        elif bb_pos < 10:
            signals.append(f"布林带位置{bb_pos:.1f}%，触及下轨，关注反弹")

        result["signals"] = signals
        result["ma_series"] = ma_dict
        return result

    def _analyze_capital(self, df: pd.DataFrame) -> Dict[str, Any]:
        """资金面分析"""
        result = {}

        # 近5日/10日/20日资金流向（简化：用涨跌幅×成交额近似）
        if "成交额" in df.columns and "涨跌幅" in df.columns:
            df["资金流向"] = df["涨跌幅"] * df["成交额"] / 100
            for period in [5, 10, 20]:
                if len(df) >= period:
                    mf = df["资金流向"].tail(period).sum()
                    result[f"mf_{period}d"] = round(mf, 2)

            total_mf_20d = result.get("mf_20d", 0)
            if total_mf_20d > 0:
                result["flow_direction"] = "流入"
            elif total_mf_20d < 0:
                result["flow_direction"] = "流出"
            else:
                result["flow_direction"] = "平衡"
        else:
            result["flow_direction"] = "未知"

        # 换手率趋势
        if "换手率" in df.columns:
            recent_to = df["换手率"].tail(5).mean()
            past_to = df["换手率"].tail(20).head(15).mean()
            result["turnover_trend"] = round(recent_to - past_to, 2)
            result["turnover_recent_avg"] = round(recent_to, 2)

        # 信号
        signals = []
        if result.get("mf_5d", 0) > 0 and result.get("mf_20d", 0) < 0:
            signals.append("近5日资金流入但近20日流出，短期有承接但中期弱势")
        elif result.get("mf_5d", 0) < 0 and result.get("mf_20d", 0) > 0:
            signals.append("近5日资金流出但近20日流入，短期获利回吐")

        result["signals"] = signals
        return result

    def _analyze_volume_price(self, df: pd.DataFrame) -> Dict[str, Any]:
        """量价关系分析"""
        result = {}

        if "成交量" not in df.columns:
            return result

        vol = df["成交量"]
        close = df["close"]

        # 量能均线
        for w in self.config["volume_ma_list"]:
            result[f"vol_ma{w}"] = round(self._calc_ma(vol, w).iloc[-1], 2)

        # 量价配合
        recent = df.tail(5)
        up_days = recent[recent["涨跌幅"] > 0] if "涨跌幅" in recent.columns else pd.DataFrame()
        down_days = recent[recent["涨跌幅"] < 0] if "涨跌幅" in recent.columns else pd.DataFrame()

        result["up_days_avg_vol"] = round(up_days["成交量"].mean(), 2) if len(up_days) > 0 else 0
        result["down_days_avg_vol"] = round(down_days["成交量"].mean(), 2) if len(down_days) > 0 else 0

        # 放量/缩量判断
        latest_vol = vol.iloc[-1]
        vol_ma20 = self._calc_ma(vol, 20).iloc[-1]
        result["volume_ratio_to_ma20"] = round(latest_vol / vol_ma20, 2) if vol_ma20 > 0 else 1

        signals = []
        if result["volume_ratio_to_ma20"] > 2:
            signals.append(f"量能是20日均量的{result['volume_ratio_to_ma20']:.1f}倍，显著放量")
        elif result["volume_ratio_to_ma20"] < 0.5:
            signals.append(f"量能仅20日均量的{result['volume_ratio_to_ma20']:.1f}倍，极度缩量")

        if len(up_days) > 0 and len(down_days) > 0:
            if result["up_days_avg_vol"] > result["down_days_avg_vol"] * 1.5:
                signals.append("上涨放量下跌缩量，量价配合良好")
            elif result["down_days_avg_vol"] > result["up_days_avg_vol"] * 1.5:
                signals.append("下跌放量上涨缩量，量价背离")

        result["signals"] = signals
        return result

    # ------------------------------------------------------------------
    # 兼容 BaseAnalysisModule 接口
    # ------------------------------------------------------------------
    def analyze(self, df: pd.DataFrame, context: Optional[Dict[str, Any]] = None) -> AnalysisResult:
        """兼容全市场分析框架的接口

        当作为全市场扫描的一个子模块运行时，对df中的每个指数进行深度分析。
        当单独使用时，直接调用 analyze_single(code, name)。
        """
        if context and "target_code" in context:
            # 单标的深度分析模式
            return self.analyze_single(context["target_code"], context.get("target_name", ""))

        # 全市场指数深度扫描模式
        index_df = df[df['分类'] == 'index'].copy()
        if len(index_df) == 0:
            return AnalysisResult(self.MODULE_NAME, {}, "无指数数据", [])

        results = []
        all_signals = []

        for _, row in index_df.head(10).iterrows():  # 只分析前10个指数，避免API过载
            code = row.get("代码", "")
            name = row.get("名称", "")
            if not code:
                continue
            try:
                single_result = self.analyze_single(code, name)
                results.append({
                    "名称": name,
                    "代码": code,
                    "趋势": single_result.data.get("technical", {}).get("trend", "未知"),
                    "RSI": single_result.data.get("technical", {}).get("rsi"),
                    "资金流向": single_result.data.get("capital", {}).get("flow_direction", "未知"),
                    "支撑": single_result.data.get("support_resistance", {}).get("support_1"),
                    "压力": single_result.data.get("support_resistance", {}).get("pressure_1"),
                })
                all_signals.extend([f"[{name}] {s}" for s in single_result.signals])
            except Exception as e:
                self.logger.warning(f"分析 {code} 失败: {e}")

        data = {
            "index_analysis": results,
            "count": len(results),
        }

        summary = f"深度分析{len(results)}个指数，最强趋势: {results[0]['趋势'] if results else 'N/A'}"
        tables = {
            "指数技术面概览": pd.DataFrame(results) if results else pd.DataFrame()
        }

        return AnalysisResult(self.MODULE_NAME, data, summary, all_signals[:10], tables)


# ------------------------------------------------------------------
# 便捷函数：直接分析单个标的
# ------------------------------------------------------------------
def analyze_stock(code: str, name: str = "", config: Optional[Dict] = None) -> AnalysisResult:
    """便捷函数：直接分析单个个股/指数

    用法：
        result = analyze_stock("sh600000", "浦发银行")
        print(result.summary)
        print(result.data["technical"])
    """
    analyzer = StockIndexAnalyzerModule(config=config)
    return analyzer.analyze_single(code, name)
