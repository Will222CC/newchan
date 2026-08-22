#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
A股三数据源统一API接口模块
================================
整合：腾讯实时行情 | 新浪历史K线 | 东财1分钟分时
版本：v2.0
日期：2026-08-19

【架构定位 - 按场景路由】
┌─────────────────────────────────────────────────────────────┐
│  盘中 9:30-15:00                                            │
│  ├─ 东财 trends2      → 1分钟实时走势（主源）                │
│  ├─ 腾讯 qt.gtimg.cn  → 批量快照扫描（400只/轮，88字段）    │
│  └─ 新浪 hq.sinajs.cn → 单股实时行情（备选）                │
├─────────────────────────────────────────────────────────────┤
│  收盘后 15:00+                                              │
│  ├─ 新浪 getKLineData → 多周期历史K线（日线/周线/月线）     │
│  ├─ 东财 kline        → 历史K线（降级备选）                │
│  └─ 腾讯              → 当日收盘快照（无历史）              │
├─────────────────────────────────────────────────────────────┤
│  全市场扫描                                                 │
│  └─ 腾讯 qt.gtimg.cn  → 批量查询（~800只/URL，唯一选择）    │
└─────────────────────────────────────────────────────────────┘

【使用示例】
    from market_analyzer.data.a_stock_data_apis import (
        TencentQuoteAPI, SinaKLineAPI, SinaRealtimeAPI,
        EastMoneyTrendsAPI, EastMoneyKlineAPI,
        UnifiedDataScheduler
    )

    # 腾讯：批量获取实时行情
    tencent = TencentQuoteAPI()
    df = tencent.get_batch_quotes(['sh600519', 'sz000001', 'sz300750'])

    # 新浪：历史K线
    sina = SinaKLineAPI()
    df_kline = sina.get_daily_kline('sh600519', num=500)

    # 新浪：单股实时行情（hq.sinajs.cn）
    sina_rt = SinaRealtimeAPI()
    df_rt = sina_rt.get_quotes(['sh600519', 'sz000001'])

    # 东财：1分钟分时
    em = EastMoneyTrendsAPI()
    df_trend = em.get_minute_trends('1.600519', num=240)

    # 东财：历史K线（新浪降级备选）
    em_k = EastMoneyKlineAPI()
    df_k = em_k.get_daily_kline('sh600519', num=500)

    # 统一调度（自动三源切换）
    scheduler = UnifiedDataScheduler()
    df = scheduler.get_daily_kline('sh600519', num=500)  # 新浪→东财自动降级
"""

import re
import json
import time
import random
import urllib.parse
from typing import List, Dict, Optional, Union, Tuple
from datetime import datetime

import requests
import pandas as pd
import numpy as np

# 导入统一字段映射模块
from market_analyzer.data import tencent_field_map

# =============================================================================
# 常量配置
# =============================================================================

TENCENT_API_URL = "http://qt.gtimg.cn/q={codes}"
SINA_KLINE_URL = "https://quotes.sina.cn/cn/api/quotes.php"
SINA_HQ_URL = "https://hq.sinajs.cn/list={codes}"
EASTMONEY_TRENDS_URL = "https://push2.eastmoney.com/api/qt/stock/trends2/get"
EASTMONEY_KLINE_URL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"

# 腾讯88字段映射（统一从 tencent_field_map 导入）
TENCENT_FIELD_MAP = tencent_field_map.TENCENT_FIELD_INDEX_MAP

# 指数代码映射（腾讯格式）
INDEX_CODES_TENCENT = {
    # ── 核心宽基 ──
    "sh000001": "上证指数",
    "sz399001": "深证成指",
    "sz399006": "创业板指",
    "sh000688": "科创50",
    "bj899050": "北证50",
    "sh000016": "上证50",
    "sh000300": "沪深300",
    "sh000905": "中证500",
    "sh000852": "中证1000",
    # ── 宽基补充 ──
    "sh000009": "上证380",
    "sh000017": "新综指",
    "sh000047": "上证全指",
    "sh000090": "上证流通",
    "sz399007": "深证300",
    "sz399008": "中小300",
    "sz399009": "深证200",
    "sz399010": "深证700",
    "sz399011": "深证1000",
    "sh000002": "A股指数",
    "sz399107": "深证A指",
    # ── 风格/策略 ──
    "sh000043": "超大盘",
    "sh000044": "上证中盘",
    "sh000045": "上证小盘",
    "sh000046": "上证中小",
    "sh000015": "红利指数",
    "sh000922": "中证红利",
    "sh000825": "央企红利",
    # ── 中证行业 ──
    "sh000928": "中证能源",
    "sh000929": "800材料",
    "sh000930": "800工业",
    "sh000931": "800可选",
    "sh000932": "中证消费",
    "sh000933": "中证医药",
    "sh000934": "中证金融",
    "sh000935": "中证信息",
    "sh000936": "800通信",
    "sh000937": "800公用",
    # ── 细分行业 ──
    "sh000807": "食品饮料",
    "sh000808": "医药生物",
    "sh000811": "细分有色",
    "sh000812": "细分机械",
    "sh000813": "细分化工",
    "sh000814": "细分医药",
    "sh000816": "细分地产",
    "sh000817": "兴证海西",
    "sh000818": "细分金融",
    "sh000819": "有色金属",
    "sh000820": "煤炭指数",
    "sh000978": "医药100",
    "sh000991": "全指医药",
    "sh000992": "全指金融",
    "sh000993": "全指信息",
    "sh000994": "全指通信",
    "sh000995": "全指公用",
    "sh000996": "领先行业",
    "sh000997": "大消费",
    "sh000998": "中证TMT",
    "sh000999": "两岸三地",
    "sz399440": "国证钢铁",
    "sz399441": "生物医药",
    "sz399610": "TMT50",
    "sz399974": "国企改革",
}


# =============================================================================
# 一、腾讯实时行情API（批量快照）
# =============================================================================

class TencentQuoteAPI:
    """
    腾讯实时行情接口封装

    接口特点：
    - 批量上限：400只/请求（保守值），实测可挂~800只
    - 返回格式：JS变量赋值 v_代码="字段1~字段2~..."
    - 字段数量：88个字段，含买卖5档、PE/PB、市值、涨跌停价等
    - 时效性：秒级实时

    适用场景：
    - 盘前全市场快照扫描（4000+只需10轮）
    - 快速获取买卖5档与估值指标
    - 个股深度基本面快照
    - 批量ETF折溢价监控
    """

    def __init__(self, batch_size: int = 400, timeout: int = 30):
        self.batch_size = min(batch_size, 400)
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.0"
            ),
            "Referer": "https://finance.qq.com/",
        })

    def _format_code(self, code: str) -> str:
        """统一代码格式为腾讯接口格式"""
        code = code.strip().lower()
        if code.startswith(("sh", "sz", "bj")):
            return code
        if code.startswith(("6", "68", "51", "52", "53")):
            return f"sh{code}"
        elif code.startswith(("0", "3", "12", "13", "15", "16", "18")):
            return f"sz{code}"
        elif code.startswith(("8", "4", "43")):
            return f"bj{code}"
        return code

    def _parse_quote_line(self, line: str) -> Optional[Dict]:
        """解析单条行情数据

        修复记录：
        - v2.0: 正则由 '(.*?)";' 改为 '(.*)"'，解决末尾分号导致匹配失败
        - v2.0: 行分割由 split(';') 改为 splitlines()，避免拆开引号
        - v2.3: 添加动态检测歧义字段(索引41-42)逻辑，处理盘中vs收盘映射差异
        """
        match = re.match(r'v_([a-zA-Z0-9]+)="(.*)"', line.strip())
        if not match:
            return None

        code_key = match.group(1)
        data_str = match.group(2)
        fields = data_str.split("~")

        result = {"_raw_code": code_key, "_field_count": len(fields)}
        for i, val in enumerate(fields):
            field_name = TENCENT_FIELD_MAP.get(i, f"field_{i}")
            result[field_name] = val

        # v2.3: 动态检测索引41-42的歧义映射
        # 收盘数据: 41=52周最高, 42=52周最低
        # 盘中快照: 41=今日最高(与33重复), 42=今日最低(与34重复)
        # 13:03-13:15期间盘中也会临时变为52周最高/最低
        if len(fields) > 42:
            try:
                price = float(fields[3]) if fields[3] else 0
                high = float(fields[33]) if fields[33] else 0
                low = float(fields[34]) if fields[34] else 0
                val_41 = float(fields[41]) if fields[41] else 0
                val_42 = float(fields[42]) if fields[42] else 0

                # 检测是否为今日最高/最低（与索引33/34接近）
                if abs(val_41 - high) < 0.01 and abs(val_42 - low) < 0.01:
                    result['high_dup'] = val_41
                    result['low_dup'] = val_42
                    result['high_52w'] = None
                    result['low_52w'] = None
                elif price > 0 and val_41 > price * 1.05 and val_42 < price * 0.95:
                    result['high_52w'] = val_41
                    result['low_52w'] = val_42
                    result['high_dup'] = high
                    result['low_dup'] = low
                else:
                    result['high_52w_or_dup'] = val_41
                    result['low_52w_or_dup'] = val_42
            except (ValueError, TypeError):
                pass

        return result

    def get_batch_quotes(
        self,
        codes: List[str],
        as_dataframe: bool = True,
        numeric_fields: Optional[List[str]] = None,
    ) -> Union[pd.DataFrame, List[Dict]]:
        """
        批量获取实时行情

        Args:
            codes: 股票代码列表，如 ['sh600519', 'sz000001', '300750']
            as_dataframe: 是否返回DataFrame
            numeric_fields: 需要转为数值的字段列表，None则使用默认关键字段

        Returns:
            DataFrame 或 字典列表
        """
        if not codes:
            return pd.DataFrame() if as_dataframe else []

        formatted_codes = [self._format_code(c) for c in codes]
        all_results = []

        for i in range(0, len(formatted_codes), self.batch_size):
            batch = formatted_codes[i : i + self.batch_size]
            codes_str = ",".join(batch)
            url = TENCENT_API_URL.format(codes=codes_str)

            try:
                resp = self.session.get(url, timeout=self.timeout)
                resp.encoding = "gbk"

                # v2.0修复：使用splitlines()替代split(';')，避免拆开末尾引号
                for line in resp.text.strip().splitlines():
                    line = line.strip()
                    if not line or not line.startswith("v_"):
                        continue
                    parsed = self._parse_quote_line(line)
                    if parsed:
                        all_results.append(parsed)

                if i + self.batch_size < len(formatted_codes):
                    time.sleep(random.uniform(0.15, 0.35))

            except Exception as e:
                print(f"[腾讯API] 批次 {i//self.batch_size + 1} 请求异常: {e}")
                continue

        if not as_dataframe:
            return all_results

        df = pd.DataFrame(all_results)
        if df.empty:
            return df

        default_numeric = [
            "price", "close_yesterday", "open", "volume", "high", "low",
            "change", "change_pct", "amount", "turnover", "pe_ttm", "pb",
            "mkt_cap_float", "mkt_cap_total", "limit_up", "limit_down",
            "volume_ratio", "amplitude", "avg_price", "pe_dynamic", "pe_static",
            "high_52w", "low_52w", "high_dup", "low_dup",
            "share_float", "share_total",
            "weicha", "chip_concentration", "amount_precise",
            "change_3m", "change_5d", "change_10d", "change_15d",
            "change_20d", "change_30d", "change_45d", "change_60d",
            "change_ytd", "change_1y", "change_1w",
            "etf_premium", "etf_nav", "etf_iopv",
            "main_fund_flow",
            "bid1_price", "bid2_price", "bid3_price", "bid4_price", "bid5_price",
            "ask1_price", "ask2_price", "ask3_price", "ask4_price", "ask5_price",
            "bid1_volume", "bid2_volume", "bid3_volume", "bid4_volume", "bid5_volume",
            "ask1_volume", "ask2_volume", "ask3_volume", "ask4_volume", "ask5_volume",
        ]
        numeric_fields = numeric_fields or default_numeric

        for col in numeric_fields:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce")

        # 计算额外字段
        if "price" in df.columns and "close_yesterday" in df.columns:
            df["change_calc"] = df["price"] - df["close_yesterday"]
            df["change_pct_calc"] = (df["change_calc"] / df["close_yesterday"] * 100).round(2)

        for cap_col in ["mkt_cap_float", "mkt_cap_total"]:
            if cap_col in df.columns:
                df[f"{cap_col}_yi"] = (df[cap_col] / 10000).round(2)

        return df

    @staticmethod
    def to_chinese_columns(df: pd.DataFrame, inplace: bool = False) -> pd.DataFrame:
        """
        将DataFrame的英文字段列名转换为中文字段名

        Args:
            df: 腾讯行情DataFrame
            inplace: 是否原地修改

        Returns:
            列名为中文的DataFrame
        """
        target = df if inplace else df.copy()
        rename_map = {
            col: tencent_field_map.get_field_name_cn(col)
            for col in target.columns
            if col in tencent_field_map.FIELD_NAME_CN
        }
        target.rename(columns=rename_map, inplace=True)
        return target

    def get_index_quotes(self) -> pd.DataFrame:
        """获取核心指数快照"""
        codes = list(INDEX_CODES_TENCENT.keys())
        df = self.get_batch_quotes(codes)
        if not df.empty and "name" in df.columns:
            df["_sort"] = df["_raw_code"].map(
                lambda x: list(INDEX_CODES_TENCENT.keys()).index(x) if x in INDEX_CODES_TENCENT else 999
            )
            df = df.sort_values("_sort").drop(columns=["_sort"])
        return df

    def get_etf_quotes(self, etf_codes: Optional[List[str]] = None) -> pd.DataFrame:
        """获取重点ETF行情（宽基+行业）"""
        default_etfs = [
            "sh510300", "sh510050", "sh510500", "sh512100",
            "sz159915", "sh512480", "sh512000", "sh510880", "sh518880",
        ]
        codes = etf_codes or default_etfs
        return self.get_batch_quotes(codes)


# =============================================================================
# 二、新浪实时行情API（hq.sinajs.cn）
# =============================================================================

class SinaRealtimeAPI:
    """
    新浪实时行情接口封装（hq.sinajs.cn）

    接口特点：
    - 单URL批量：一次可挂多只，格式 list=sh600519,sz000001
    - 返回格式：var hq_str_代码="名称,开盘,昨收,现价,最高,最低,买一,卖一,成交量,成交额,买二~五,卖二~五,日期,时间"
    - 字段数量：约34个字段（含买卖5档）
    - 时效性：秒级实时

    适用场景：
    - 单股/少量股实时行情（比腾讯更轻量）
    - 盘中快速轮询监控
    - 腾讯批量接口异常时的降级
    """

    # 字段位置映射
    FIELD_NAMES = [
        "name", "open", "pre_close", "price", "high", "low",
        "bid1", "ask1", "volume", "amount",
        "bid_vol1", "bid2", "bid_vol2", "bid3", "bid_vol3", "bid4", "bid_vol4", "bid5", "bid_vol5",
        "ask_vol1", "ask2", "ask_vol2", "ask3", "ask_vol3", "ask4", "ask_vol4", "ask5", "ask_vol5",
        "date", "time", "status", "unknown",
    ]

    def __init__(self, timeout: int = 10):
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Referer": "https://finance.sina.com.cn/",
        })

    def _format_code(self, code: str) -> str:
        """统一代码格式为新浪接口格式"""
        code = code.strip().lower()
        if code.startswith(("sh", "sz", "bj")):
            return code
        if code.startswith(("6", "68", "51", "52", "53")):
            return f"sh{code}"
        elif code.startswith(("0", "3", "12", "13", "15", "16", "18")):
            return f"sz{code}"
        elif code.startswith(("8", "4", "43")):
            return f"bj{code}"
        return code

    def get_quotes(self, codes: List[str]) -> pd.DataFrame:
        """
        批量获取实时行情

        Args:
            codes: 股票代码列表，如 ['sh600519', 'sz000001']

        Returns:
            DataFrame
        """
        if not codes:
            return pd.DataFrame()

        formatted = [self._format_code(c) for c in codes]
        codes_str = ",".join(formatted)
        url = SINA_HQ_URL.format(codes=codes_str)

        try:
            resp = self.session.get(url, timeout=self.timeout)
            resp.encoding = "gbk"

            results = []
            for line in resp.text.strip().split(";"):
                line = line.strip()
                if not line or "var hq_str_" not in line:
                    continue

                match = re.match(r'var hq_str_(\w+)="(.*)"', line)
                if not match:
                    continue

                code_key = match.group(1)
                data_str = match.group(2)
                fields = data_str.split(",")

                record = {"code": code_key}
                for i, val in enumerate(fields):
                    if i < len(self.FIELD_NAMES):
                        record[self.FIELD_NAMES[i]] = val
                    else:
                        record[f"field_{i}"] = val

                results.append(record)

            df = pd.DataFrame(results)
            if df.empty:
                return df

            # 数值转换
            numeric_cols = ["open", "pre_close", "price", "high", "low", "volume", "amount"]
            for col in numeric_cols:
                if col in df.columns:
                    df[col] = pd.to_numeric(df[col], errors="coerce")

            # 计算涨跌幅
            if "price" in df.columns and "pre_close" in df.columns:
                df["change"] = df["price"] - df["pre_close"]
                df["change_pct"] = (df["change"] / df["pre_close"] * 100).round(2)

            return df

        except Exception as e:
            print(f"[新浪实时] 请求异常: {e}")
            return pd.DataFrame()


# =============================================================================
# 三、新浪历史K线API
# =============================================================================

class SinaKLineAPI:
    """
    新浪历史K线接口封装

    接口特点：
    - 数据格式：JSON
    - 时间范围：日线硬上限10000条
    - 包含字段：开/高/低/收/成交量/成交额 + MA5
    - 时效性：日线历史（T+1完整）

    适用场景：
    - 收盘后历史K线回溯
    - 长期趋势分析
    - 技术指标计算（均线、MACD等）

    注意：
    - 该接口近年偶有波动，建议配合 EastMoneyKlineAPI 作为降级
    - 若返回 "fb" 或空，自动触发降级到东财K线
    """

    def __init__(self, timeout: int = 30):
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.0"
            ),
            "Referer": "https://finance.sina.com.cn/",
        })

    def _format_code(self, code: str) -> str:
        """统一代码格式为新浪接口格式"""
        code = code.strip().lower().replace(".", "")
        if code.startswith(("sh", "sz", "bj")):
            return code
        if code.startswith(("6", "68", "51", "52", "53")):
            return f"sh{code}"
        elif code.startswith(("0", "3", "12", "13", "15", "16", "18")):
            return f"sz{code}"
        elif code.startswith(("8", "4", "43")):
            return f"bj{code}"
        return code

    def get_daily_kline(
        self,
        code: str,
        num: int = 500,
        ma: Optional[List[int]] = None,
        return_df: bool = True,
    ) -> Union[pd.DataFrame, Dict]:
        """
        获取日线K线数据

        Args:
            code: 股票代码，如 'sh600519' 或 '600519'
            num: 获取条数，上限10000
            ma: 均线周期列表，如 [5, 10, 20]，默认只返回MA5
            return_df: 是否返回DataFrame

        Returns:
            DataFrame 或 原始JSON字典
        """
        symbol = self._format_code(code)
        ma_param = ",".join(map(str, ma)) if ma else "5"

        params = {
            "symbol": symbol,
            "num": min(num, 10000),
            "ma": ma_param,
        }

        try:
            resp = self.session.get(
                SINA_KLINE_URL,
                params=params,
                timeout=self.timeout,
            )
            resp.encoding = "utf-8"

            # 检查是否被拦截
            if resp.text.strip() == "fb":
                print(f"[新浪K线] {symbol} 返回 'fb'，接口可能被限制")
                return pd.DataFrame() if return_df else {}

            data = resp.json()

            if not return_df:
                return data

            result = data.get("result", {})
            if not result:
                print(f"[新浪K线] {symbol} 无数据返回")
                return pd.DataFrame()

            data_list = result.get("data", [])
            if not data_list:
                return pd.DataFrame()

            records = []
            for item in data_list:
                record = {
                    "date": item.get("d"),
                    "open": item.get("o"),
                    "high": item.get("h"),
                    "low": item.get("l"),
                    "close": item.get("c"),
                    "volume": item.get("v"),
                    "amount": item.get("amount"),
                }
                for ma_key, ma_val in item.items():
                    if ma_key.startswith("ma"):
                        record[ma_key] = ma_val
                records.append(record)

            df = pd.DataFrame(records)
            numeric_cols = ["open", "high", "low", "close", "volume", "amount"]
            for col in numeric_cols:
                if col in df.columns:
                    df[col] = pd.to_numeric(df[col], errors="coerce")

            for col in df.columns:
                if col.startswith("ma"):
                    df[col] = pd.to_numeric(df[col], errors="coerce")

            if "date" in df.columns:
                df["date"] = pd.to_datetime(df["date"])
                df = df.sort_values("date").reset_index(drop=True)

            return df

        except Exception as e:
            print(f"[新浪K线] 请求异常: {e}")
            return pd.DataFrame() if return_df else {}

    def get_multiple_klines(
        self,
        codes: List[str],
        num: int = 250,
    ) -> Dict[str, pd.DataFrame]:
        """批量获取多股历史K线"""
        results = {}
        for code in codes:
            symbol = self._format_code(code)
            df = self.get_daily_kline(symbol, num=num)
            results[symbol] = df
            time.sleep(random.uniform(0.2, 0.5))
        return results


# =============================================================================
# 四、东财1分钟分时API（盘中实时主源）
# =============================================================================

class EastMoneyTrendsAPI:
    """
    东方财富1分钟分时数据接口封装（盘中实时主源）

    接口特点：
    - 数据格式：JSON
    - 时间粒度：1分钟OHLC
    - 日容量：约256条（4小时交易时间）
    - 可聚合：1分钟 → 5/15/30/60分钟
    - 时效性：盘中实时推送

    适用场景：
    - 盘中实时1分钟走势监控（9:30-15:00主源）
    - 缠论结构分析（笔/线段/中枢）
    - 多周期K线聚合（5/15/30/60分钟）
    """

    def __init__(self, timeout: int = 30):
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.0"
            ),
            "Referer": "https://quote.eastmoney.com/",
        })

    def _format_code(self, code: str) -> str:
        """
        统一代码格式为东财接口格式
        东财格式：1.600519（沪A）、0.000001（深A）、0.300750（创业板）
        """
        code = code.strip().lower().replace(".", "")
        if "." in code and len(code.split(".")) == 2:
            return code
        if code.startswith(("sh", "sz", "bj")):
            pure = code[2:]
            prefix = "1" if code.startswith("sh") else "0"
            return f"{prefix}.{pure}"
        if code.startswith(("6", "68", "51", "52", "53")):
            return f"1.{code}"
        elif code.startswith(("0", "3", "12", "13", "15", "16", "18")):
            return f"0.{code}"
        elif code.startswith(("8", "4", "43", "82", "83", "87", "88", "89")):
            return f"0.{code}"
        return f"0.{code}"

    def get_minute_trends(
        self,
        code: str,
        num: int = 256,
        return_df: bool = True,
    ) -> Union[pd.DataFrame, Dict]:
        """
        获取当日1分钟分时数据

        Args:
            code: 股票代码，支持多种格式：600519 / sh600519 / 1.600519
            num: 获取条数，默认256（约覆盖全天）
            return_df: 是否返回DataFrame

        Returns:
            DataFrame（含1分钟OHLC）或 原始JSON字典
        """
        secid = self._format_code(code)

        params = {
            "secid": secid,
            "fields1": "f1,f2,f3,f4,f5,f6,f7,f8,f9,f10,f11,f12,f13",
            "fields2": "f51,f52,f53,f54,f55,f56,f57,f58",
            "ndays": 1,
            "iscr": 0,
            "iscca": 0,
            "ut": "fa5fd1943c7b386f172d6893dbfba10b",
        }

        try:
            resp = self.session.get(
                EASTMONEY_TRENDS_URL,
                params=params,
                timeout=self.timeout,
            )
            data = resp.json()

            if not return_df:
                return data

            trend_data = data.get("data", {})
            if not trend_data:
                print(f"[东财分时] {secid} 无数据返回（非交易时间或接口异常）")
                return pd.DataFrame()

            trends = trend_data.get("trends", [])
            if not trends:
                return pd.DataFrame()

            records = []
            for item in trends[-num:]:
                parts = item.split(",")
                if len(parts) < 5:
                    continue

                record = {
                    "time_str": parts[0],
                    "avg_price": parts[1] if len(parts) > 1 else None,
                    "price": parts[2] if len(parts) > 2 else None,
                    "change_pct": parts[3] if len(parts) > 3 else None,
                    "volume": parts[4] if len(parts) > 4 else None,
                    "amount": parts[5] if len(parts) > 5 else None,
                    "change": parts[6] if len(parts) > 6 else None,
                    "change_pct2": parts[7] if len(parts) > 7 else None,
                }
                records.append(record)

            df = pd.DataFrame(records)

            numeric_cols = ["avg_price", "price", "change_pct", "volume", "amount", "change", "change_pct2"]
            for col in numeric_cols:
                if col in df.columns:
                    df[col] = pd.to_numeric(df[col], errors="coerce")

            if "time_str" in df.columns and not df.empty:
                today = datetime.now().strftime("%Y-%m-%d")
                df["datetime"] = pd.to_datetime(today + " " + df["time_str"])

            return df

        except Exception as e:
            print(f"[东财分时] 请求异常: {e}")
            return pd.DataFrame() if return_df else {}

    def resample_to_ohlc(
        self,
        df: pd.DataFrame,
        period: str = "5min",
        price_col: str = "price",
    ) -> pd.DataFrame:
        """
        将1分钟数据聚合为多周期OHLC

        Args:
            df: 1分钟DataFrame（需含datetime和price列）
            period: 聚合周期，如 '5min', '15min', '30min', '60min'
            price_col: 价格列名

        Returns:
            OHLC DataFrame
        """
        if df.empty or "datetime" not in df.columns:
            return pd.DataFrame()

        df = df.copy()
        df.set_index("datetime", inplace=True)

        ohlc = df[price_col].resample(period).ohlc()
        ohlc.columns = ["open", "high", "low", "close"]

        if "volume" in df.columns:
            ohlc["volume"] = df["volume"].resample(period).sum()
        if "amount" in df.columns:
            ohlc["amount"] = df["amount"].resample(period).sum()

        ohlc.dropna(inplace=True)
        ohlc.reset_index(inplace=True)
        return ohlc

    def get_multi_period(
        self,
        code: str,
        periods: List[str] = None,
    ) -> Dict[str, pd.DataFrame]:
        """
        获取多周期K线（1分钟 + 聚合周期）

        Args:
            code: 股票代码
            periods: 聚合周期列表，默认 ['5min', '15min', '60min']

        Returns:
            {'1min': df1, '5min': df5, ...}
        """
        periods = periods or ["5min", "15min", "60min"]
        df_1min = self.get_minute_trends(code)

        results = {"1min": df_1min}
        if df_1min.empty:
            return results

        for p in periods:
            df_resampled = self.resample_to_ohlc(df_1min, period=p)
            results[p] = df_resampled

        return results


# =============================================================================
# 五、东财历史K线API（新浪降级备选）
# =============================================================================

class EastMoneyKlineAPI:
    """
    东方财富历史K线接口封装（新浪K线降级备选）

    接口特点：
    - 数据格式：JSON
    - 时间范围：日线上限无硬性限制
    - 包含字段：开/高/低/收/成交量/成交额/振幅/涨跌幅/换手率
    - 支持复权：0=不复权, 1=前复权, 2=后复权
    - 时效性：日线历史（T+1完整）

    适用场景：
    - 新浪K线返回 "fb" 或异常时的自动降级
    - 收盘后历史K线回溯
    - 长期趋势分析
    """

    def __init__(self, timeout: int = 30):
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.0"
            ),
            "Referer": "https://quote.eastmoney.com/",
        })

    def _format_code(self, code: str) -> str:
        """统一代码格式为东财接口格式：1.600519（沪A）、0.000001（深A）"""
        code = code.strip().lower().replace(".", "")
        if code.startswith(("sh", "sz", "bj")):
            pure = code[2:]
            prefix = "1" if code.startswith("sh") else "0"
            return f"{prefix}.{pure}"
        if code.startswith(("6", "68", "51", "52", "53")):
            return f"1.{code}"
        elif code.startswith(("0", "3", "12", "13", "15", "16", "18")):
            return f"0.{code}"
        elif code.startswith(("8", "4", "43")):
            return f"0.{code}"
        return f"0.{code}"

    def get_daily_kline(
        self,
        code: str,
        num: int = 500,
        fq: int = 1,
        return_df: bool = True,
    ) -> Union[pd.DataFrame, Dict]:
        """
        获取历史日K线数据（东财接口）

        Args:
            code: 股票代码，如 'sh600519' 或 '600519'
            num: 获取条数
            fq: 复权方式 0=不复权, 1=前复权, 2=后复权
            return_df: 是否返回DataFrame

        Returns:
            DataFrame（含OHLC/成交量/成交额/振幅/涨跌幅/换手率）或原始JSON
        """
        secid = self._format_code(code)

        params = {
            "secid": secid,
            "fields1": "f1,f2,f3,f4,f5,f6",
            "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
            "klt": 101,
            "fqt": fq,
            "end": "20500101",
            "lmt": num,
            "ut": "fa5fd1943c7b386f172d6893dbfba10b",
        }

        try:
            resp = self.session.get(
                EASTMONEY_KLINE_URL,
                params=params,
                timeout=self.timeout,
            )
            data = resp.json()

            if not return_df:
                return data

            klines = data.get("data", {}).get("klines", [])
            if not klines:
                print(f"[东财K线] {secid} 无数据返回")
                return pd.DataFrame()

            records = []
            for item in klines:
                parts = item.split(",")
                if len(parts) >= 6:
                    records.append({
                        "date": parts[0],
                        "open": float(parts[1]),
                        "close": float(parts[2]),
                        "low": float(parts[3]),
                        "high": float(parts[4]),
                        "volume": float(parts[5]),
                        "amount": float(parts[6]) if len(parts) > 6 else None,
                        "amplitude": float(parts[7]) if len(parts) > 7 else None,
                        "pct_change": float(parts[8]) if len(parts) > 8 else None,
                        "change": float(parts[9]) if len(parts) > 9 else None,
                        "turnover": float(parts[10]) if len(parts) > 10 else None,
                    })

            df = pd.DataFrame(records)
            numeric_cols = ["open", "high", "low", "close", "volume", "amount",
                           "amplitude", "pct_change", "change", "turnover"]
            for col in numeric_cols:
                if col in df.columns:
                    df[col] = pd.to_numeric(df[col], errors="coerce")

            if "date" in df.columns:
                df["date"] = pd.to_datetime(df["date"])
                df = df.sort_values("date").reset_index(drop=True)

            return df

        except Exception as e:
            print(f"[东财K线] 请求异常: {e}")
            return pd.DataFrame() if return_df else {}


# =============================================================================
# 六、统一数据调度器（三源自动切换）
# =============================================================================

class UnifiedDataScheduler:
    """
    统一数据调度器
    ==============
    按场景自动路由三源数据，主源失败时自动降级到备源

    路由策略：
    - 实时快照：腾讯(主) → 新浪hq(备)
    - 历史K线：新浪(主) → 东财K线(备)
    - 盘中分时：东财trends(主)
    - 多周期OHLC：东财1分钟聚合(主)
    """

    def __init__(self, timeout: int = 30):
        self.tencent = TencentQuoteAPI(batch_size=400, timeout=timeout)
        self.sina_hq = SinaRealtimeAPI(timeout=timeout)
        self.sina_kline = SinaKLineAPI(timeout=timeout)
        self.em_trends = EastMoneyTrendsAPI(timeout=timeout)
        self.em_kline = EastMoneyKlineAPI(timeout=timeout)

    def get_realtime_quotes(self, codes: List[str]) -> pd.DataFrame:
        """
        获取实时行情（腾讯主 → 新浪备）

        Args:
            codes: 股票代码列表

        Returns:
            DataFrame
        """
        # 优先腾讯（批量效率高）
        df = self.tencent.get_batch_quotes(codes)
        if not df.empty:
            return df

        # 降级到新浪hq
        print("[调度器] 腾讯失败，降级到新浪hq.sinajs.cn")
        return self.sina_hq.get_quotes(codes)

    def get_index_quotes(self) -> pd.DataFrame:
        """获取核心指数快照"""
        return self.tencent.get_index_quotes()

    def get_etf_quotes(self, etf_codes: Optional[List[str]] = None) -> pd.DataFrame:
        """获取宽基ETF行情"""
        return self.tencent.get_etf_quotes(etf_codes)

    def get_daily_kline(self, code: str, num: int = 500, fq: int = 1) -> pd.DataFrame:
        """
        获取历史日K线（新浪主 → 东财备）

        Args:
            code: 股票代码
            num: 条数
            fq: 复权方式

        Returns:
            DataFrame
        """
        # 优先新浪
        df = self.sina_kline.get_daily_kline(code, num=num)
        if not df.empty:
            return df

        # 降级到东财K线
        print(f"[调度器] 新浪K线失败，降级到东财K线: {code}")
        return self.em_kline.get_daily_kline(code, num=num, fq=fq)

    def get_minute_trends(self, code: str, num: int = 256) -> pd.DataFrame:
        """
        获取当日1分钟分时（东财主源）

        Args:
            code: 股票代码
            num: 条数

        Returns:
            DataFrame
        """
        return self.em_trends.get_minute_trends(code, num=num)

    def get_multi_period(self, code: str, periods: List[str] = None) -> Dict[str, pd.DataFrame]:
        """
        获取多周期K线（东财1分钟聚合）

        Args:
            code: 股票代码
            periods: 聚合周期列表

        Returns:
            {'1min': df, '5min': df, ...}
        """
        return self.em_trends.get_multi_period(code, periods=periods)

    def sector_heatmap(self, codes: List[str]) -> pd.DataFrame:
        """
        板块热力扫描

        Args:
            codes: 股票代码列表

        Returns:
            按涨跌幅排序的DataFrame
        """
        df = self.tencent.get_batch_quotes(codes)
        if df.empty:
            return df

        for col in ["change_pct", "amount", "turnover"]:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce")

        return df.sort_values("change_pct", ascending=False).reset_index(drop=True)


# =============================================================================
# 七、统一调用示例与测试
# =============================================================================

if __name__ == "__main__":
    print("=" * 70)
    print("A股三数据源API接口测试 v2.0")
    print("=" * 70)

    # ---------- 测试1: 腾讯实时行情 ----------
    print("\n【测试1】腾讯实时行情 - 核心指数 + 重点ETF")
    tencent = TencentQuoteAPI()

    df_index = tencent.get_index_quotes()
    if not df_index.empty:
        print(f"  成功获取 {len(df_index)} 个指数")
        display_cols = ["name", "price", "change_pct", "volume"]
        print(df_index[[c for c in display_cols if c in df_index.columns]].to_string(index=False))

    df_etf = tencent.get_etf_quotes()
    if not df_etf.empty:
        print(f"\n  成功获取 {len(df_etf)} 只ETF")
        display_cols = ["name", "price", "change_pct", "volume"]
        print(df_etf[[c for c in display_cols if c in df_etf.columns]].head().to_string(index=False))

    # ---------- 测试2: 新浪实时行情 ----------
    print("\n【测试2】新浪实时行情 - hq.sinajs.cn")
    sina_rt = SinaRealtimeAPI()
    df_rt = sina_rt.get_quotes(["sh600519", "sz000001", "sh000001"])
    if not df_rt.empty:
        print(f"  成功获取 {len(df_rt)} 只")
        print(df_rt[["code", "name", "price", "change_pct", "volume"]].to_string(index=False))

    # ---------- 测试3: 新浪历史K线 ----------
    print("\n【测试3】新浪历史K线")
    sina = SinaKLineAPI()
    df_kline = sina.get_daily_kline("sh600519", num=5)
    if not df_kline.empty:
        print(f"  成功获取 {len(df_kline)} 条日线")
        print(df_kline[["date", "open", "high", "low", "close", "volume"]].to_string(index=False))
    else:
        print("  新浪K线返回空（可能接口受限，将自动降级到东财K线）")

    # ---------- 测试4: 东财历史K线（降级备选） ----------
    print("\n【测试4】东财历史K线（新浪降级备选）")
    em_k = EastMoneyKlineAPI()
    df_k = em_k.get_daily_kline("sh600519", num=5)
    if not df_k.empty:
        print(f"  成功获取 {len(df_k)} 条日线")
        print(df_k[["date", "open", "high", "low", "close", "volume"]].to_string(index=False))

    # ---------- 测试5: 东财1分钟分时 ----------
    print("\n【测试5】东财1分钟分时")
    em = EastMoneyTrendsAPI()
    df_trend = em.get_minute_trends("1.600519", num=10)
    if not df_trend.empty:
        print(f"  成功获取 {len(df_trend)} 条1分钟数据")
        print(df_trend[["time_str", "price", "change_pct", "volume"]].to_string(index=False))
    else:
        print("  东财分时返回空（非交易时间或接口异常）")

    # ---------- 测试6: 统一调度器 ----------
    print("\n【测试6】统一调度器 - 自动降级测试")
    scheduler = UnifiedDataScheduler()

    df = scheduler.get_realtime_quotes(["sh600519", "sz000001"])
    print(f"  实时行情: {len(df)} 条")

    df = scheduler.get_daily_kline("sh600519", num=5)
    print(f"  历史K线: {len(df)} 条")

    print("\n" + "=" * 70)
    print("测试完成")
    print("=" * 70)
