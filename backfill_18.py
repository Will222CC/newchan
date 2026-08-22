#!/usr/bin/env python3
import os, sys, pickle, time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import pandas as pd
import numpy as np

sys.path.insert(0, "/mnt/agents/output/easy_tdx/src")

# 绕过 __init__.py 版本检查，直接导入核心模块
from easy_tdx.client import TdxClient
from easy_tdx.models.enums import Market, KlineCategory
from easy_tdx.config import get_known_hosts, get_port
from easy_tdx.transport.sync import ping_all

TARGET_DATE = "20260818"
NUM_WORKERS = 4
TIMEOUT = 15
BASE_DIR = Path("/mnt/agents/output/market_data")

with open('/tmp/codes_pool.pkl', 'rb') as f:
    ALL_CODES = pickle.load(f)

print("Pinging hosts...")
hosts = get_known_hosts()[:12]
ranked = ping_all(hosts, get_port(), 3.0)
HOSTS = [h for h, _ in ranked[:NUM_WORKERS]]
print(f"Top hosts: {HOSTS}")

def get_board_type(symbol):
    code = symbol[2:] if len(symbol) > 2 else symbol
    if code.startswith(("60", "00")): return "主板"
    elif code.startswith("68"): return "科创板"
    elif code.startswith("30"): return "创业板"
    elif code.startswith(("43", "83", "87", "88", "92")): return "北交所"
    return "其他"

def worker_fetch(args):
    host, codes, worker_id = args
    results = []
    try:
        with TdxClient(host=host, timeout=TIMEOUT) as client:
            for idx, (cat, prefix, code, name) in enumerate(codes):
                try:
                    market = {"sh": Market.SH, "sz": Market.SZ, "bj": Market.BJ}[prefix]
                    if cat == "index":
                        df = client.get_index_bars(market, code, KlineCategory.DAY, 0, 15)
                    else:
                        df = client.get_security_bars(market, code, KlineCategory.DAY, 0, 15)
                    if df.empty or "date" not in df.columns:
                        continue
                    df["date"] = pd.to_datetime(df["date"])
                    match = df[df["date"].dt.strftime("%Y%m%d") == TARGET_DATE]
                    if match.empty:
                        continue
                    row = match.iloc[0]
                    match_idx = match.index[0]
                    next_idx = match_idx + 1
                    prev_close = float(df.loc[next_idx, "close"]) if next_idx < len(df) else float(row["open"])
                    change = float(row["close"]) - prev_close
                    change_pct = round(change / prev_close * 100, 3) if prev_close > 0 else 0.0
                    results.append({
                        "_raw_code": f"{prefix}{code}", "market": prefix, "name": name, "code": code,
                        "price": float(row["close"]), "close_yesterday": prev_close,
                        "open": float(row["open"]), "high": float(row["high"]), "low": float(row["low"]),
                        "volume": int(float(row["vol"])), "amount": float(row["amount"]) / 10000.0,
                        "change_pct": change_pct, "change": round(change, 2),
                        "change_pct_calc": change_pct, "category": cat,
                    })
                except Exception:
                    continue
                if (idx + 1) % 300 == 0:
                    print(f"  [W{worker_id}] {idx+1}/{len(codes)} done, {len(results)} valid")
    except Exception as e:
        print(f"  [W{worker_id}] Error: {e}")
    print(f"  [W{worker_id}] DONE: {len(results)}/{len(codes)} valid")
    return results

def process_to_snapshot(records, trade_date):
    if not records:
        return pd.DataFrame()
    df = pd.DataFrame(records)
    for col in ["bid_volume", "ask_volume", "turnover", "pe_ttm", "pb",
                "mkt_cap_float", "mkt_cap_total", "limit_up", "limit_down",
                "avg_cost", "pe_dynamic", "pe_static", "volume_ratio",
                "committee", "amplitude", "mkt_cap_float_yi", "mkt_cap_total_yi"]:
        df[col] = np.nan
    df["price_volume"] = df.apply(lambda r: f"{r['price']}/{r.get('volume', 0)}/{r.get('amount', 0)*10000}", axis=1)
    df["volume_hand"] = df["volume"].astype(str)
    df["amount_yi"] = (df["amount"] / 10000.0).round(2)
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

def main():
    print(f"=== Backfill {TARGET_DATE} ===")
    print(f"Codes: {len(ALL_CODES)}, Workers: {NUM_WORKERS}")
    group_size = (len(ALL_CODES) + NUM_WORKERS - 1) // NUM_WORKERS
    groups = [ALL_CODES[i:i+group_size] for i in range(0, len(ALL_CODES), NUM_WORKERS)]
    t0 = time.time()
    all_records = []
    with ThreadPoolExecutor(max_workers=NUM_WORKERS) as executor:
        futures = []
        for i, g in enumerate(groups):
            if i < len(HOSTS):
                futures.append(executor.submit(worker_fetch, (HOSTS[i], g, i)))
        for f in as_completed(futures):
            all_records.extend(f.result())
    t1 = time.time()
    print(f"\nFetched {len(all_records)} records in {t1-t0:.1f}s")
    df = process_to_snapshot(all_records, TARGET_DATE)
    save_dir = BASE_DIR / "2026" / "08" / "18"
    save_dir.mkdir(parents=True, exist_ok=True)
    parquet_path = save_dir / f"{TARGET_DATE}.parquet"
    from parquet_utils import save_parquet
    save_parquet(df, parquet_path, compression='zstd')
    df_ref = pd.read_parquet(BASE_DIR / "2026" / "08" / "19" / "20260819.parquet")
    print(f"[VERIFY] Columns match: {list(df.columns) == list(df_ref.columns)}")
    print(f"[VERIFY] Shape: {df.shape} (ref: {df_ref.shape})")
    print(f"[SAVE] {parquet_path} ({parquet_path.stat().st_size/1024:.1f} KB)")
    print("=== DONE ===")

if __name__ == "__main__":
    main()
