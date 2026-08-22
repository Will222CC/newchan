#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
市场连板跟踪数据库管理器
==========================
- 数据库: SQLite (market_tracker.db)
- 功能: 每日涨停/跌停/连板数据自动入库与更新
"""

import os
import sqlite3
import pandas as pd
from datetime import datetime, timedelta
from pathlib import Path

DB_PATH = Path(os.environ.get("MARKET_DB_PATH", "/mnt/agents/output/market_data/market_tracker.db"))


def init_database(db_path: Path = DB_PATH):
    """初始化数据库表结构。"""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS limit_up_records (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        trade_date TEXT NOT NULL,
        symbol TEXT NOT NULL,
        name TEXT,
        board_type TEXT,
        sector TEXT,
        price REAL,
        change_pct REAL,
        amount_yi REAL,
        turnover REAL,
        pe_ttm REAL,
        mkt_cap_total_yi REAL,
        is_st INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(trade_date, symbol)
    )""")
    
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS limit_down_records (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        trade_date TEXT NOT NULL,
        symbol TEXT NOT NULL,
        name TEXT,
        board_type TEXT,
        sector TEXT,
        price REAL,
        change_pct REAL,
        amount_yi REAL,
        turnover REAL,
        pe_ttm REAL,
        mkt_cap_total_yi REAL,
        is_st INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(trade_date, symbol)
    )""")
    
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS consecutive_boards (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        trade_date TEXT NOT NULL,
        symbol TEXT NOT NULL,
        name TEXT,
        board_type TEXT,
        sector TEXT,
        consecutive_days INTEGER NOT NULL DEFAULT 1,
        is_first_board INTEGER DEFAULT 0,
        is_continuous INTEGER DEFAULT 1,
        total_limit_up_days INTEGER DEFAULT 1,
        amount_yi REAL,
        turnover REAL,
        price REAL,
        change_pct REAL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(trade_date, symbol)
    )""")
    
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS market_summary (
        trade_date TEXT PRIMARY KEY,
        total_stocks INTEGER,
        up_count INTEGER,
        down_count INTEGER,
        flat_count INTEGER,
        limit_up_count INTEGER,
        limit_down_count INTEGER,
        avg_change_pct REAL,
        median_change_pct REAL,
        total_amount_yi REAL,
        snapshot_time TEXT
    )""")
    
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS daily_snapshot (
        trade_date TEXT NOT NULL,
        code TEXT NOT NULL,
        name TEXT,
        category TEXT,
        price REAL,
        open REAL,
        high REAL,
        low REAL,
        close_yesterday REAL,
        change_pct REAL,
        change REAL,
        volume REAL,
        volume_hand REAL,
        amount_yi REAL,
        turnover REAL,
        volume_ratio REAL,
        bid_volume REAL,
        ask_volume REAL,
        avg_cost REAL,
        pe_ttm REAL,
        pe_static REAL,
        pe_dynamic REAL,
        pb REAL,
        mkt_cap_float_yi REAL,
        mkt_cap_total_yi REAL,
        board_type TEXT,
        exchange TEXT,
        limit_up REAL,
        limit_down REAL,
        snapshot_time TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (trade_date, code)
    )""")
    
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_snapshot_date ON daily_snapshot(trade_date)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_snapshot_code ON daily_snapshot(code)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_limit_up_symbol ON limit_up_records(symbol)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_limit_down_date ON limit_down_records(trade_date)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_consecutive_date ON consecutive_boards(trade_date)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_consecutive_symbol ON consecutive_boards(symbol)")
    
    conn.commit()
    conn.close()
    print(f"[DB] 数据库初始化完成: {db_path}")


def import_daily_data(df: pd.DataFrame, trade_date: str, db_path: Path = DB_PATH):
    """导入每日数据到数据库。"""
    init_database(db_path)
    conn = sqlite3.connect(db_path)
    
    stocks = df[df["category"] == "stock"].copy()
    
    limit_up = stocks[stocks["is_limit_up"] == True]
    if len(limit_up) > 0:
        lu_records = []
        for _, row in limit_up.iterrows():
            lu_records.append({
                "trade_date": trade_date,
                "symbol": row["_raw_code"],
                "name": row["name"],
                "board_type": row.get("board_type", ""),
                "sector": row.get("sector", ""),
                "price": row["price"],
                "change_pct": row["change_pct"],
                "amount_yi": row["amount_yi"],
                "turnover": row["turnover"],
                "pe_ttm": row["pe_ttm"] if pd.notna(row["pe_ttm"]) else None,
                "mkt_cap_total_yi": row.get("mkt_cap_total_yi", None),
                "is_st": 1 if ("ST" in str(row["name"]) or "st" in str(row["name"])) else 0
            })
        pd.DataFrame(lu_records).to_sql("limit_up_records", conn, if_exists="append", index=False)
        print(f"[DB] 涨停股入库: {len(lu_records)} 条")
    
    limit_down = stocks[stocks["is_limit_down"] == True]
    if len(limit_down) > 0:
        ld_records = []
        for _, row in limit_down.iterrows():
            ld_records.append({
                "trade_date": trade_date,
                "symbol": row["_raw_code"],
                "name": row["name"],
                "board_type": row.get("board_type", ""),
                "sector": row.get("sector", ""),
                "price": row["price"],
                "change_pct": row["change_pct"],
                "amount_yi": row["amount_yi"],
                "turnover": row["turnover"],
                "pe_ttm": row["pe_ttm"] if pd.notna(row["pe_ttm"]) else None,
                "mkt_cap_total_yi": row.get("mkt_cap_total_yi", None),
                "is_st": 1 if ("ST" in str(row["name"]) or "st" in str(row["name"])) else 0
            })
        pd.DataFrame(ld_records).to_sql("limit_down_records", conn, if_exists="append", index=False)
        print(f"[DB] 跌停股入库: {len(ld_records)} 条")
    
    summary = {
        "trade_date": trade_date,
        "total_stocks": len(stocks),
        "up_count": int((stocks["change_pct"] > 0).sum()),
        "down_count": int((stocks["change_pct"] < 0).sum()),
        "flat_count": int((stocks["change_pct"] == 0).sum()),
        "limit_up_count": len(limit_up),
        "limit_down_count": len(limit_down),
        "avg_change_pct": round(stocks["change_pct"].mean(), 3) if len(stocks) > 0 else 0,
        "median_change_pct": round(stocks["change_pct"].median(), 3) if len(stocks) > 0 else 0,
        "total_amount_yi": round(stocks["amount_yi"].sum(), 2) if len(stocks) > 0 else 0,
        "snapshot_time": datetime.now().strftime("%H:%M:%S")
    }
    pd.DataFrame([summary]).to_sql("market_summary", conn, if_exists="append", index=False)
    conn.close()
    calculate_and_save_consecutive(trade_date, db_path)


def calculate_and_save_consecutive(trade_date: str, db_path: Path = DB_PATH):
    """计算并保存连板数据。"""
    conn = sqlite3.connect(db_path)
    today_df = pd.read_sql(
        f"SELECT * FROM limit_up_records WHERE trade_date = '{trade_date}'", conn
    )
    if len(today_df) == 0:
        conn.close()
        return
    
    yesterday = (datetime.strptime(trade_date, "%Y%m%d") - timedelta(days=1)).strftime("%Y%m%d")
    yesterday_df = pd.read_sql(
        f"SELECT symbol, consecutive_days, total_limit_up_days FROM consecutive_boards WHERE trade_date = '{yesterday}'",
        conn
    )
    yesterday_map = yesterday_df.set_index("symbol").to_dict("index") if len(yesterday_df) > 0 else {}
    
    ten_days_ago = (datetime.strptime(trade_date, "%Y%m%d") - timedelta(days=10)).strftime("%Y%m%d")
    recent_df = pd.read_sql(
        f"SELECT symbol, COUNT(*) as count FROM limit_up_records WHERE trade_date BETWEEN '{ten_days_ago}' AND '{trade_date}' GROUP BY symbol",
        conn
    )
    recent_map = recent_df.set_index("symbol")["count"].to_dict() if len(recent_df) > 0 else {}
    
    results = []
    for _, row in today_df.iterrows():
        symbol = row["symbol"]
        if symbol in yesterday_map:
            consecutive = yesterday_map[symbol]["consecutive_days"] + 1
            is_first = 0
            is_continuous = 1
        else:
            consecutive = 1
            is_first = 1
            is_continuous = 1
        total_days = recent_map.get(symbol, 1)
        results.append({
            "trade_date": trade_date, "symbol": symbol, "name": row["name"],
            "board_type": row.get("board_type", ""), "sector": row.get("sector", ""),
            "consecutive_days": consecutive, "is_first_board": is_first,
            "is_continuous": is_continuous, "total_limit_up_days": total_days,
            "amount_yi": row["amount_yi"], "turnover": row["turnover"],
            "price": row["price"], "change_pct": row["change_pct"]
        })
    
    pd.DataFrame(results).to_sql("consecutive_boards", conn, if_exists="append", index=False)
    conn.close()
    first_board = sum(1 for r in results if r["is_first_board"] == 1)
    multi_board = sum(1 for r in results if r["consecutive_days"] >= 2)
    print(f"[DB] 连板数据: 首板{first_board}家, 2连板+{multi_board}家")


def save_snapshot_to_db(df: pd.DataFrame, trade_date: str, db_path: Path = DB_PATH):
    """保存全市场快照到数据库。"""
    init_database(db_path)
    conn = sqlite3.connect(db_path)
    
    # 选择需要持久化的核心字段
    core_cols = [
        "code", "name", "category", "price", "open", "high", "low",
        "close_yesterday", "change_pct", "change", "volume", "volume_hand",
        "amount_yi", "turnover", "volume_ratio", "bid_volume", "ask_volume",
        "avg_cost", "pe_ttm", "pe_static", "pe_dynamic", "pb",
        "mkt_cap_float_yi", "mkt_cap_total_yi", "board_type", "exchange",
        "limit_up", "limit_down", "snapshot_time"
    ]
    
    snapshot = df[[c for c in core_cols if c in df.columns]].copy()
    snapshot["trade_date"] = trade_date
    
    # 删除旧数据（同一天）
    cursor = conn.cursor()
    cursor.execute(f"DELETE FROM daily_snapshot WHERE trade_date = '{trade_date}'")
    conn.commit()
    
    snapshot.to_sql("daily_snapshot", conn, if_exists="append", index=False)
    conn.close()
    print(f"[DB] 全市场快照已保存: {trade_date} 共 {len(snapshot)} 条")


def load_snapshot_from_db(trade_date: str, db_path: Path = DB_PATH) -> pd.DataFrame:
    """从数据库加载全市场快照。"""
    if not db_path.exists():
        return pd.DataFrame()
    
    conn = sqlite3.connect(db_path)
    df = pd.read_sql(f"SELECT * FROM daily_snapshot WHERE trade_date = '{trade_date}'", conn)
    conn.close()
    
    if len(df) > 0:
        print(f"[DB] 从本地数据库加载快照: {trade_date} 共 {len(df)} 条")
    return df


def query_consecutive_boards(trade_date: str = None, min_days: int = 2, db_path: Path = DB_PATH):
    """查询连板数据。"""
    conn = sqlite3.connect(db_path)
    if trade_date is None:
        trade_date = datetime.now().strftime("%Y%m%d")
    sql = f"SELECT * FROM consecutive_boards WHERE trade_date = '{trade_date}' AND consecutive_days >= {min_days} ORDER BY consecutive_days DESC, amount_yi DESC"
    df = pd.read_sql(sql, conn)
    conn.close()
    return df


def query_limit_up_history(symbol: str, days: int = 30, db_path: Path = DB_PATH):
    """查询个股近期涨停历史。"""
    conn = sqlite3.connect(db_path)
    end_date = datetime.now().strftime("%Y%m%d")
    start_date = (datetime.now() - timedelta(days=days)).strftime("%Y%m%d")
    sql = f"SELECT trade_date, name, change_pct, amount_yi, consecutive_days FROM consecutive_boards WHERE symbol = '{symbol}' AND trade_date BETWEEN '{start_date}' AND '{end_date}' ORDER BY trade_date DESC"
    df = pd.read_sql(sql, conn)
    conn.close()
    return df


# =============================================================================
# MetaManager 集成层 (P1)
# =============================================================================

class MetaDBManager:
    """统一元数据查询入口 — 封装 L1/L2/L3 查询能力"""

    def __init__(self):
        self._mm = None

    def _get_mm(self):
        if self._mm is None:
            import sys
            sys.path.insert(0, '/mnt/agents/output')
            sys.path.insert(0, '/mnt/agents/output/market_analyzer/data')
            from meta_manager import get_meta_manager
            self._mm = get_meta_manager(auto_load=True)
        return self._mm

    def get_stock_blocks(self, symbol: str, source: str = None) -> pd.DataFrame:
        """查个股所属板块 (L1内存, O(1))"""
        mm = self._get_mm()
        blocks = mm.get_blocks_by_symbol(symbol, source=source)
        return pd.DataFrame(blocks) if blocks else pd.DataFrame()

    def get_block_stocks(self, block_name: str) -> pd.DataFrame:
        """查板块成分股 (L1内存, O(1))"""
        mm = self._get_mm()
        symbols = mm.get_symbols_by_block(block_name)
        if not symbols:
            return pd.DataFrame()
        df = pd.DataFrame({"symbol": symbols})
        df["name"] = df["symbol"].apply(
            lambda s: (mm.get_stock_info(s) or {}).get("name")
        )
        return df

    def get_concept_heatmap(self) -> pd.DataFrame:
        """概念板块热力图"""
        mm = self._get_mm()
        df = mm.get_all_blocks_df(source="概念板块")
        if df.empty:
            return df
        df["actual_member_count"] = df["block_id"].map(
            lambda x: len(mm._block_to_symbols.get(x, []))
        )
        return df[["block_id", "name", "member_count", "actual_member_count"]]

    def get_symbol_block_tags(self, symbol: str) -> dict:
        """获取个股板块标签"""
        mm = self._get_mm()
        return {
            "concepts": [b["name"] for b in mm.get_concepts_by_symbol(symbol)],
            "styles": [b["name"] for b in mm.get_styles_by_symbol(symbol)],
            "indices": [b["name"] for b in mm.get_indices_by_symbol(symbol)],
        }

    def get_stock_info(self, symbol: str) -> dict:
        return self._get_mm().get_stock_info(symbol) or {}

    def get_all_symbols(self) -> list:
        return list(self._get_mm()._stock_map.keys())


# 全局单例
_meta_db_manager = None

def get_meta_db_manager() -> MetaDBManager:
    global _meta_db_manager
    if _meta_db_manager is None:
        _meta_db_manager = MetaDBManager()
    return _meta_db_manager


# 快捷函数
def get_stock_blocks(symbol: str, source: str = None) -> pd.DataFrame:
    return get_meta_db_manager().get_stock_blocks(symbol, source)

def get_block_stocks(block_name: str) -> pd.DataFrame:
    return get_meta_db_manager().get_block_stocks(block_name)

def get_concept_heatmap() -> pd.DataFrame:
    return get_meta_db_manager().get_concept_heatmap()


if __name__ == "__main__":
    init_database()
    print("数据库管理器已就绪")
