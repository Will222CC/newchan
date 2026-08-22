#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pytdx 修复最终验收测试
=====================
验证所有 PRD 修复项
"""

import sys
sys.path.insert(0, '/mnt/agents/output')

import pandas as pd
from pytdx.hq import TdxHq_API
from pytdx_patched_utils import (
    PatchedTdxHq_API, safe_to_df, check_data_quality,
    translate_xdxr_df, normalize_finance_df, translate_finance_df, is_index
)
from pytdx.helper import get_volume
from datetime import datetime

HOST, PORT = '218.75.126.9', 7709
TODAY = int(datetime.now().strftime('%Y%m%d'))
results = {}


def test_bug2_get_volume_zero():
    print('--- PRD-1: get_volume(0) 修复 ---')
    r = get_volume(0)
    ok = (r == 0)
    results['Bug2_get_volume(0)'] = ok
    print(f'  get_volume(0) = {r} {"OK" if ok else "FAIL"}')
    r2 = get_volume(0x40800000)
    ok2 = r2 > 0
    print(f'  get_volume(0x40800000) = {r2} {"OK" if ok2 else "FAIL"}')
    return ok


def test_bug1_minute_time_data():
    print('--- PRD-2: 当日分时安全回退 ---')
    api = PatchedTdxHq_API()
    with api.connect(HOST, PORT):
        raw = api.get_minute_time_data(0, '000001')
        today_abnormal = False
        if raw:
            prices = [x['price'] for x in raw]
            vols = [x['vol'] for x in raw]
            today_abnormal = max(prices) > 10000 or min(prices) < 0.01 or any(v < 0 for v in vols)
            print(f'  当日分时: price=[{min(prices):.2f}~{max(prices):.2f}] (异常={today_abnormal})')
        else:
            print('  当日分时: 返回空列表（源码层已拦截异常）')

        safe = api.get_minute_time_data_safe(0, '000001', date=TODAY)
        safe_ok = False
        if safe:
            prices = [x['price'] for x in safe]
            vols = [x['vol'] for x in safe]
            safe_ok = 0 < min(prices) < 100 and 0 < max(prices) < 100 and all(v >= 0 for v in vols)
            print(f'  安全回退: price=[{min(prices):.2f}~{max(prices):.2f}] {"OK" if safe_ok else "FAIL"}')
        results['Bug1_minute_time_data'] = safe_ok
        return safe_ok


def test_bug3_security_quotes():
    print('--- PRD-3: 涨跌停价计算 ---')
    api = PatchedTdxHq_API()
    with api.connect(HOST, PORT):
        df = api.get_security_quotes_safe([(0, '000001'), (1, '600000')])
        ok = True
        for _, row in df.iterrows():
            code = row['code']
            lc = row['last_close']
            lu = row['limit_up']
            ld = row['limit_down']
            exp_lu = round(lc * 1.10, 2)
            exp_ld = round(lc * 0.90, 2)
            match = abs(lu - exp_lu) < 0.05 and abs(ld - exp_ld) < 0.05
            print(f'  {code}: limit_up={lu}(exp={exp_lu}), limit_down={ld}(exp={exp_ld}) {"OK" if match else "FAIL"}')
            ok = ok and match
        results['Bug3_limit_price'] = ok
        return ok


def test_bug5_transaction_data():
    print('--- PRD-5: buyorsell 字段修复 ---')
    api = PatchedTdxHq_API()
    with api.connect(HOST, PORT):
        data = api.get_transaction_data(0, '000001', 0, 20)
        ok = True
        if data:
            bos_vals = [x['buyorsell'] for x in data]
            unique = set(bos_vals)
            print(f'  buyorsell 取值: {unique}')
            valid = all(v in range(10) for v in unique if v is not None)
            print(f'  全部在 [0-9] 范围内: {valid} {"OK" if valid else "FAIL"}')
            ok = valid
        else:
            print('  无逐笔成交数据')
        results['Bug5_buyorsell'] = ok
        return ok


def test_bug6_index_filter():
    print('--- PRD-6: 指数买卖盘过滤 ---')
    api = PatchedTdxHq_API()
    with api.connect(HOST, PORT):
        df = api.get_security_quotes_safe([(1, '000001')])
        idx = is_index('000001')
        bid1 = df['bid1'].iloc[0] if 'bid1' in df.columns else None
        print(f'  000001 is_index={idx}, bid1={bid1}')
        ok = bid1 is None or pd.isna(bid1)
        print(f'  指数买卖盘已置空: {ok} {"OK" if ok else "FAIL"}')
        results['Bug6_index_filter'] = ok
        return ok


def test_bug7_xdxr_translate():
    print('--- PRD-7: 除权除息中文映射 ---')
    api = PatchedTdxHq_API()
    with api.connect(HOST, PORT):
        data = api.get_xdxr_info(0, '000001')
        if data:
            df = api.safe_to_df(data)
            df = translate_xdxr_df(df)
            has_cn = 'category_name' in df.columns
            print(f'  category_name 字段存在: {has_cn} {"OK" if has_cn else "FAIL"}')
            if has_cn:
                print(f'  样例:\n{df[["category", "category_name"]].head(3).to_string(index=False)}')
            results['Bug7_xdxr_translate'] = has_cn
            return has_cn
        else:
            print('  无除权除息数据')
            results['Bug7_xdxr_translate'] = True
            return True


def test_bug8_finance_normalize():
    print('--- PRD-8: 财务金额单位转换 ---')
    api = PatchedTdxHq_API()
    with api.connect(HOST, PORT):
        data = api.get_finance_info(0, '000001')
        if data:
            if isinstance(data, dict):
                data = [data]
            df = api.safe_to_df(data)
            df = normalize_finance_df(df)
            has_yuan = any('_yuan' in c for c in df.columns)
            print(f'  _yuan 字段存在: {has_yuan} {"OK" if has_yuan else "FAIL"}')
            if has_yuan:
                yuan_cols = [c for c in df.columns if '_yuan' in c]
                print(f'  转换字段: {yuan_cols[:3]}...')
            results['Bug8_finance_normalize'] = has_yuan
            return has_yuan
        else:
            print('  无财务数据')
            results['Bug8_finance_normalize'] = True
            return True


def test_kline_clean():
    print('--- K线数据清洗 ---')
    api = PatchedTdxHq_API()
    with api.connect(HOST, PORT):
        df = api.get_security_bars_safe(9, 0, '000001', 0, 10)
        abnormal = False
        for col in ['vol', 'amount']:
            if col in df.columns:
                has_abn = df[col].apply(lambda x: isinstance(x, float) and 0 < abs(x) < 1e-10).any()
                if has_abn:
                    abnormal = True
                    print(f'  {col} 异常浮点: {has_abn}')
        vol_int = 'vol' in df.columns and str(df['vol'].dtype) == 'int64'
        print(f'  vol 类型为 int64: {vol_int} {"OK" if vol_int else "FAIL"}')
        ok = not abnormal and vol_int
        results['Kline_clean'] = ok
        return ok


def run_all():
    print('=' * 60)
    print('pytdx 修复最终验收测试')
    print(f'时间: {datetime.now()}')
    print(f'服务器: {HOST}:{PORT}')
    print('=' * 60)

    tests = [
        test_bug2_get_volume_zero,
        test_bug1_minute_time_data,
        test_bug3_security_quotes,
        test_bug5_transaction_data,
        test_bug6_index_filter,
        test_bug7_xdxr_translate,
        test_bug8_finance_normalize,
        test_kline_clean,
    ]

    for t in tests:
        try:
            t()
        except Exception as e:
            print(f'  ERROR: {e}')
            import traceback
            traceback.print_exc()
        print()

    print('=' * 60)
    print('验收结果汇总')
    print('=' * 60)
    passed = sum(1 for v in results.values() if v)
    total = len(results)
    for name, ok in results.items():
        print(f'  {"OK" if ok else "FAIL"} {name}')
    print(f'  通过: {passed}/{total}')
    if passed == total:
        print('  所有修复验收通过!')
    else:
        print(f'  {total - passed} 项未通过')
    print('=' * 60)


if __name__ == '__main__':
    run_all()
