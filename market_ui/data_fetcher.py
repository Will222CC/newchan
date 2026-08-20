#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
data_fetcher.py - A股多数据源统一获取模块 (v2.0)
====================================================
四层数据获取策略：
  L1: 本地快照 parquet
  L2: 内存/磁盘缓存
  L3: 在线API (腾讯/新浪/东财)
  L4: pytdx 兜底 (通达信服务器/本地文件)

向后兼容：保留 DataFetcher 类名和接口，内部使用 DataProvider
"""

import sys
sys.path.insert(0, '/mnt/agents/output')

from typing import List, Dict, Optional
import pandas as pd

# 导入四层数据获取器
from market_analyzer.data.data_provider import DataProvider


class DataFetcher:
    """
    A股数据统一获取器 (v2.0)
    ========================
    向后兼容接口，内部使用 DataProvider 四层降级策略

    使用示例:
        fetcher = DataFetcher()
        data = fetcher.get_all_market_data()
    """

    def __init__(self, timeout: int = 15):
        """
        Args:
            timeout: 在线请求超时（秒）
        """
        self._provider = DataProvider(
            enable_local=True,    # L1: 本地快照
            enable_cache=True,    # L2: 缓存
            enable_online=True,   # L3: 在线API
            enable_pytdx=True,    # L4: pytdx兜底
            timeout=timeout,
        )
        self._today = pd.Timestamp.now().strftime("%Y-%m-%d")

    # -------------------------------------------------------------------------
    # 向后兼容接口
    # -------------------------------------------------------------------------

    def get_batch_quotes(self, codes: List[str]) -> pd.DataFrame:
        """批量获取实时行情（向后兼容）"""
        return self._provider.get_realtime_quotes(codes)

    def get_index_quotes(self) -> pd.DataFrame:
        """获取核心指数快照"""
        return self._provider.get_index_quotes()

    def get_etf_quotes(self, etf_codes: Optional[List[str]] = None) -> pd.DataFrame:
        """获取重点ETF行情"""
        return self._provider.get_etf_quotes(etf_codes)

    def get_stock_quotes(self, stock_codes: List[str]) -> pd.DataFrame:
        """获取个股实时行情"""
        return self._provider.get_realtime_quotes(stock_codes)

    def get_all_market_data(self) -> Dict[str, pd.DataFrame]:
        """获取全市场核心数据"""
        print("[DataFetcher] 正在获取市场数据 (四层降级策略)...")
        result = self._provider.get_all_market_data()
        return result

    # -------------------------------------------------------------------------
    # v2.0 新增接口（直接暴露 DataProvider 能力）
    # -------------------------------------------------------------------------

    def get_daily_kline(self, code: str, num: int = 500, fq: int = 1) -> pd.DataFrame:
        """获取历史日K线（四层降级）"""
        return self._provider.get_daily_kline(code, num=num, fq=fq)

    def get_minute_trends(self, code: str, num: int = 256) -> pd.DataFrame:
        """获取当日1分钟分时"""
        return self._provider.get_minute_trends(code, num=num)

    def sector_heatmap(self, codes: List[str]) -> pd.DataFrame:
        """板块热力扫描"""
        return self._provider.sector_heatmap(codes)

    def get_stats(self) -> Dict:
        """获取数据获取统计"""
        return self._provider.get_stats()

    def clear_cache(self):
        """清除缓存"""
        self._provider.clear_cache()

    # -------------------------------------------------------------------------
    # 上下文管理器
    # -------------------------------------------------------------------------

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """退出时自动关闭pytdx连接"""
        if self._provider is not None:
            try:
                self._provider.__exit__(exc_type, exc_val, exc_tb)
            except Exception:
                pass
        return False


# =============================================================================
# 测试入口
# =============================================================================

if __name__ == "__main__":
    print("=" * 60)
    print("DataFetcher v2.0 - 四层数据获取策略测试")
    print("=" * 60)

    with DataFetcher() as fetcher:
        data = fetcher.get_all_market_data()

        print("\n=== 指数 ===")
        if not data["index"].empty:
            cols = [c for c in ["name", "price", "change_pct", "amount"] if c in data["index"].columns]
            print(data["index"][cols].to_string(index=False))

        print("\n=== ETF ===")
        if not data["etf"].empty:
            cols = [c for c in ["name", "price", "change_pct"] if c in data["etf"].columns]
            print(data["etf"][cols].to_string(index=False))

        print("\n=== 统计 ===")
        stats = fetcher.get_stats()
        for k, v in stats.items():
            print(f"  {k}: {v}")
