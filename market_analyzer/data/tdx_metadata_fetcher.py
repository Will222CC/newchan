#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
通达信完整元数据获取器
========================
从通达信服务器获取：个股、板块、指数、ETF 的完整元数据

数据来源:
  - 个股列表: pytdx get_security_list (上海/深圳/北交所分页)
  - 板块成分: pytdx block_gn.dat / block_fg.dat / block_zs.dat
  - 指数列表: pytdx get_security_list 过滤
  - ETF列表: pytdx get_security_list 过滤

代码分类逻辑复用 markets.py:
  - stock: 60/68(sh), 00/30(sz), 92(bj)
  - index: 000(sh), 399(sz), 899(bj)
  - fund:  501/510/511/512/513/515/516/517/518/520/526/530/551/560/561/562/563/588/589/880/881/999(sh), 159/160/161/162/163/164/165/166/167/168/169/180(sz)
  - bond:  110/111/113/118/132/204(sh), 123/127/128/131(sz)
  - reit:  508/900(sh)
  - bshare: 200/201(sz)

输出:
  - SQLite: stock_list, block_info, block_members, index_list, etf_list, fund_list
  - Parquet: 同名文件
"""

import sys
sys.path.insert(0, '/mnt/agents/output')
sys.path.insert(0, '/mnt/agents/output/easy_tdx/src')

import os
import re
import time
import pandas as pd
import sqlite3
from pathlib import Path
from datetime import datetime
from typing import List, Dict, Tuple

from easy_tdx import TdxClient, Market
from parquet_utils import save_parquet

# 引入已有的代码分类体系
from market_analyzer.data.markets import (
    get_code_category,
    is_tradeable_stock,
    CODE_CATEGORY,
    INDEX_PREFIX,
    MARKET_AUTO_RULES,
)

# =============================================================================
# 配置
# =============================================================================

DB_PATH = Path("/mnt/agents/output/market_data/market_tracker_v2.db")
PARQUET_DIR = Path("/mnt/agents/output/market_data/parquet")
PARQUET_DIR.mkdir(parents=True, exist_ok=True)


# =============================================================================
# 核心类
# =============================================================================

class TdxMetadataFetcher:
    """通达信元数据获取器 — 复用 markets.py 代码分类体系"""

    def __init__(self):
        self.client = None
        self.trade_date = datetime.now().strftime("%Y%m%d")

    def connect(self):
        """连接通达信服务器"""
        self.client = TdxClient.from_best_host()
        self.client.connect()
        print("[TdxFetcher] 通达信已连接")
        return self

    def disconnect(self):
        """断开连接"""
        if self.client:
            self.client.disconnect()
            print("[TdxFetcher] 已断开")

    def __enter__(self):
        return self.connect()

    def __exit__(self, *args):
        self.disconnect()

    # -------------------------------------------------------------------------
    # 通用分页获取
    # -------------------------------------------------------------------------

    def _fetch_all_pages(self, market: Market) -> pd.DataFrame:
        """分页获取某市场的全部证券列表"""
        all_pages = []
        for start in range(0, 30000, 1000):
            try:
                df = self.client.get_security_list(market, start)
                if df is None or df.empty:
                    break
                all_pages.append(df)
                if len(df) < 1000:
                    break
                time.sleep(0.05)
            except Exception as e:
                print(f"  获取失败 @ {market}:{start}: {e}")
                break
        return pd.concat(all_pages, ignore_index=True) if all_pages else pd.DataFrame()

    # -------------------------------------------------------------------------
    # 1. 个股列表获取
    # -------------------------------------------------------------------------

    def fetch_all_stocks(self) -> pd.DataFrame:
        """
        获取全市场个股列表（上海+深圳+北交所）
        使用 markets.py 的 get_code_category() 精确分类
        """
        records = []

        for market_enum, mkt_name in [(Market.SH, 'sh'), (Market.SZ, 'sz'), (Market.BJ, 'bj')]:
            print(f"[TdxFetcher] 获取 {mkt_name.upper()} 市场证券列表...")
            df = self._fetch_all_pages(market_enum)
            if df.empty:
                print(f"  {mkt_name.upper()}: 无数据")
                continue

            print(f"  {mkt_name.upper()}: 原始 {len(df)} 条")

            for _, row in df.iterrows():
                code = str(row['code']).strip()
                name = str(row['name']).strip()
                symbol = f"{mkt_name}{code}"

                cat = get_code_category(symbol)
                if cat == 'stock' and is_tradeable_stock(symbol, name):
                    # 确定板块类型
                    if mkt_name == 'sh':
                        board = '科创板' if code.startswith('688') else '主板'
                    elif mkt_name == 'sz':
                        board = '创业板' if code.startswith('300') else '中小板' if code.startswith('002') else '主板'
                    else:  # bj
                        board = '北交所'

                    records.append({
                        'symbol': symbol,
                        'code': code,
                        'name': name,
                        'market': 1 if mkt_name == 'sh' else 0 if mkt_name == 'sz' else 2,
                        'market_name': mkt_name.upper(),
                        'board_type': board,
                    })

            print(f"  {mkt_name.upper()}: 过滤后个股 {len([r for r in records if r['symbol'].startswith(mkt_name)])} 只")

        df = pd.DataFrame(records)
        print(f"\n[TdxFetcher] 全市场个股总计: {len(df)} 只")
        if not df.empty:
            print(f"  上海: {len(df[df['market_name']=='SH'])} 只")
            print(f"  深圳: {len(df[df['market_name']=='SZ'])} 只")
            print(f"  北交所: {len(df[df['market_name']=='BJ'])} 只")
        return df

    # -------------------------------------------------------------------------
    # 2. 指数列表获取
    # -------------------------------------------------------------------------

    def fetch_all_indices(self) -> pd.DataFrame:
        """
        获取全市场指数列表
        使用 markets.py 的 INDEX_PREFIX 精确分类
        """
        records = []

        for market_enum, mkt_name in [(Market.SH, 'sh'), (Market.SZ, 'sz'), (Market.BJ, 'bj')]:
            print(f"[TdxFetcher] 获取 {mkt_name.upper()} 市场指数...")
            df = self._fetch_all_pages(market_enum)
            if df.empty:
                continue

            index_prefixes = INDEX_PREFIX.get(mkt_name, [])
            for _, row in df.iterrows():
                code = str(row['code']).strip()
                name = str(row['name']).strip()
                symbol = f"{mkt_name}{code}"

                # 匹配指数前缀
                if any(code.startswith(p) for p in index_prefixes):
                    records.append({
                        'symbol': symbol,
                        'code': code,
                        'name': name,
                        'market': 1 if mkt_name == 'sh' else 0 if mkt_name == 'sz' else 2,
                        'market_name': mkt_name.upper(),
                        'category': 'index',
                    })

            print(f"  {mkt_name.upper()}: {len([r for r in records if r['symbol'].startswith(mkt_name)])} 只指数")

        df = pd.DataFrame(records)
        print(f"\n[TdxFetcher] 指数总计: {len(df)} 只")
        return df

    # -------------------------------------------------------------------------
    # 3. ETF/基金列表获取
    # -------------------------------------------------------------------------

    def fetch_all_funds(self) -> pd.DataFrame:
        """
        获取全市场基金列表（ETF/LOF/封闭式基金）
        使用 markets.py 的 CODE_CATEGORY["fund"] 精确分类
        """
        records = []
        fund_prefixes = CODE_CATEGORY['fund']['code_prefix']

        for market_enum, mkt_name in [(Market.SH, 'sh'), (Market.SZ, 'sz')]:
            print(f"[TdxFetcher] 获取 {mkt_name.upper()} 市场基金...")
            df = self._fetch_all_pages(market_enum)
            if df.empty:
                continue

            prefixes = fund_prefixes.get(mkt_name, [])
            for _, row in df.iterrows():
                code = str(row['code']).strip()
                name = str(row['name']).strip()
                symbol = f"{mkt_name}{code}"

                if any(code.startswith(p) for p in prefixes):
                    # 区分ETF和LOF
                    sub_cat = 'etf' if 'ETF' in name or 'etf' in name else 'lof' if 'LOF' in name or 'lof' in name else 'fund'
                    records.append({
                        'symbol': symbol,
                        'code': code,
                        'name': name,
                        'market': 1 if mkt_name == 'sh' else 0,
                        'market_name': mkt_name.upper(),
                        'category': sub_cat,
                    })

            print(f"  {mkt_name.upper()}: {len([r for r in records if r['symbol'].startswith(mkt_name)])} 只基金")

        df = pd.DataFrame(records)
        print(f"\n[TdxFetcher] 基金总计: {len(df)} 只")
        if not df.empty:
            print(f"  ETF: {len(df[df['category']=='etf'])} 只")
            print(f"  LOF: {len(df[df['category']=='lof'])} 只")
            print(f"  其他基金: {len(df[~df['category'].isin(['etf','lof'])])} 只")
        return df

    # -------------------------------------------------------------------------
    # 4. 债券列表获取
    # -------------------------------------------------------------------------

    def fetch_all_bonds(self) -> pd.DataFrame:
        """获取债券列表（可转债/债券回购）"""
        records = []
        bond_prefixes = CODE_CATEGORY['bond']['code_prefix']

        for market_enum, mkt_name in [(Market.SH, 'sh'), (Market.SZ, 'sz')]:
            df = self._fetch_all_pages(market_enum)
            if df.empty:
                continue

            prefixes = bond_prefixes.get(mkt_name, [])
            for _, row in df.iterrows():
                code = str(row['code']).strip()
                name = str(row['name']).strip()
                symbol = f"{mkt_name}{code}"

                if any(code.startswith(p) for p in prefixes):
                    records.append({
                        'symbol': symbol,
                        'code': code,
                        'name': name,
                        'market': 1 if mkt_name == 'sh' else 0,
                        'market_name': mkt_name.upper(),
                        'category': 'bond',
                    })

        df = pd.DataFrame(records)
        print(f"[TdxFetcher] 债券总计: {len(df)} 只")
        return df

    # -------------------------------------------------------------------------
    # 5. 板块数据获取
    # -------------------------------------------------------------------------

    def fetch_all_blocks(self) -> Dict[str, pd.DataFrame]:
        """
        获取所有板块数据
        返回: {source: DataFrame[name, category, count, codes]}
        """
        block_files = {
            'concept': 'block_gn.dat',   # 概念板块
            'style': 'block_fg.dat',     # 风格板块
            'index': 'block_zs.dat',     # 指数板块
            'industry': 'block_yjhy.dat', # 行业板块
            'custom': 'block_other.dat', # 自定义板块
        }

        results = {}
        for source, filename in block_files.items():
            try:
                df = self.client.get_block_info(filename)
                if df is not None and not df.empty:
                    results[source] = df
                    print(f"[TdxFetcher] {source}: {len(df)} 个板块")
                else:
                    print(f"[TdxFetcher] {source}: 无数据")
            except Exception as e:
                print(f"[TdxFetcher] {source} 获取失败: {e}")

        return results

    # -------------------------------------------------------------------------
    # 6. 保存到数据库
    # -------------------------------------------------------------------------

    def _save_to_db_and_parquet(self, df: pd.DataFrame, table_name: str, pk_cols: List[str], str_cols: List[str]):
        """通用保存方法"""
        if df.empty:
            print(f"[DB] {table_name}: 无数据")
            return

        df['update_date'] = self.trade_date
        df['created_at'] = datetime.now().isoformat()

        # SQLite
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()

        # 构建建表SQL
        col_defs = []
        for col in df.columns:
            if col in pk_cols:
                col_defs.append(f"{col} TEXT PRIMARY KEY")
            elif df[col].dtype == 'object':
                col_defs.append(f"{col} TEXT")
            elif df[col].dtype in ['int64', 'int32']:
                col_defs.append(f"{col} INTEGER")
            else:
                col_defs.append(f"{col} REAL")

        # 删除旧数据
        cursor.execute(f"DELETE FROM {table_name}")
        conn.commit()

        df.to_sql(table_name, conn, if_exists="append", index=False)
        conn.close()
        print(f"[DB] {table_name} 更新: {len(df)} 条")

        # Parquet
        save_parquet(df, PARQUET_DIR / f"{table_name}_{self.trade_date}.parquet",
                     preserve_str_cols=str_cols)
        print(f"[Parquet] {table_name} 已保存")

    def save_stock_list(self, df: pd.DataFrame):
        """保存个股列表"""
        self._save_to_db_and_parquet(df, 'stock_list', ['symbol'],
                                     ['symbol', 'code', 'name', 'market_name', 'board_type'])

    def save_index_list(self, df: pd.DataFrame):
        """保存指数列表"""
        self._save_to_db_and_parquet(df, 'index_list', ['symbol'],
                                     ['symbol', 'code', 'name', 'market_name', 'category'])

    def save_fund_list(self, df: pd.DataFrame):
        """保存基金列表"""
        self._save_to_db_and_parquet(df, 'fund_list', ['symbol'],
                                     ['symbol', 'code', 'name', 'market_name', 'category'])

    def save_bond_list(self, df: pd.DataFrame):
        """保存债券列表"""
        self._save_to_db_and_parquet(df, 'bond_list', ['symbol'],
                                     ['symbol', 'code', 'name', 'market_name', 'category'])

    def save_blocks(self, blocks_data: Dict[str, pd.DataFrame]):
        """保存板块数据到 block_info 和 block_members"""
        from meta_manager import get_meta_manager
        mm = get_meta_manager(auto_load=False)
        mm.update_block_data(blocks_data, self.trade_date)
        print(f"[DB] 板块数据已更新")


# =============================================================================
# 主流程
# =============================================================================

def run_full_metadata_sync():
    """执行完整的元数据同步"""
    print("=" * 60)
    print("通达信完整元数据同步")
    print("=" * 60)

    with TdxMetadataFetcher() as fetcher:
        # 1. 个股
        stocks = fetcher.fetch_all_stocks()
        fetcher.save_stock_list(stocks)

        # 2. 指数
        indices = fetcher.fetch_all_indices()
        fetcher.save_index_list(indices)

        # 3. 基金/ETF
        funds = fetcher.fetch_all_funds()
        fetcher.save_fund_list(funds)

        # 4. 债券
        bonds = fetcher.fetch_all_bonds()
        fetcher.save_bond_list(bonds)

        # 5. 板块
        blocks = fetcher.fetch_all_blocks()
        fetcher.save_blocks(blocks)

    print("\n" + "=" * 60)
    print("元数据同步完成")
    print("=" * 60)


if __name__ == "__main__":
    run_full_metadata_sync()
