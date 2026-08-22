#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
四层数据获取策略 - DataProvider
================================
数据优先级（从高到低）：
  L1: 本地快照数据（parquet文件）
  L2: 缓存数据（内存/磁盘缓存）
  L3: 在线数据（腾讯/新浪/东财）
  L4: pytdx 兜底（通达信服务器/本地文件）

版本：v2.1
日期：2026-08-20

【盘后补全数据类型】
  - 历史K线（日/周/月/1分/5分/15分/30分/60分）
  - 除权除息数据
  - 财务数据（资产负债表/利润表/现金流/股本结构）
  - 板块成分数据（行业/概念/风格）
  - 资金流向（大单/超大单/历史资金流）
  - 逐笔成交明细
  - 全市场股票列表
  - 市场统计（涨跌家数/涨停跌停数/总成交额）
"""

import os
import re
import json
import time
import pickle
import hashlib
from pathlib import Path
from typing import List, Dict, Optional, Union, Tuple, Any
from datetime import datetime, timedelta

import pandas as pd
import numpy as np

# 在线数据源 - 支持相对导入和绝对导入
try:
    from .a_stock_data_apis import (
        TencentQuoteAPI, SinaRealtimeAPI, SinaKLineAPI,
        EastMoneyTrendsAPI, EastMoneyKlineAPI, UnifiedDataScheduler
    )
except ImportError:
    from a_stock_data_apis import (
        TencentQuoteAPI, SinaRealtimeAPI, SinaKLineAPI,
        EastMoneyTrendsAPI, EastMoneyKlineAPI, UnifiedDataScheduler
    )

# pytdx 兜底（可选）
try:
    import sys
    sys.path.insert(0, '/mnt/agents/output/easy_tdx/src')
    from easy_tdx import TdxClient, Market, KlineCategory
    from easy_tdx import XDXR_CATEGORY_NAMES
    HAS_EASY_TDX = True
except ImportError:
    HAS_EASY_TDX = False
    print("[DataProvider] easy_tdx 未安装，pytdx 兜底不可用")


# =============================================================================
# 配置常量
# =============================================================================

LOCAL_DATA_DIR = Path("/mnt/agents/output/market_data")
CACHE_DIR = Path("/mnt/agents/output/data_cache")
CACHE_DIR.mkdir(parents=True, exist_ok=True)

# 缓存有效期（秒）
CACHE_TTL = {
    "realtime": 60,
    "index": 60,
    "etf": 120,
    "kline": 3600,
    "trends": 30,
    "sector": 300,
    "xdxr": 86400,      # 除权除息 1天
    "finance": 86400,   # 财务数据 1天
    "block": 3600,      # 板块 1小时
    "fundflow": 60,     # 资金流向 1分钟
    "transaction": 60,  # 逐笔 1分钟
    "market_stat": 60,  # 市场统计 1分钟
    "security_list": 3600,  # 股票列表 1小时
}

# K线周期映射
KLINE_PERIOD_MAP = {
    "1min": KlineCategory.MIN_1,
    "5min": KlineCategory.MIN_5,
    "15min": KlineCategory.MIN_15,
    "30min": KlineCategory.MIN_30,
    "60min": KlineCategory.MIN_60,
    "day": KlineCategory.DAY,
    "week": KlineCategory.WEEK,
    "month": KlineCategory.MONTH,
    "season": KlineCategory.SEASON,
    "year": KlineCategory.YEAR,
}

# 除权除息类型映射
XDXR_CATEGORY_MAP = {
    1: "分红配股",
    2: "送股",
    3: "配股",
    4: "增发",
    5: "缩股",
    6: "分立",
    7: "合并",
    8: "减资",
    9: "其他",
    11: "送转",
    12: "缩股",
    13: "权证",
    14: "权证行权",
}


# =============================================================================
# 核心类：四层数据获取器
# =============================================================================

class DataProvider:
    """
    四层数据获取器
    ==============

    数据获取优先级：
    L1: 本地快照 parquet（盘中/盘后已保存的数据）
    L2: 内存/磁盘缓存（近期获取的数据）
    L3: 在线API（腾讯/新浪/东财）
    L4: pytdx 兜底（通达信服务器/本地文件）

    盘后补全数据类型：
    - 历史K线（日/周/月/分钟）
    - 除权除息数据
    - 财务数据（资产负债表/利润表/现金流）
    - 板块成分数据
    - 资金流向（大单/超大单）
    - 逐笔成交明细
    - 全市场股票列表
    - 市场统计（涨跌家数/涨停跌停数）
    """

    def __init__(
        self,
        local_dir: Union[str, Path] = LOCAL_DATA_DIR,
        cache_dir: Union[str, Path] = CACHE_DIR,
        enable_local: bool = True,
        enable_cache: bool = True,
        enable_online: bool = True,
        enable_pytdx: bool = True,
        timeout: int = 15,
    ):
        self.local_dir = Path(local_dir)
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)

        self.enable_local = enable_local
        self.enable_cache = enable_cache
        self.enable_online = enable_online
        self.enable_pytdx = enable_pytdx and HAS_EASY_TDX

        # 在线API实例
        self.online = UnifiedDataScheduler(timeout=timeout)

        # 内存缓存
        self._mem_cache: Dict[str, Tuple[Any, float]] = {}

        # pytdx 客户端（延迟初始化）
        self._tdx_client = None
        self._tdx_host = None

        # 统计
        self._stats = {
            "local_hits": 0, "cache_hits": 0,
            "online_hits": 0, "pytdx_hits": 0,
            "fallbacks": 0, "failures": 0,
        }

    # -------------------------------------------------------------------------
    # L1: 本地快照数据
    # -------------------------------------------------------------------------

    def _load_local_snapshot(self, date_str: Optional[str] = None) -> Optional[pd.DataFrame]:
        """加载本地parquet快照"""
        if not self.enable_local or not self.local_dir.exists():
            return None

        date_str = date_str or datetime.now().strftime("%Y%m%d")
        year, month, day = date_str[:4], date_str[4:6], date_str[6:]

        paths = [
            self.local_dir / year / month / day / f"{date_str}.parquet",
            self.local_dir / f"{date_str}.parquet",
        ]

        for path in paths:
            if path.exists():
                try:
                    df = pd.read_parquet(path)
                    self._stats["local_hits"] += 1
                    print(f"[DataProvider] L1本地快照命中: {path}")
                    return df
                except Exception as e:
                    print(f"[DataProvider] L1本地快照读取失败: {e}")
                    continue

        return None

    def _load_local_history(self, code: str, num: int = 500) -> Optional[pd.DataFrame]:
        """加载本地历史K线数据"""
        history_dir = self.local_dir / "history"
        if not history_dir.exists():
            return None

        code_clean = code.lower().replace("sh", "").replace("sz", "").replace(".", "")
        path = history_dir / f"{code_clean}.parquet"
        if path.exists():
            try:
                df = pd.read_parquet(path)
                if len(df) >= num:
                    self._stats["local_hits"] += 1
                    return df.tail(num).reset_index(drop=True)
            except Exception:
                pass
        return None

    def _load_local_kline(self, code: str, period: str = "day") -> Optional[pd.DataFrame]:
        """加载本地特定周期K线"""
        kline_dir = self.local_dir / "kline" / period
        if not kline_dir.exists():
            return None

        code_clean = code.lower().replace("sh", "").replace("sz", "").replace(".", "")
        path = kline_dir / f"{code_clean}.parquet"
        if path.exists():
            try:
                df = pd.read_parquet(path)
                self._stats["local_hits"] += 1
                return df
            except Exception:
                pass
        return None

    # -------------------------------------------------------------------------
    # L2: 缓存数据
    # -------------------------------------------------------------------------

    def _cache_key(self, method: str, **kwargs) -> str:
        """生成缓存键"""
        param_str = json.dumps(kwargs, sort_keys=True, default=str)
        raw = f"{method}:{param_str}"
        return hashlib.md5(raw.encode()).hexdigest()

    def _load_cache(self, cache_key: str, ttl: int = 60) -> Optional[Any]:
        """加载缓存（内存+磁盘）"""
        if not self.enable_cache:
            return None

        # 内存缓存
        if cache_key in self._mem_cache:
            data, ts = self._mem_cache[cache_key]
            if time.time() - ts < ttl:
                self._stats["cache_hits"] += 1
                return data
            del self._mem_cache[cache_key]

        # 磁盘缓存
        path = self.cache_dir / f"{cache_key}.pkl"
        if path.exists():
            mtime = path.stat().st_mtime
            if time.time() - mtime < ttl:
                try:
                    with open(path, "rb") as f:
                        data = pickle.load(f)
                    self._mem_cache[cache_key] = (data, time.time())
                    self._stats["cache_hits"] += 1
                    return data
                except Exception:
                    pass
            else:
                path.unlink(missing_ok=True)

        return None

    def _save_cache(self, cache_key: str, data: Any):
        """保存缓存（内存+磁盘）"""
        if not self.enable_cache:
            return

        self._mem_cache[cache_key] = (data, time.time())
        path = self.cache_dir / f"{cache_key}.pkl"
        try:
            with open(path, "wb") as f:
                pickle.dump(data, f)
        except Exception as e:
            print(f"[DataProvider] 缓存写入失败: {e}")

    # -------------------------------------------------------------------------
    # L3: 在线数据
    # -------------------------------------------------------------------------

    def _fetch_online(self, method: str, **kwargs) -> Optional[Any]:
        """获取在线数据"""
        if not self.enable_online:
            return None

        try:
            if method == "realtime_quotes":
                df = self.online.get_realtime_quotes(kwargs.get("codes", []))
            elif method == "index_quotes":
                df = self.online.get_index_quotes()
            elif method == "etf_quotes":
                df = self.online.get_etf_quotes(kwargs.get("etf_codes"))
            elif method == "daily_kline":
                df = self.online.get_daily_kline(
                    kwargs.get("code"), kwargs.get("num", 500), kwargs.get("fq", 1)
                )
            elif method == "minute_trends":
                df = self.online.get_minute_trends(
                    kwargs.get("code"), kwargs.get("num", 256))
            elif method == "sector_heatmap":
                df = self.online.sector_heatmap(kwargs.get("codes", []))
            else:
                return None

            if df is not None and not (isinstance(df, pd.DataFrame) and df.empty):
                self._stats["online_hits"] += 1
                return df
        except Exception as e:
            print(f"[DataProvider] L3在线数据获取失败: {e}")

        return None

    # -------------------------------------------------------------------------
    # L4: pytdx 兜底
    # -------------------------------------------------------------------------

    def _init_tdx_client(self) -> bool:
        """初始化pytdx客户端（带连接健康检查）"""
        if not self.enable_pytdx:
            return False

        # 如果已有连接，先测试是否可用
        if self._tdx_client is not None:
            try:
                self._tdx_client.get_security_count(Market.SH)
                return True
            except Exception:
                # 连接已断开，强制重置
                self._tdx_client = None
                self._tdx_host = None

        # 重新建立连接
        try:
            from easy_tdx.transport.sync import KNOWN_HOSTS

            best_host = None
            best_time = float('inf')
            for host in KNOWN_HOSTS[:10]:
                port = 7709
                try:
                    import socket
                    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    s.settimeout(2)
                    start = time.time()
                    s.connect((host, port))
                    latency = (time.time() - start) * 1000
                    s.close()
                    if latency < best_time:
                        best_time = latency
                        best_host = (host, port)
                except Exception:
                    continue

            if best_host:
                self._tdx_host = best_host
                self._tdx_client = TdxClient(best_host[0])
                self._tdx_client.connect()
                print(f"[DataProvider] L4 pytdx 连接成功: {best_host[0]}:{best_host[1]} ({best_time:.0f}ms)")
                return True
        except Exception as e:
            print(f"[DataProvider] L4 pytdx 初始化失败: {e}")

        return False

    def _to_market_code(self, code: str) -> Tuple[Market, str]:
        """将代码转换为 (Market, pure_code)"""
        code = code.strip().lower().replace(".", "")
        if code.startswith("sh"):
            return Market.SH, code[2:]
        elif code.startswith("sz"):
            return Market.SZ, code[2:]
        elif code.startswith("bj"):
            return Market.BJ, code[2:]
        elif code.startswith("6"):
            return Market.SH, code
        elif code.startswith(("0", "3")):
            return Market.SZ, code
        elif code.startswith(("8", "4")):
            return Market.BJ, code
        return Market.SH, code

    def _fetch_pytdx(self, method: str, **kwargs) -> Optional[Any]:
        """pytdx兜底获取 - 覆盖所有数据类型"""
        if not self.enable_pytdx or not self._init_tdx_client():
            return None

        # 请求间隔，避免服务器断开
        time.sleep(0.3)

        try:
            # ========== 1. 实时行情 ==========
            if method == "realtime_quotes":
                codes = kwargs.get("codes", [])
                results = []
                for code in codes[:80]:
                    market, pure = self._to_market_code(code)
                    quotes = self._tdx_client.get_security_quotes(market, pure)
                    if quotes is not None and not quotes.empty:
                        q = quotes.iloc[0]
                        results.append({
                            "code": code,
                            "price": q.price,
                            "pre_close": q.pre_close,
                            "open": q.open,
                            "high": q.high,
                            "low": q.low,
                            "volume": q.vol,
                            "cur_vol": q.cur_vol,
                            "amount": q.amount,
                            "s_vol": q.s_vol,
                            "b_vol": q.b_vol,
                            "bid1": q.bid1, "bid_vol1": q.bid_vol1,
                            "bid2": q.bid2, "bid_vol2": q.bid_vol2,
                            "bid3": q.bid3, "bid_vol3": q.bid_vol3,
                            "bid4": q.bid4, "bid_vol4": q.bid_vol4,
                            "bid5": q.bid5, "bid_vol5": q.bid_vol5,
                            "ask1": q.ask1, "ask_vol1": q.ask_vol1,
                            "ask2": q.ask2, "ask_vol2": q.ask_vol2,
                            "ask3": q.ask3, "ask_vol3": q.ask_vol3,
                            "ask4": q.ask4, "ask_vol4": q.ask_vol4,
                            "ask5": q.ask5, "ask_vol5": q.ask_vol5,
                            "rise_speed": q.rise_speed,
                            "limit_up": q.limit_up,
                            "limit_down": q.limit_down,
                            "server_time": q.server_time,
                            "trading_status": q.trading_status,
                        })
                if results:
                    self._stats["pytdx_hits"] += 1
                    return pd.DataFrame(results)

            # ========== 2. 历史K线 ==========
            elif method == "daily_kline":
                code = kwargs.get("code", "")
                num = kwargs.get("num", 500)
                market, pure = self._to_market_code(code)
                bars = self._tdx_client.get_security_bars(
                    market, pure, KlineCategory.DAY, 0, min(num, 800)
                )
                if bars is not None and not bars.empty:
                    self._stats["pytdx_hits"] += 1
                    return bars.rename(columns={"vol": "volume"})

            elif method == "kline":
                code = kwargs.get("code", "")
                period = kwargs.get("period", "day")
                num = kwargs.get("num", 800)
                market, pure = self._to_market_code(code)
                cat = KLINE_PERIOD_MAP.get(period, KlineCategory.DAY)
                bars = self._tdx_client.get_security_bars(market, pure, cat, 0, min(num, 800))
                if bars is not None and not bars.empty:
                    self._stats["pytdx_hits"] += 1
                    return bars.rename(columns={"vol": "volume"})

            elif method == "index_bars":
                code = kwargs.get("code", "")
                period = kwargs.get("period", "day")
                num = kwargs.get("num", 800)
                market, pure = self._to_market_code(code)
                cat = KLINE_PERIOD_MAP.get(period, KlineCategory.DAY)
                bars = self._tdx_client.get_index_bars(market, pure, cat, 0, min(num, 800))
                if bars is not None and not bars.empty:
                    self._stats["pytdx_hits"] += 1
                    return bars.rename(columns={"vol": "volume"})

            # ========== 3. 分时数据 ==========
            elif method == "minute_trends":
                code = kwargs.get("code", "")
                market, pure = self._to_market_code(code)
                data = self._tdx_client.get_minute_time_data(market, pure)
                if data is not None and not data.empty:
                    data = data.rename(columns={"price": "price", "vol": "volume"})
                    data["datetime"] = datetime.now().strftime("%Y-%m-%d") + " " + data.index.astype(str)
                    self._stats["pytdx_hits"] += 1
                    return data

            elif method == "history_minute":
                code = kwargs.get("code", "")
                date = kwargs.get("date", int(datetime.now().strftime("%Y%m%d")))
                market, pure = self._to_market_code(code)
                data = self._tdx_client.get_history_minute_time_data(market, pure, date)
                if data is not None and not data.empty:
                    data = data.rename(columns={"price": "price", "vol": "volume"})
                    self._stats["pytdx_hits"] += 1
                    return data

            # ========== 4. 逐笔成交 ==========
            elif method == "transaction":
                code = kwargs.get("code", "")
                start = kwargs.get("start", 0)
                count = kwargs.get("count", 800)
                market, pure = self._to_market_code(code)
                data = self._tdx_client.get_transaction_data(market, pure, start, count)
                if data is not None and not data.empty:
                    data["buyorsell_name"] = data["buyorsell"].map({
                        0: "买盘", 1: "卖盘", 2: "中性", 8: "集合竞价"
                    })
                    self._stats["pytdx_hits"] += 1
                    return data

            elif method == "history_transaction":
                code = kwargs.get("code", "")
                date = kwargs.get("date", int(datetime.now().strftime("%Y%m%d")))
                start = kwargs.get("start", 0)
                count = kwargs.get("count", 800)
                market, pure = self._to_market_code(code)
                data = self._tdx_client.get_history_transaction_data(market, pure, date, start, count)
                if data is not None and not data.empty:
                    data["buyorsell_name"] = data["buyorsell"].map({
                        0: "买盘", 1: "卖盘", 2: "中性", 8: "集合竞价"
                    })
                    self._stats["pytdx_hits"] += 1
                    return data

            # ========== 5. 除权除息 ==========
            elif method == "xdxr":
                code = kwargs.get("code", "")
                market, pure = self._to_market_code(code)
                data = self._tdx_client.get_xdxr_info(market, pure)
                if data is not None and not data.empty:
                    # pytdx 已返回 date 列（datetime 类型），无需拼接
                    data["category_name"] = data["category"].map(XDXR_CATEGORY_MAP)
                    self._stats["pytdx_hits"] += 1
                    return data

            # ========== 6. 财务数据 ==========
            elif method == "finance":
                code = kwargs.get("code", "")
                market, pure = self._to_market_code(code)
                data = self._tdx_client.get_finance_info(market, pure)
                if data is not None and not data.empty:
                    # 字段中文映射
                    field_map = {
                        "liutong_guben": "流通股本",
                        "zong_guben": "总股本",
                        "guojia_gu": "国家股",
                        "faqiren_faren_gu": "发起人法人股",
                        "faren_gu": "法人股",
                        "b_gu": "B股",
                        "h_gu": "H股",
                        "zhigong_gu": "职工股",
                        "zong_zichan": "总资产",
                        "liudong_zichan": "流动资产",
                        "guding_zichan": "固定资产",
                        "wuxing_zichan": "无形资产",
                        "gudong_renshu": "股东人数",
                        "liudong_fuzhai": "流动负债",
                        "changqi_fuzhai": "长期负债",
                        "ziben_gongjijin": "资本公积金",
                        "jing_zichan": "净资产",
                        "zhuying_shouru": "主营收入",
                        "zhuying_lirun": "主营利润",
                        "yingshou_zhangkuan": "应收账款",
                        "yingye_lirun": "营业利润",
                        "touzi_shouyu": "投资收益",
                        "jingying_xianjinliu": "经营现金流",
                        "zong_xianjinliu": "总现金流",
                        "cunhuo": "存货",
                        "lirun_zonghe": "利润总和",
                        "shuihou_lirun": "税后利润",
                        "jing_lirun": "净利润",
                        "weifen_lirun": "未分利润",
                        "meigujing_zichan": "每股净资产",
                    }
                    data = data.rename(columns=field_map)
                    self._stats["pytdx_hits"] += 1
                    return data

            # ========== 7. 板块数据 ==========
            elif method == "block":
                filename = kwargs.get("filename", "block_zs.dat")
                data = self._tdx_client.get_block_info(filename)
                if data is not None and not data.empty:
                    self._stats["pytdx_hits"] += 1
                    return data

            # ========== 8. 资金流向 ==========
            elif method == "fund_flow":
                code = kwargs.get("code", "")
                market, pure = self._to_market_code(code)
                data = self._tdx_client.get_fund_flow(market, pure)
                if data is not None and not data.empty:
                    self._stats["pytdx_hits"] += 1
                    return data

            elif method == "history_fund_flow":
                code = kwargs.get("code", "")
                market, pure = self._to_market_code(code)
                data = self._tdx_client.get_history_fund_flow(market, pure)
                if data is not None and not data.empty:
                    self._stats["pytdx_hits"] += 1
                    return data

            # ========== 9. 市场统计 ==========
            elif method == "market_stat":
                # get_market_stat() 不接受参数，返回全市场统计
                data = self._tdx_client.get_market_stat()
                if data is not None and not data.empty:
                    self._stats["pytdx_hits"] += 1
                    return data

            # ========== 10. 股票列表 ==========
            elif method == "security_list":
                market = kwargs.get("market", Market.SH)
                start = kwargs.get("start", 0)
                data = self._tdx_client.get_security_list(market, start)
                if data is not None and not data.empty:
                    self._stats["pytdx_hits"] += 1
                    return data

            elif method == "security_count":
                market = kwargs.get("market", Market.SH)
                count = self._tdx_client.get_security_count(market)
                return count

            # ========== 11. 公司信息 ==========
            elif method == "company_info_category":
                code = kwargs.get("code", "")
                market, pure = self._to_market_code(code)
                data = self._tdx_client.get_company_info_category(market, pure)
                if data is not None and not data.empty:
                    self._stats["pytdx_hits"] += 1
                    return data

            elif method == "company_info_content":
                code = kwargs.get("code", "")
                filename = kwargs.get("filename", "")
                start = kwargs.get("start", 0)
                length = kwargs.get("length", 0)
                market, pure = self._to_market_code(code)
                data = self._tdx_client.get_company_info_content(market, pure, filename, start, length)
                if data is not None:
                    self._stats["pytdx_hits"] += 1
                    return data

            # ========== 12. 价格限制 ==========
            elif method == "price_limits":
                code = kwargs.get("code", "")
                market, pure = self._to_market_code(code)
                data = self._tdx_client.get_price_limits(market, pure)
                if data is not None and not data.empty:
                    self._stats["pytdx_hits"] += 1
                    return data

        except Exception as e:
            print(f"[DataProvider] L4 pytdx 获取失败 [{method}]: {e}")
            self._tdx_client = None
            self._tdx_host = None

        return None

    # -------------------------------------------------------------------------
    # 统一获取接口（四层降级）
    # -------------------------------------------------------------------------

    def _fetch_with_fallback(self, method: str, ttl_key: str = "realtime", **kwargs) -> Optional[Any]:
        """四层降级获取数据"""
        cache_key = self._cache_key(method, **kwargs)
        ttl = CACHE_TTL.get(ttl_key, 60)

        # L1: 本地快照（仅对全市场快照类数据）
        if method in ("realtime_quotes", "index_quotes", "etf_quotes", "sector_heatmap"):
            df = self._load_local_snapshot()
            if df is not None and not df.empty:
                codes = kwargs.get("codes", [])
                if codes and "code" in df.columns:
                    df = df[df["code"].isin(codes)]
                return df

        # L1: 本地K线
        if method == "kline":
            df = self._load_local_kline(kwargs.get("code", ""), kwargs.get("period", "day"))
            if df is not None and not df.empty:
                return df

        # L2: 缓存
        cached = self._load_cache(cache_key, ttl=ttl)
        if cached is not None:
            return cached

        # L3: 在线数据
        df = self._fetch_online(method, **kwargs)
        if df is not None and not (isinstance(df, pd.DataFrame) and df.empty):
            self._save_cache(cache_key, df)
            return df

        # L4: pytdx 兜底
        self._stats["fallbacks"] += 1
        df = self._fetch_pytdx(method, **kwargs)
        if df is not None and not (isinstance(df, pd.DataFrame) and df.empty):
            self._save_cache(cache_key, df)
            return df

        self._stats["failures"] += 1
        print(f"[DataProvider] 四层全部失败: {method} {kwargs}")
        return None

    # -------------------------------------------------------------------------
    # 便捷接口 - 基础行情
    # -------------------------------------------------------------------------

    def get_realtime_quotes(self, codes: List[str]) -> pd.DataFrame:
        """获取实时行情（四层降级）"""
        result = self._fetch_with_fallback("realtime_quotes", codes=codes, ttl_key="realtime")
        return result if result is not None else pd.DataFrame()

    def get_index_quotes(self) -> pd.DataFrame:
        """获取核心指数快照"""
        result = self._fetch_with_fallback("index_quotes", ttl_key="index")
        return result if result is not None else pd.DataFrame()

    def get_etf_quotes(self, etf_codes: Optional[List[str]] = None) -> pd.DataFrame:
        """获取宽基ETF行情"""
        result = self._fetch_with_fallback("etf_quotes", etf_codes=etf_codes, ttl_key="etf")
        return result if result is not None else pd.DataFrame()

    def get_stock_quotes(self, codes: List[str]) -> pd.DataFrame:
        """获取个股实时行情"""
        return self.get_realtime_quotes(codes)

    # -------------------------------------------------------------------------
    # 便捷接口 - K线数据
    # -------------------------------------------------------------------------

    def get_daily_kline(self, code: str, num: int = 500, fq: int = 1) -> pd.DataFrame:
        """获取历史日K线（四层降级）"""
        local = self._load_local_history(code, num=num)
        if local is not None:
            return local

        result = self._fetch_with_fallback(
            "daily_kline", code=code, num=num, fq=fq, ttl_key="kline"
        )
        return result if result is not None else pd.DataFrame()

    def get_kline(self, code: str, period: str = "day", num: int = 800) -> pd.DataFrame:
        """
        获取任意周期K线

        Args:
            code: 股票代码
            period: 周期，可选 1min/5min/15min/30min/60min/day/week/month/season/year
            num: 获取条数
        """
        result = self._fetch_with_fallback(
            "kline", code=code, period=period, num=num, ttl_key="kline"
        )
        return result if result is not None else pd.DataFrame()

    def get_index_bars(self, code: str, period: str = "day", num: int = 800) -> pd.DataFrame:
        """获取指数K线"""
        result = self._fetch_with_fallback(
            "index_bars", code=code, period=period, num=num, ttl_key="kline"
        )
        return result if result is not None else pd.DataFrame()

    # -------------------------------------------------------------------------
    # 便捷接口 - 分时数据
    # -------------------------------------------------------------------------

    def get_minute_trends(self, code: str, num: int = 256) -> pd.DataFrame:
        """获取当日1分钟分时"""
        result = self._fetch_with_fallback(
            "minute_trends", code=code, num=num, ttl_key="trends"
        )
        return result if result is not None else pd.DataFrame()

    def get_history_minute(self, code: str, date: int) -> pd.DataFrame:
        """获取历史分时数据"""
        result = self._fetch_with_fallback(
            "history_minute", code=code, date=date, ttl_key="trends"
        )
        return result if result is not None else pd.DataFrame()

    # -------------------------------------------------------------------------
    # 便捷接口 - 逐笔成交
    # -------------------------------------------------------------------------

    def get_transaction(self, code: str, start: int = 0, count: int = 800) -> pd.DataFrame:
        """获取当日逐笔成交"""
        result = self._fetch_with_fallback(
            "transaction", code=code, start=start, count=count, ttl_key="transaction"
        )
        return result if result is not None else pd.DataFrame()

    def get_history_transaction(self, code: str, date: int, start: int = 0, count: int = 800) -> pd.DataFrame:
        """获取历史逐笔成交"""
        result = self._fetch_with_fallback(
            "history_transaction", code=code, date=date, start=start, count=count, ttl_key="transaction"
        )
        return result if result is not None else pd.DataFrame()

    # -------------------------------------------------------------------------
    # 便捷接口 - 除权除息
    # -------------------------------------------------------------------------

    def get_xdxr(self, code: str) -> pd.DataFrame:
        """获取除权除息数据"""
        result = self._fetch_with_fallback("xdxr", code=code, ttl_key="xdxr")
        return result if result is not None else pd.DataFrame()

    # -------------------------------------------------------------------------
    # 便捷接口 - 财务数据
    # -------------------------------------------------------------------------

    def get_finance(self, code: str) -> pd.DataFrame:
        """获取财务数据"""
        result = self._fetch_with_fallback("finance", code=code, ttl_key="finance")
        return result if result is not None else pd.DataFrame()

    # -------------------------------------------------------------------------
    # 便捷接口 - 板块数据
    # -------------------------------------------------------------------------

    def get_block(self, filename: str = "block_zs.dat") -> pd.DataFrame:
        """获取板块成分数据"""
        result = self._fetch_with_fallback("block", filename=filename, ttl_key="block")
        return result if result is not None else pd.DataFrame()

    def get_all_blocks(self) -> Dict[str, pd.DataFrame]:
        """获取所有板块数据"""
        block_files = {
            "index": "block_zs.dat",
            "concept": "block_gn.dat",
            "style": "block_fg.dat",
            "industry": "block_yjhy.dat",
        }
        results = {}
        for name, filename in block_files.items():
            df = self.get_block(filename)
            if not df.empty:
                results[name] = df
        return results

    # -------------------------------------------------------------------------
    # 便捷接口 - 资金流向
    # -------------------------------------------------------------------------

    def get_fund_flow(self, code: str) -> pd.DataFrame:
        """获取资金流向"""
        result = self._fetch_with_fallback("fund_flow", code=code, ttl_key="fundflow")
        return result if result is not None else pd.DataFrame()

    def get_history_fund_flow(self, code: str) -> pd.DataFrame:
        """获取历史资金流向"""
        result = self._fetch_with_fallback("history_fund_flow", code=code, ttl_key="fundflow")
        return result if result is not None else pd.DataFrame()

    # -------------------------------------------------------------------------
    # 便捷接口 - 市场统计
    # -------------------------------------------------------------------------

    def get_market_stat(self, market: Market = Market.SH) -> pd.DataFrame:
        """获取市场统计"""
        result = self._fetch_with_fallback("market_stat", market=market, ttl_key="market_stat")
        return result if result is not None else pd.DataFrame()

    # -------------------------------------------------------------------------
    # 便捷接口 - 股票列表
    # -------------------------------------------------------------------------

    def get_security_list(self, market: Market = Market.SH, start: int = 0) -> pd.DataFrame:
        """获取股票列表"""
        result = self._fetch_with_fallback("security_list", market=market, start=start, ttl_key="security_list")
        return result if result is not None else pd.DataFrame()

    def get_security_count(self, market: Market = Market.SH) -> int:
        """获取证券数量"""
        result = self._fetch_with_fallback("security_count", market=market, ttl_key="security_list")
        return result if result is not None else 0

    # -------------------------------------------------------------------------
    # 便捷接口 - 公司信息
    # -------------------------------------------------------------------------

    def get_company_info_category(self, code: str) -> pd.DataFrame:
        """获取公司信息目录"""
        result = self._fetch_with_fallback("company_info_category", code=code, ttl_key="finance")
        return result if result is not None else pd.DataFrame()

    # -------------------------------------------------------------------------
    # 便捷接口 - 价格限制
    # -------------------------------------------------------------------------

    def get_price_limits(self, code: str) -> pd.DataFrame:
        """获取涨跌停价格"""
        result = self._fetch_with_fallback("price_limits", code=code, ttl_key="realtime")
        return result if result is not None else pd.DataFrame()

    # -------------------------------------------------------------------------
    # 综合接口
    # -------------------------------------------------------------------------

    def get_all_market_data(self) -> Dict[str, pd.DataFrame]:
        """获取全市场核心数据（综合）"""
        print("=" * 60)
        print("[DataProvider] 四层数据获取策略启动")
        print("  L1: 本地快照 → L2: 缓存 → L3: 在线API → L4: pytdx兜底")
        print("=" * 60)

        result = {
            "index": self.get_index_quotes(),
            "etf": self.get_etf_quotes(),
            "stocks": self.get_realtime_quotes([
                "sh600519", "sh601127", "sh601398", "sh601288",
                "sz000001", "sz300750", "sz002594", "sz000858",
                "sh600036", "sh600900", "sh601899", "sh601012",
            ]),
        }

        for k, v in result.items():
            source = "✓" if not v.empty else "✗"
            print(f"  {source} {k}: {len(v)} 条")

        self.print_stats()
        return result

    # -------------------------------------------------------------------------
    # 盘后补全工作流
    # -------------------------------------------------------------------------

    def post_market_complete(self, watchlist: List[str], save_dir: Optional[str] = None) -> Dict[str, Any]:
        """
        盘后数据补全工作流

        补全以下数据类型：
        1. 历史K线（日/周/月）
        2. 除权除息
        3. 财务数据
        4. 板块成分
        5. 资金流向
        6. 逐笔成交
        7. 市场统计

        Args:
            watchlist: 观察清单股票代码
            save_dir: 保存目录，默认 LOCAL_DATA_DIR/post_market/YYYYMMDD

        Returns:
            补全结果字典
        """
        date_str = datetime.now().strftime("%Y%m%d")
        save_dir = Path(save_dir or self.local_dir / "post_market" / date_str)
        save_dir.mkdir(parents=True, exist_ok=True)

        print("=" * 60)
        print(f"[DataProvider] 盘后数据补全: {date_str}")
        print("=" * 60)

        results = {
            "date": date_str,
            "watchlist": watchlist,
            "data": {},
            "saved_files": [],
        }

        # 1. 历史K线补全
        print("\n[1/7] 补全历史K线...")
        from parquet_utils import save_parquet
        for code in watchlist:
            for period in ["day", "week", "month"]:
                df = self.get_kline(code, period=period, num=500)
                if not df.empty:
                    key = f"kline_{period}_{code}"
                    results["data"][key] = df
                    filepath = save_dir / f"kline_{period}_{code.replace('.', '_')}.parquet"
                    save_parquet(df, filepath, compression='zstd')
                    results["saved_files"].append(str(filepath))
            time.sleep(0.2)

        # 2. 除权除息
        print("\n[2/7] 补全除权除息...")
        for code in watchlist[:10]:  # 限制数量
            df = self.get_xdxr(code)
            if not df.empty:
                key = f"xdxr_{code}"
                results["data"][key] = df
            time.sleep(0.1)

        # 3. 财务数据
        print("\n[3/7] 补全财务数据...")
        for code in watchlist[:10]:
            df = self.get_finance(code)
            if not df.empty:
                key = f"finance_{code}"
                results["data"][key] = df
            time.sleep(0.1)

        # 4. 板块数据
        print("\n[4/7] 补全板块数据...")
        from parquet_utils import save_parquet
        blocks = self.get_all_blocks()
        for name, df in blocks.items():
            key = f"block_{name}"
            results["data"][key] = df
            filepath = save_dir / f"block_{name}.parquet"
            save_parquet(df, filepath, compression='zstd')
            results["saved_files"].append(str(filepath))

        # 5. 资金流向
        print("\n[5/7] 补全资金流向...")
        for code in watchlist[:5]:
            df = self.get_fund_flow(code)
            if not df.empty:
                key = f"fundflow_{code}"
                results["data"][key] = df
            time.sleep(0.1)

        # 6. 逐笔成交
        print("\n[6/7] 补全逐笔成交...")
        for code in watchlist[:3]:
            df = self.get_transaction(code)
            if not df.empty:
                key = f"transaction_{code}"
                results["data"][key] = df
            time.sleep(0.1)

        # 7. 市场统计
        print("\n[7/7] 补全市场统计...")
        for market in [Market.SH, Market.SZ]:
            df = self.get_market_stat(market)
            if not df.empty:
                key = f"market_stat_{market.name}"
                results["data"][key] = df

        # 保存汇总
        summary_path = save_dir / "summary.json"
        with open(summary_path, "w", encoding="utf-8") as f:
            json.dump({
                "date": date_str,
                "watchlist": watchlist,
                "data_types": list(results["data"].keys()),
                "saved_files": results["saved_files"],
            }, f, ensure_ascii=False, indent=2)

        print(f"\n[DataProvider] 盘后补全完成，保存至: {save_dir}")
        print(f"  共补全 {len(results['data'])} 个数据类型")
        print(f"  共保存 {len(results['saved_files'])} 个文件")

        return results

    # -------------------------------------------------------------------------
    # 统计与诊断
    # -------------------------------------------------------------------------

    def print_stats(self):
        """打印数据获取统计"""
        print("\n[DataProvider] 数据获取统计:")
        print(f"  L1本地快照命中: {self._stats['local_hits']}")
        print(f"  L2缓存命中:     {self._stats['cache_hits']}")
        print(f"  L3在线获取:     {self._stats['online_hits']}")
        print(f"  L4 pytdx兜底:   {self._stats['pytdx_hits']}")
        print(f"  降级次数:       {self._stats['fallbacks']}")
        print(f"  失败次数:       {self._stats['failures']}")

    def get_stats(self) -> Dict[str, int]:
        """获取统计字典"""
        return self._stats.copy()

    def clear_cache(self):
        """清除所有缓存"""
        self._mem_cache.clear()
        for f in self.cache_dir.glob("*.pkl"):
            f.unlink(missing_ok=True)
        print("[DataProvider] 缓存已清除")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """上下文管理器退出时关闭pytdx连接"""
        if self._tdx_client is not None:
            try:
                self._tdx_client.disconnect()
            except Exception:
                pass
            finally:
                self._tdx_client = None
        return False


# =============================================================================
# 便捷函数
# =============================================================================

def get_data_provider(**kwargs) -> DataProvider:
    """工厂函数：获取DataProvider实例"""
    return DataProvider(**kwargs)


# =============================================================================
# 测试入口
# =============================================================================

if __name__ == "__main__":
    print("=" * 70)
    print("四层数据获取策略测试 v2.1")
    print("=" * 70)

    provider = DataProvider()

    # 测试1: 基础行情
    print("\n【测试1】基础行情")
    df = provider.get_index_quotes()
    print(f"  指数: {len(df)} 条")

    df = provider.get_realtime_quotes(["sh600519", "sz000001"])
    print(f"  个股: {len(df)} 条")

    # 测试2: K线
    print("\n【测试2】历史K线")
    df = provider.get_daily_kline("sh600519", num=5)
    print(f"  日K: {len(df)} 条")

    # 测试3: 盘后补全
    print("\n【测试3】盘后补全")
    results = provider.post_market_complete(
        watchlist=["sh600519", "sz000001", "sz300750"],
    )
    print(f"  补全数据类型: {len(results['data'])}")

    provider.print_stats()
    print("\n测试完成")
