#!/usr/bin/env python3
"""批量拉取ChanLens历史快照数据并归档"""

import requests
import pandas as pd
import numpy as np
from pathlib import Path
import shutil
import time

BASE_DIR = Path("/mnt/agents/output/market_data")
# TOKEN: 从环境变量读取，避免硬编码
import os
TOKEN = os.environ.get("GITHUB_TOKEN", "")
HEADERS = {"Authorization": f"token {TOKEN}"} if TOKEN else {}

index_name_map = {
    'sh000001': '上证指数', 'sh000002': 'A股指数', 'sh000003': 'B股指数',
    'sh000004': '工业指数', 'sh000005': '商业指数', 'sh000006': '地产指数',
    'sh000007': '公用指数', 'sh000008': '综合指数', 'sh000009': '上证380',
    'sh000010': '上证180', 'sh000011': '基金指数', 'sh000012': '国债指数',
    'sh000013': '企债指数', 'sh000015': '红利指数', 'sh000016': '上证50',
    'sh000017': '新综指', 'sh000300': '沪深300', 'sh000905': '中证500',
    'sh000852': '中证1000', 'sh000688': '科创50',
    'sz399001': '深证成指', 'sz399002': '深成指R', 'sz399003': '成份B指',
    'sz399004': '深证100R', 'sz399005': '中小板指', 'sz399006': '创业板指',
    'sz399007': '深证300', 'sz399008': '中小300', 'sz399009': '深证200',
    'sz399010': '深证700', 'sz399011': '深证1000', 'sz399012': '创业300',
    'sz399015': '中小100', 'sz399016': '深证创新', 'sz399673': '创业板50',
    'bj899050': '北证50',
}

def get_category(row):
    symbol = row['_raw_code']
    code = str(row['code'])
    if symbol in index_name_map:
        return 'index'
    elif code.startswith(('510', '511', '512', '513', '515', '516', '518', '588',
                          '560', '561', '562', '563', '159', '160', '161', '162',
                          '163', '164', '165', '166', '167', '168', '169')):
        return 'fund'
    elif code.startswith(('110', '111', '113', '118', '132', '123', '127', '128', '131')):
        return 'bond'
    else:
        return 'stock'

def get_board_type(symbol):
    code = symbol[2:] if len(symbol) > 2 else symbol
    if code.startswith(("60", "00")): return "主板"
    elif code.startswith("68"): return "科创板"
    elif code.startswith("30"): return "创业板"
    elif code.startswith(("43", "83", "87", "88", "92")): return "北交所"
    return "其他"

def is_limit_up_pct(row):
    pct = row['change_pct']
    if pd.isna(pct): return False
    board = row['board_type']
    if board in ('科创板', '创业板'): return pct >= 19.98
    elif board == '北交所': return pct >= 29.98
    else: return pct >= 9.98

def is_limit_down_pct(row):
    pct = row['change_pct']
    if pd.isna(pct): return False
    board = row['board_type']
    if board in ('科创板', '创业板'): return pct <= -19.98
    elif board == '北交所': return pct <= -29.98
    else: return pct <= -9.98

def convert_chanlens_to_local(df_src, trade_date):
    df = pd.DataFrame()
    df['_raw_code'] = df_src['symbol']
    df['market'] = df_src['symbol'].str[:2]
    df['name'] = df_src['name']
    df['code'] = df_src['code'].astype(str)
    df['price'] = df_src['current']
    df['close_yesterday'] = df_src['yesterday_close']
    df['open'] = df_src['open']
    df['high'] = df_src['high']
    df['low'] = df_src['low']
    df['volume'] = df_src['volume']
    df['bid_volume'] = df_src['bid1_vol'].fillna(0)
    df['ask_volume'] = df_src['ask1_vol'].fillna(0)
    df['change_pct'] = df_src['change_pct']
    df['change'] = df_src['change']
    df['change_pct_calc'] = df_src['change_pct']
    df['amplitude'] = df_src['amplitude']
    df['volume_hand'] = df_src['volume_hand'].astype(str)
    df['amount'] = df_src['amount'] / 10000.0
    df['amount_yi'] = df_src['amount_wan'] / 10000.0
    df['price_volume'] = df.apply(lambda r: f"{r['price']}/{r['volume']}/{r['amount']*10000}", axis=1)
    df['turnover'] = df_src['turnover_rate']
    df['pe_ttm'] = df_src['pe']
    df['pb'] = df_src['pb']
    df['volume_ratio'] = df_src['volume_ratio']
    df['mkt_cap_float_yi'] = df_src['market_cap_circ']
    df['mkt_cap_total_yi'] = df_src['market_cap_total']
    df['limit_up'] = df_src['limit_up']
    df['limit_down'] = df_src['limit_down']
    for col in ['avg_cost', 'pe_dynamic', 'pe_static', 'committee', 'mkt_cap_float', 'mkt_cap_total']:
        df[col] = np.nan
    df['category'] = df.apply(get_category, axis=1)
    df['board_type'] = df['_raw_code'].apply(get_board_type)
    df['is_limit_up'] = df.apply(is_limit_up_pct, axis=1)
    df['is_limit_down'] = df.apply(is_limit_down_pct, axis=1)
    df['is_limit_up_exact'] = False
    df['is_limit_down_exact'] = False
    df['snapshot_time'] = df_src['date'].astype(str) + ' ' + df_src['time'].astype(str)
    df['trade_date'] = trade_date
    df['name'] = df.apply(lambda row: index_name_map.get(row['_raw_code'], row['name']), axis=1)
    target_cols = [
        '_raw_code', 'market', 'name', 'code', 'price', 'close_yesterday', 'open',
        'volume', 'bid_volume', 'ask_volume', 'change_pct', 'high', 'low',
        'price_volume', 'volume_hand', 'amount', 'turnover', 'pe_ttm', 'pb',
        'mkt_cap_float', 'mkt_cap_total', 'limit_up', 'limit_down', 'avg_cost',
        'pe_dynamic', 'pe_static', 'volume_ratio', 'committee', 'amplitude',
        'category', 'change', 'change_pct_calc', 'mkt_cap_float_yi',
        'mkt_cap_total_yi', 'amount_yi', 'board_type', 'is_limit_up',
        'is_limit_down', 'is_limit_up_exact', 'is_limit_down_exact',
        'snapshot_time', 'trade_date',
    ]
    return df[target_cols]

def main():
    print("=" * 60)
    print("ChanLens 历史快照批量拉取")
    print("=" * 60)

    # 获取文件列表
    print("\n获取文件列表...")
    resp = requests.get(
        "https://api.github.com/repos/Will222CC/ChanLens/contents/data/cross_section/daily?per_page=100",
        headers=HEADERS, timeout=30
    )
    items = resp.json()
    files = [(i['name'], i['path']) for i in items if i['name'].endswith('.parquet')]
    print(f"发现 {len(files)} 个文件")

    success_count = 0
    fail_count = 0

    for filename, filepath in sorted(files):
        date_str = filename.replace('.parquet', '')
        trade_date = date_str.replace('-', '')

        save_dir = BASE_DIR / date_str[:4] / date_str[5:7] / date_str[8:10]
        parquet_path = save_dir / f"{trade_date}.parquet"

        if parquet_path.exists() and parquet_path.stat().st_size > 10000:
            print(f"[SKIP] {trade_date} already exists")
            success_count += 1
            continue

        try:
            meta_resp = requests.get(
                f"https://api.github.com/repos/Will222CC/ChanLens/contents/{filepath}",
                headers=HEADERS, timeout=30
            )
            meta = meta_resp.json()
            download_url = meta.get('download_url')

            if not download_url:
                print(f"[FAIL] {trade_date}: no download_url")
                fail_count += 1
                continue

            dl_resp = requests.get(download_url, timeout=60)
            if dl_resp.status_code != 200 or len(dl_resp.content) < 1000:
                print(f"[FAIL] {trade_date}: download failed")
                fail_count += 1
                continue

            tmp_path = f"/tmp/chanlens_{trade_date}.parquet"
            with open(tmp_path, 'wb') as f:
                f.write(dl_resp.content)

            df_src = pd.read_parquet(tmp_path)
            df_local = convert_chanlens_to_local(df_src, trade_date)

            save_dir.mkdir(parents=True, exist_ok=True)
            from parquet_utils import save_parquet
            save_parquet(df_local, parquet_path, compression='zstd')

            print(f"[OK] {trade_date}: {len(df_local):,} records")
            success_count += 1
            time.sleep(0.3)

        except Exception as e:
            print(f"[FAIL] {trade_date}: {e}")
            fail_count += 1

    print(f"\n{'=' * 60}")
    print(f"完成: 成功 {success_count}, 失败 {fail_count}")
    print(f"{'=' * 60}")

if __name__ == "__main__":
    main()
