#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
8月历史快照补全脚本 — 多线程并发版
绕过 easy_tdx __init__.py 版本检查
"""

import os
import sys
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

import pandas as pd
import numpy as np

sys.path.insert(0, "/mnt/agents/output/easy_tdx/src")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# 绕过 __init__.py，直接导入核心模块
from easy_tdx.client import TdxClient
from easy_tdx.models.enums import Market, KlineCategory
from easy_tdx.config import get_known_hosts, get_port
from easy_tdx.transport.sync import ping_all

from market_analyzer.data.markets import get_code_category

BASE_DIR = Path("/mnt/agents/output/market_data")
NUM_WORKERS = 4
TIMEOUT = 15.0


def build_all_codes():
    codes = []
    # 指数
    index_codes = [
        (Market.SH, "000001", "sh000001", "上证指数"),
        (Market.SZ, "399001", "sz399001", "深证成指"),
        (Market.SZ, "399006", "sz399006", "创业板指"),
        (Market.SH, "000300", "sh000300", "沪深300"),
        (Market.SH, "000905", "sh000905", "中证500"),
        (Market.SH, "000016", "sh000016", "上证50"),
        (Market.SH, "000688", "sh000688", "科创50"),
        (Market.BJ, "899050", "bj899050", "北证50"),
    ]
    for m, c, sym, name in index_codes:
        codes.append(("index", m, c, sym, name))

    # 沪市
    for i in range(600000, 601000):
        codes.append(("stock", Market.SH, str(i), f"sh{i}", ""))
    for i in range(601000, 602000):
        codes.append(("stock", Market.SH, str(i), f"sh{i}", ""))
    for i in range(603000, 606000):
        codes.append(("stock", Market.SH, str(i), f"sh{i}", ""))
    for i in range(688000, 689000):
        codes.append(("stock", Market.SH, str(i), f"sh{i}", ""))

    # 深市
    for i in range(1, 2000):
        codes.append(("stock", Market.SZ, f"{i:06d}", f"sz{i:06d}", ""))
    for i in range(2001, 3000):
        codes.append(("stock", Market.SZ, f"{i:06d}", f"sz{i:06d}", ""))
    for i in range(300001, 302000):
        codes.append(("stock", Market.SZ, f"{i:06d}", f"sz{i:06d}", ""))

    # 北交所
    for i in range(430000, 430500):
        codes.append(("stock", Market.BJ, str(i), f"bj{i}", ""))
    for i in range(830000, 830500):
        codes.append(("stock", Market.BJ, str(i), f"bj{i}", ""))
    for i in range(870000, 870500):
        codes.append(("stock", Market.BJ, str(i), f"bj{i}", ""))
    for i in range(920000, 920500):
        codes.append(("stock", Market.BJ, str(i), f"bj{i}", ""))

    return codes


def get_board_type(symbol):
    code = symbol[2:] if len(symbol) > 2 else symbol
    if code.startswith("60") or code.startswith("00"):
        return "主板"
    elif code.startswith("68"):
        return "科创板"
    elif code.startswith("30"):
        return "创业板"
    elif code.startswith(("43", "83", "87", "88", "92")):
        return "北交所"
    return "其他"


def worker_fetch(args):
    host, codes, target_date_str, worker_id = args
    results = []

    try:
        with TdxClient(host=host, timeout=TIMEOUT) as client:
            for idx, (cat, market, code, symbol, name) in enumerate(codes):
                try:
                    if cat == "index":
                        df = client.get_index_bars(market, code, KlineCategory.DAY, 0, 15)
                    else:
                        df = client.get_security_bars(market, code, KlineCategory.DAY, 0, 15)

                    if df.empty or "date" not in df.columns:
                        continue

                    df["date"] = pd.to_datetime(df["date"])
                    match = df[df["date"].dt.strftime("%Y%m%d") == target_date_str]
                    if match.empty:
                        continue

                    row = match.iloc[0]
                    match_idx = match.index[0]
                    next_idx = match_idx + 1
                    if next_idx < len(df):
                        prev_close = float(df.loc[next_idx, "close"])
                    else:
                        prev_close = float(row["open"])

                    change = float(row["close"]) - prev_close
                    change_pct = round(change / prev_close * 100, 3) if prev_close > 0 else 0.0

                    record = {
                        "_raw_code": symbol,
                        "market": symbol[:2],
                        "name": name,
                        "code": code,
                        "price": float(row["close"]),
                        "close_yesterday": prev_close,
                        "open": float(row["open"]),
                        "high": float(row["high"]),
                        "low": float(row["low"]),
                        "volume": int(float(row["vol"])),
                        "amount": float(row["amount"]) / 10000.0,
                        "change_pct": change_pct,
                        "change": round(change, 2),
                        "change_pct_calc": change_pct,
                        "category": cat,
                    }
                    results.append(record)

                except Exception:
                    continue

                if (idx + 1) % 200 == 0:
                    print(f"  [W{worker_id}] {idx+1}/{len(codes)} done, {len(results)} valid")
    except Exception as e:
        print(f"  [W{worker_id}] Connection error: {e}")

    print(f"  [W{worker_id}] DONE: {len(results)}/{len(codes)} valid")
    return results


def process_to_snapshot(records, trade_date):
    if not records:
        return pd.DataFrame()

    df = pd.DataFrame(records)

    df["bid_volume"] = np.nan
    df["ask_volume"] = np.nan
    df["price_volume"] = df.apply(
        lambda r: f"{r['price']}/{r.get('volume', 0)}/{r.get('amount', 0)*10000}", axis=1
    )
    df["volume_hand"] = df["volume"].astype(str)
    df["amount_yi"] = (df["amount"] / 10000.0).round(2)
    df["turnover"] = np.nan
    df["pe_ttm"] = np.nan
    df["pb"] = np.nan
    df["mkt_cap_float"] = np.nan
    df["mkt_cap_total"] = np.nan
    df["limit_up"] = np.nan
    df["limit_down"] = np.nan
    df["avg_cost"] = np.nan
    df["pe_dynamic"] = np.nan
    df["pe_static"] = np.nan
    df["volume_ratio"] = np.nan
    df["committee"] = np.nan
    df["amplitude"] = np.nan
    df["mkt_cap_float_yi"] = np.nan
    df["mkt_cap_total_yi"] = np.nan
    df["board_type"] = df["_raw_code"].apply(get_board_type)
    df["is_limit_up"] = False
    df["is_limit_down"] = False
    df["is_limit_up_exact"] = False
    df["is_limit_down_exact"] = False
    df["snapshot_time"] = f"{trade_date[:4]}-{trade_date[4:6]}-{trade_date[6:]} 15:00:00"
    df["trade_date"] = trade_date

    target_cols = [
        "_raw_code", "market", "name", "code", "price", "close_yesterday", "open",
        "volume", "bid_volume", "ask_volume", "change_pct", "high", "low",
        "price_volume", "volume_hand", "amount", "turnover", "pe_ttm", "pb",
        "mkt_cap_float", "mkt_cap_total", "limit_up", "limit_down", "avg_cost",
        "pe_dynamic", "pe_static", "volume_ratio", "committee", "amplitude",
        "category", "change", "change_pct_calc", "mkt_cap_float_yi",
        "mkt_cap_total_yi", "amount_yi", "board_type", "is_limit_up",
        "is_limit_down", "is_limit_up_exact", "is_limit_down_exact",
        "snapshot_time", "trade_date",
    ]
    for col in target_cols:
        if col not in df.columns:
            df[col] = np.nan if col not in ["snapshot_time", "trade_date", "category"] else ""

    return df[target_cols]


def save_snapshot(df, save_dir, trade_date):
    parquet_path = save_dir / f"{trade_date}.parquet"
    from parquet_utils import save_parquet
    save_parquet(df, parquet_path, compression='zstd')
    print(f"[SAVE] Parquet: {parquet_path} ({parquet_path.stat().st_size/1024:.1f} KB)")


def main():
    trade_date = "20260818"
    print(f"=== Backfill {trade_date} ===")

    hosts = get_known_hosts()[:12]
    ranked = ping_all(hosts, get_port(), 3.0)
    top_hosts = [h for h, _ in ranked[:NUM_WORKERS]]
    print(f"Top hosts: {top_hosts}")

    all_codes = build_all_codes()
    print(f"Total codes: {len(all_codes)}")

    group_size = (len(all_codes) + NUM_WORKERS - 1) // NUM_WORKERS
    groups = [all_codes[i:i+group_size] for i in range(0, len(all_codes), NUM_WORKERS)]

    t0 = time.time()
    all_records = []
    with ThreadPoolExecutor(max_workers=NUM_WORKERS) as executor:
        futures = []
        for i, g in enumerate(groups):
            if i < len(top_hosts):
                args = (top_hosts[i], g, trade_date, i)
                f = executor.submit(worker_fetch, args)
                futures.append(f)

        for f in as_completed(futures):
            all_records.extend(f.result())

    t1 = time.time()
    print(f"\nFetched {len(all_records)} records in {t1-t0:.1f}s")

    df = process_to_snapshot(all_records, trade_date)
    save_dir = BASE_DIR / "2026" / "08" / "18"
    save_dir.mkdir(parents=True, exist_ok=True)
    save_snapshot(df, save_dir, trade_date)

    df_ref = pd.read_parquet(BASE_DIR / "2026" / "08" / "19" / "20260819.parquet")
    print(f"\n[VERIFY] Columns match: {list(df.columns) == list(df_ref.columns)}")
    print(f"[VERIFY] Shape: {df.shape} (ref: {df_ref.shape})")
    print(f"[VERIFY] Categories: {df['category'].value_counts().to_dict()}")
    print("=== DONE ===")


if __name__ == "__main__":
    main()
