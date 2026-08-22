#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
市场元数据管理器 - 三层缓存架构
=================================
L1: 内存缓存 (启动加载，常驻内存，微秒级查询)
L2: Parquet 分析层 (列式存储，毫秒级分析查询)
L3: SQLite 持久化层 (关系型备份，秒级精确查询)

版本: v1.0
日期: 2026-08-20

支持元数据类型:
  - 板块信息 (block_info)
  - 板块成分股映射 (block_members)
  - 全市场股票列表 (stock_list)
  - 财务基线 (stock_finance)
  - 除权除息 (stock_xdxr)
  - 板块每日行情 (block_daily)
"""

import os
import json
import pickle
import sqlite3
import hashlib
import pandas as pd
from pathlib import Path
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Union, Tuple, Any
from dataclasses import dataclass, field

# Parquet 工具
import sys
sys.path.insert(0, '/mnt/agents/output')
from parquet_utils import save_parquet, load_parquet

# =============================================================================
# 配置常量
# =============================================================================

DB_PATH = Path("/mnt/agents/output/market_data/market_tracker_v2.db")
PARQUET_DIR = Path("/mnt/agents/output/market_data/parquet")
CACHE_DIR = Path("/mnt/agents/output/data_cache")

PARQUET_DIR.mkdir(parents=True, exist_ok=True)
CACHE_DIR.mkdir(parents=True, exist_ok=True)

# 内存缓存 TTL (秒)
MEM_CACHE_TTL = {
    "block_info": 86400,      # 板块信息: 1天
    "block_members": 86400,   # 成分映射: 1天
    "stock_list": 3600,       # 股票列表: 1小时
    "stock_finance": 86400,   # 财务: 1天
    "stock_xdxr": 86400,      # 除权除息: 1天
}

# =============================================================================
# L1: 内存缓存结构
# =============================================================================

@dataclass
class MemCache:
    """内存缓存容器"""
    data: Any = None
    timestamp: float = 0.0
    ttl: int = 3600

    def is_valid(self) -> bool:
        return (datetime.now().timestamp() - self.timestamp) < self.ttl


class MetaDataManager:
    """
    市场元数据管理器
    =================

    三层架构:
    L1: 内存缓存 - 启动时加载，热数据常驻，微秒级查询
    L2: Parquet  - 列式存储，支持向量化分析，毫秒级查询
    L3: SQLite   - 关系型持久化，支持复杂JOIN，秒级查询

    使用策略:
    - 查板块成分 -> L1 内存 (O(1) 哈希查找)
    - 查个股所属板块 -> L1 内存 (反向索引)
    - 批量分析 -> L2 Parquet (向量化操作)
    - 精确历史查询 -> L3 SQLite (SQL 灵活)
    """

    def __init__(
        self,
        db_path: Path = DB_PATH,
        parquet_dir: Path = PARQUET_DIR,
        cache_dir: Path = CACHE_DIR,
        auto_load: bool = True,
    ):
        self.db_path = db_path
        self.parquet_dir = parquet_dir
        self.cache_dir = cache_dir

        # L1: 内存缓存
        self._mem_cache: Dict[str, MemCache] = {}

        # 核心反向索引 (symbol -> block_ids)
        self._symbol_to_blocks: Dict[str, List[str]] = {}

        # 核心正向索引 (block_id -> symbols)
        self._block_to_symbols: Dict[str, List[str]] = {}

        # 股票列表快速查找
        self._stock_map: Dict[str, Dict] = {}

        # 板块信息快速查找
        self._block_map: Dict[str, Dict] = {}

        if auto_load:
            self._load_all_to_memory()

    # -------------------------------------------------------------------------
    # L1 内存加载
    # -------------------------------------------------------------------------

    def _load_all_to_memory(self):
        """启动时加载所有热数据到内存"""
        print("[MetaManager] L1 内存缓存加载中...")

        # 1. 加载板块信息
        self._load_block_info_to_mem()

        # 2. 加载板块成分映射
        self._load_block_members_to_mem()

        # 3. 加载股票列表
        self._load_stock_list_to_mem()

        print(f"[MetaManager] L1 加载完成:")
        print(f"  板块: {len(self._block_map)} 个")
        print(f"  成分映射: {len(self._block_to_symbols)} 条")
        print(f"  股票: {len(self._stock_map)} 只")
        print(f"  反向索引: {len(self._symbol_to_blocks)} 只")

    def _load_block_info_to_mem(self):
        """加载板块信息到内存"""
        # 优先从 Parquet 加载（更快）
        parquet_files = sorted(self.parquet_dir.glob("block_info_*.parquet"))
        if parquet_files:
            df = load_parquet(parquet_files[-1])
            for _, row in df.iterrows():
                self._block_map[row['block_id']] = row.to_dict()
            self._mem_cache["block_info"] = MemCache(
                data=df, timestamp=datetime.now().timestamp(), ttl=MEM_CACHE_TTL["block_info"]
            )
        else:
            # 从 SQLite 加载
            conn = sqlite3.connect(self.db_path)
            df = pd.read_sql("SELECT * FROM block_info", conn)
            conn.close()
            for _, row in df.iterrows():
                self._block_map[row['block_id']] = row.to_dict()

    def _load_block_members_to_mem(self):
        """加载板块成分映射到内存，构建双向索引"""
        parquet_files = sorted(self.parquet_dir.glob("block_members_*.parquet"))
        if parquet_files:
            df = load_parquet(parquet_files[-1])
        else:
            conn = sqlite3.connect(self.db_path)
            df = pd.read_sql("SELECT block_id, symbol FROM block_members", conn)
            conn.close()

        # 构建正向索引 (block_id -> symbols)
        self._block_to_symbols = df.groupby('block_id')['symbol'].apply(list).to_dict()

        # 构建反向索引 (symbol -> block_ids)
        self._symbol_to_blocks = df.groupby('symbol')['block_id'].apply(list).to_dict()

        self._mem_cache["block_members"] = MemCache(
            data=df, timestamp=datetime.now().timestamp(), ttl=MEM_CACHE_TTL["block_members"]
        )

    def _load_stock_list_to_mem(self):
        """加载股票列表到内存"""
        parquet_files = sorted(self.parquet_dir.glob("stock_list_*.parquet"))
        if parquet_files:
            df = load_parquet(parquet_files[-1])
        else:
            conn = sqlite3.connect(self.db_path)
            df = pd.read_sql("SELECT * FROM stock_list", conn)
            conn.close()

        for _, row in df.iterrows():
            self._stock_map[row['symbol']] = row.to_dict()

        self._mem_cache["stock_list"] = MemCache(
            data=df, timestamp=datetime.now().timestamp(), ttl=MEM_CACHE_TTL["stock_list"]
        )

    # -------------------------------------------------------------------------
    # 核心查询接口 (L1 内存)
    # -------------------------------------------------------------------------

    def _clean_symbol(self, symbol: str) -> str:
        """统一symbol格式：去掉 sh/sz/bj 前缀，返回纯6位代码"""
        return symbol.replace('sh', '').replace('sz', '').replace('bj', '')

    def get_blocks_by_symbol(self, symbol: str, source: Optional[str] = None) -> List[Dict]:
        """
        查询某股票所属的所有板块 (L1 内存, O(1))

        Args:
            symbol: 股票代码 (支持 '300750' 或 'sz300750' 格式)
            source: 板块来源过滤 (如 '概念板块', '风格板块', '指数板块')

        Returns:
            List[Dict]: 板块信息列表
        """
        clean_symbol = self._clean_symbol(symbol)
        block_ids = self._symbol_to_blocks.get(clean_symbol, [])
        results = []
        for bid in block_ids:
            block = self._block_map.get(bid)
            if block:
                if source is None or block.get('source') == source:
                    results.append(block)
        return results

    def get_symbols_by_block(self, block_name: str) -> List[str]:
        """
        查询某板块的所有成分股 (L1 内存, O(1))

        Args:
            block_name: 板块名称 (如 '人工智能')

        Returns:
            List[str]: 股票代码列表
        """
        # 通过名称查找 block_id
        block_id = None
        for bid, info in self._block_map.items():
            if info.get('name') == block_name:
                block_id = bid
                break

        if block_id:
            return self._block_to_symbols.get(block_id, [])
        return []

    def get_block_info(self, block_name: str) -> Optional[Dict]:
        """获取板块详细信息"""
        for bid, info in self._block_map.items():
            if info.get('name') == block_name:
                return info
        return None

    def get_stock_info(self, symbol: str) -> Optional[Dict]:
        """获取股票基本信息 (支持 '300750' 或 'sz300750' 格式)"""
        # 先尝试直接匹配
        info = self._stock_map.get(symbol)
        if info:
            return info
        # 再尝试去掉前缀匹配
        clean = self._clean_symbol(symbol)
        # 构建带前缀的key
        for prefix in ['sh', 'sz', 'bj']:
            info = self._stock_map.get(f"{prefix}{clean}")
            if info:
                return info
        return None

    def get_concepts_by_symbol(self, symbol: str) -> List[Dict]:
        """查询某股票所属概念板块"""
        return self.get_blocks_by_symbol(symbol, source="概念板块")

    def get_styles_by_symbol(self, symbol: str) -> List[Dict]:
        """查询某股票所属风格板块"""
        return self.get_blocks_by_symbol(symbol, source="风格板块")

    def get_indices_by_symbol(self, symbol: str) -> List[Dict]:
        """查询某股票所属指数板块"""
        return self.get_blocks_by_symbol(symbol, source="指数板块")

    # -------------------------------------------------------------------------
    # 批量分析接口 (L2 Parquet)
    # -------------------------------------------------------------------------

    def get_block_members_df(self, block_name: Optional[str] = None) -> pd.DataFrame:
        """
        获取板块成分股 DataFrame (L2 Parquet, 向量化)

        Args:
            block_name: 板块名称，None 返回全部

        Returns:
            pd.DataFrame: 成分股列表
        """
        parquet_files = sorted(self.parquet_dir.glob("block_members_*.parquet"))
        if not parquet_files:
            return pd.DataFrame()

        df = load_parquet(parquet_files[-1])

        if block_name:
            # 获取 block_id
            block_id = None
            for bid, info in self._block_map.items():
                if info.get('name') == block_name:
                    block_id = bid
                    break
            if block_id:
                df = df[df['block_id'] == block_id]

        return df

    def get_all_blocks_df(self, source: Optional[str] = None) -> pd.DataFrame:
        """获取板块信息 DataFrame"""
        parquet_files = sorted(self.parquet_dir.glob("block_info_*.parquet"))
        if not parquet_files:
            return pd.DataFrame()

        df = load_parquet(parquet_files[-1])
        if source:
            df = df[df['source'] == source]
        return df

    def get_stock_list_df(self) -> pd.DataFrame:
        """获取股票列表 DataFrame"""
        parquet_files = sorted(self.parquet_dir.glob("stock_list_*.parquet"))
        if not parquet_files:
            return pd.DataFrame()
        return load_parquet(parquet_files[-1])

    # -------------------------------------------------------------------------
    # 数据更新接口
    # -------------------------------------------------------------------------

    def update_block_data(self, blocks_data: Dict[str, pd.DataFrame], date_str: Optional[str] = None):
        """
        更新板块数据（全量替换）

        Args:
            blocks_data: {source: DataFrame} 字典
            date_str: 日期字符串，默认今天
        """
        date_str = date_str or datetime.now().strftime("%Y%m%d")

        # 1. 更新内存
        self._block_map.clear()
        self._block_to_symbols.clear()
        self._symbol_to_blocks.clear()

        block_info_records = []
        block_member_records = []

        for source, df in blocks_data.items():
            if df is None or df.empty:
                continue
            for _, row in df.iterrows():
                block_id = f"{source}_{row['name']}"
                block_info_records.append({
                    "block_id": block_id,
                    "name": row['name'],
                    "category": int(row['category']),
                    "category_name": {0: "指数", 1: "行业", 2: "概念", 3: "风格", 4: "自定义"}.get(int(row['category']), "未知"),
                    "source": {"concept": "概念板块", "style": "风格板块", "index": "指数板块", "custom": "自定义板块", "industry": "行业板块"}.get(source, source),
                    "member_count": int(row['count']),
                    "update_date": date_str,
                })

                codes = row['codes']
                if isinstance(codes, list):
                    for code in codes:
                        block_member_records.append({
                            "block_id": block_id,
                            "symbol": str(code).zfill(6),
                            "name": None,
                            "update_date": date_str,
                        })

        # 更新内存索引
        for rec in block_info_records:
            self._block_map[rec['block_id']] = rec

        members_df = pd.DataFrame(block_member_records)
        self._block_to_symbols = members_df.groupby('block_id')['symbol'].apply(list).to_dict()
        self._symbol_to_blocks = members_df.groupby('symbol')['block_id'].apply(list).to_dict()

        # 2. 更新 Parquet
        df_info = pd.DataFrame(block_info_records)
        save_parquet(df_info, self.parquet_dir / f"block_info_{date_str}.parquet", compression="zstd")
        save_parquet(members_df, self.parquet_dir / f"block_members_{date_str}.parquet", compression="zstd")

        # 3. 更新 SQLite (全量替换)
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("DELETE FROM block_info")
        cursor.execute("DELETE FROM block_members")
        conn.commit()

        df_info.to_sql("block_info", conn, if_exists="append", index=False)
        members_df.to_sql("block_members", conn, if_exists="append", index=False)
        conn.close()

        # 更新内存缓存
        self._mem_cache["block_info"] = MemCache(
            data=df_info, timestamp=datetime.now().timestamp(), ttl=MEM_CACHE_TTL["block_info"]
        )
        self._mem_cache["block_members"] = MemCache(
            data=members_df, timestamp=datetime.now().timestamp(), ttl=MEM_CACHE_TTL["block_members"]
        )

        print(f"[MetaManager] 板块数据更新完成: {date_str}")
        print(f"  板块: {len(block_info_records)} 个")
        print(f"  成分映射: {len(block_member_records)} 条")

    def update_stock_list(self, df: pd.DataFrame, date_str: Optional[str] = None):
        """更新股票列表"""
        date_str = date_str or datetime.now().strftime("%Y%m%d")

        # 更新内存
        self._stock_map.clear()
        for _, row in df.iterrows():
            self._stock_map[row['symbol']] = row.to_dict()

        # 更新 Parquet
        save_parquet(df, self.parquet_dir / f"stock_list_{date_str}.parquet", compression="zstd")

        # 更新 SQLite
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("DELETE FROM stock_list")
        conn.commit()
        df.to_sql("stock_list", conn, if_exists="append", index=False)
        conn.close()

        self._mem_cache["stock_list"] = MemCache(
            data=df, timestamp=datetime.now().timestamp(), ttl=MEM_CACHE_TTL["stock_list"]
        )

        print(f"[MetaManager] 股票列表更新完成: {len(df)} 条")

    # -------------------------------------------------------------------------
    # 统计与诊断
    # -------------------------------------------------------------------------

    def get_stats(self) -> Dict:
        """获取管理器统计信息"""
        return {
            "block_count": len(self._block_map),
            "member_mappings": len(self._block_to_symbols),
            "symbol_indexed": len(self._symbol_to_blocks),
            "stock_count": len(self._stock_map),
            "cache_keys": list(self._mem_cache.keys()),
        }

    def print_stats(self):
        """打印统计信息"""
        stats = self.get_stats()
        print("[MetaManager] 统计信息:")
        print(f"  板块数量: {stats['block_count']}")
        print(f"  成分映射: {stats['member_mappings']} 条")
        print(f"  反向索引: {stats['symbol_indexed']} 只")
        print(f"  股票数量: {stats['stock_count']}")
        print(f"  缓存键: {stats['cache_keys']}")


# =============================================================================
# 便捷函数
# =============================================================================

def get_meta_manager(auto_load: bool = True) -> MetaDataManager:
    """工厂函数"""
    return MetaDataManager(auto_load=auto_load)


# =============================================================================
# 测试
# =============================================================================

if __name__ == "__main__":
    mm = get_meta_manager()
    mm.print_stats()

    # 测试查询
    print("\n【测试】查询 300750 所属概念:")
    concepts = mm.get_concepts_by_symbol("300750")
    print(f"  共 {len(concepts)} 个概念板块")
    for c in concepts[:5]:
        print(f"    - {c['name']} ({c['member_count']}只)")

    print("\n【测试】查询 '人工智能' 成分股:")
    symbols = mm.get_symbols_by_block("人工智能")
    print(f"  共 {len(symbols)} 只")
    print(f"  前10只: {symbols[:10]}")
