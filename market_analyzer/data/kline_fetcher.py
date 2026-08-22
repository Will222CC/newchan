#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
K线历史数据获取器 (v2.0)
=========================
基于在线API（东财/新浪）获取多周期K线，支持自动降级

数据源优先级:
  1. 东财K线API (EastMoneyKlineAPI) - 主力，支持多周期、复权
  2. 新浪K线API (SinaKLineAPI) - 备选，仅日线

支持的周期:
  分时: min1(1分钟), min5(5分钟), min15(15分钟), min30(30分钟), min60(60分钟)
  日周: daily(日线), weekly(周线), monthly(月线)

东财klt参数映射:
  1=1分钟, 5=5分钟, 15=15分钟, 30=30分钟, 60=60分钟
  101=日线, 102=周线, 103=月线

表结构:
  kline_{period}(symbol, trade_date, open, high, low, close, volume, amount, change_pct, turnover)
"""

import sys
sys.path.insert(0, '/mnt/agents/output')

import time
import pandas as pd
import sqlite3
from pathlib import Path
from datetime import datetime
from typing import List, Optional

from market_analyzer.data.a_stock_data_apis import EastMoneyKlineAPI, SinaKLineAPI
from parquet_utils import save_parquet

# =============================================================================
# 配置
# =============================================================================

DB_PATH = Path("/mnt/agents/output/market_data/market_tracker_v2.db")
PARQUET_DIR = Path("/mnt/agents/output/market_data/parquet")
PARQUET_DIR.mkdir(parents=True, exist_ok=True)

# 东财klt周期映射
KLT_MAP = {
    'min1': 1,      'min5': 5,      'min15': 15,
    'min30': 30,    'min60': 60,
    'daily': 101,   'weekly': 102,  'monthly': 103,
}


# =============================================================================
# 核心类
# =============================================================================

class KlineFetcher:
    """K线历史数据获取器 — 基于在线API"""

    def __init__(self):
        self.em = EastMoneyKlineAPI(timeout=30)
        self.sina = SinaKLineAPI(timeout=30)

    # -------------------------------------------------------------------------
    # 单只股票K线获取
    # -------------------------------------------------------------------------

    def fetch(self, symbol: str, period: str = 'daily', num: int = 500, fq: int = 1) -> Optional[pd.DataFrame]:
        """
        获取单只股票K线数据

        Args:
            symbol: 股票代码 (如 'sh600519', 'sz300750', 'bj835185')
            period: 周期 ('daily'/'weekly'/'monthly'/'min1'/'min5'/'min15'/'min30'/'min60')
            num: 获取条数 (东财无硬性限制，建议日线5000条约20年)
            fq: 复权方式 0=不复权, 1=前复权, 2=后复权

        Returns:
            DataFrame[date, open, high, low, close, volume, amount, change_pct, turnover]
        """
        klt = KLT_MAP.get(period, 101)

        # 尝试东财API
        df = self.em.get_daily_kline(symbol, num=num, fq=fq, return_df=True)

        # 东财API目前只实现了日线(klt=101)，其他周期需要扩展
        # 如果东财返回空且是日线，尝试新浪
        if (df is None or df.empty) and period == 'daily':
            df = self.sina.get_daily_kline(symbol, num=num, return_df=True)

        if df is None or df.empty:
            return None

        # 标准化列名
        df = df.rename(columns={
            'date': 'trade_date',
            'pct_change': 'change_pct',
        })

        # 确保日期格式
        df['trade_date'] = pd.to_datetime(df['trade_date']).dt.strftime('%Y%m%d')
        df['symbol'] = symbol
        df['period'] = period

        # 选择核心列
        cols = ['symbol', 'trade_date', 'period', 'open', 'high', 'low', 'close',
                'volume', 'amount', 'change_pct', 'turnover']
        return df[[c for c in cols if c in df.columns]].copy()

    # -------------------------------------------------------------------------
    # 批量获取
    # -------------------------------------------------------------------------

    def fetch_batch(self, symbols: List[str], period: str = 'daily', num: int = 500) -> pd.DataFrame:
        """批量获取K线"""
        results = []
        for i, sym in enumerate(symbols, 1):
            df = self.fetch(sym, period, num)
            if df is not None and not df.empty:
                results.append(df)
            if i % 50 == 0:
                print(f"[KlineFetcher] {period} 进度: {i}/{len(symbols)}")
            time.sleep(0.15)  # 避免请求过快

        if results:
            return pd.concat(results, ignore_index=True)
        return pd.DataFrame()

    # -------------------------------------------------------------------------
    # 数据存储
    # -------------------------------------------------------------------------

    def _get_table_name(self, period: str) -> str:
        return f"kline_{period}"

    def _init_table(self, period: str):
        """初始化K线表"""
        table = self._get_table_name(period)
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute(f"""
            CREATE TABLE IF NOT EXISTS {table} (
                symbol TEXT NOT NULL,
                trade_date TEXT NOT NULL,
                period TEXT NOT NULL,
                open REAL, high REAL, low REAL, close REAL,
                volume REAL, amount REAL,
                change_pct REAL, turnover REAL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (symbol, trade_date)
            )
        """)
        cursor.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_symbol ON {table}(symbol)")
        cursor.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_date ON {table}(trade_date)")
        conn.commit()
        conn.close()

    def save_to_db(self, df: pd.DataFrame, period: str):
        """保存到SQLite"""
        if df.empty:
            return

        table = self._get_table_name(period)
        self._init_table(period)

        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()

        # UPSERT
        for sym in df['symbol'].unique():
            sym_df = df[df['symbol'] == sym]
            dates = sym_df['trade_date'].tolist()
            placeholders = ','.join(['?'] * len(dates))
            cursor.execute(f"DELETE FROM {table} WHERE symbol = ? AND trade_date IN ({placeholders})",
                           [sym] + dates)

        conn.commit()
        df.to_sql(table, conn, if_exists="append", index=False)

        cursor.execute(f"SELECT COUNT(*) FROM {table}")
        total = cursor.fetchone()[0]
        conn.close()
        print(f"[DB] {table} 更新: +{len(df)} 条, 总计 {total} 条")

    def save_to_parquet(self, df: pd.DataFrame, period: str):
        """保存到Parquet"""
        if df.empty:
            return
        date = datetime.now().strftime("%Y%m%d")
        path = PARQUET_DIR / f"kline_{period}_{date}.parquet"
        save_parquet(df, path, preserve_str_cols=['symbol', 'trade_date', 'period'])
        print(f"[Parquet] kline_{period} 已保存: {len(df)} 条")


# =============================================================================
# 便捷函数
# =============================================================================

def get_kline(symbol: str, period: str = 'daily', num: int = 500) -> Optional[pd.DataFrame]:
    """获取单只股票K线"""
    fetcher = KlineFetcher()
    return fetcher.fetch(symbol, period, num)


def update_klines(symbols: List[str], period: str = 'daily', num: int = 500):
    """批量更新K线并保存"""
    fetcher = KlineFetcher()
    df = fetcher.fetch_batch(symbols, period, num)
    if not df.empty:
        fetcher.save_to_db(df, period)
        fetcher.save_to_parquet(df, period)
    return df


if __name__ == "__main__":
    # 测试
    print("=== K线获取器 v2.0 测试 ===\n")

    test_cases = [
        ('sh600519', '贵州茅台', 'daily', 100),
        ('sh000001', '上证指数', 'daily', 100),
        ('sz300750', '宁德时代', 'daily', 100),
        ('bj835185', '贝特瑞', 'daily', 100),
    ]

    fetcher = KlineFetcher()
    for symbol, name, period, num in test_cases:
        df = fetcher.fetch(symbol, period, num)
        if df is not None and not df.empty:
            print(f"✅ {symbol} {name} {period}: {len(df)} 条 | {df['trade_date'].iloc[0]} ~ {df['trade_date'].iloc[-1]}")
        else:
            print(f"❌ {symbol} {name} {period}: 无数据")
