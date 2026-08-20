#!/usr/bin/env python3
"""
pytdx 修复最终验证测试
========================
分段修复验证：
1. Bug 2: get_volume(0) 异常浮点
2. Bug 1: get_minute_time_data 当日分时异常 → 应用层回退
3. Bug 3: 涨跌停价应用层计算
4. 数据清洗层验证
"""

import sys
sys.path.insert(0, "/mnt/agents/output")

from pytdx.hq import TdxHq_API
from pytdx_patched_utils import PatchedTdxHq_API, safe_to_df, check_data_quality
from pytdx.helper import get_volume
from datetime import datetime

HOST, PORT = '218.75.126.9', 7709
TODAY = int(datetime.now().strftime('%Y%m%d'))

results = {}

def test_bug2():
    """Bug 2: get_volume(0) 应返回 0 而非异常浮点"""
    r = get_volume(0)
    ok = (r == 0)
    results['Bug2_get_volume(0)'] = ok
    print(f"  get_volume(0) = {r} {'✅' if ok else '❌'}")
    
    # 验证正常值不受影响
    r2 = get_volume(0x40800000)
    ok2 = r2 > 0
    print(f"  get_volume(0x40800000) = {r2} {'✅' if ok2 else '❌'}")
    return ok

def test_bug1():
    """Bug 1: 当日分时异常，回退历史分时正常"""
    api = PatchedTdxHq_API()
    with api.connect(HOST, PORT):
        # 当日分时（已知异常）
        raw_today = api.get_minute_time_data(0, '000001')
        today_ok = False
        if raw_today:
            prices = [x['price'] for x in raw_today]
            vols = [x['vol'] for x in raw_today]
            today_abnormal = max(prices) > 10000 or min(prices) < 0.01 or any(v < 0 for v in vols)
            print(f"  当日分时: price=[{min(prices):.2f}~{max(prices):.2f}], vol=[{min(vols)}~{max(vols)}] {'⚠️ 异常(预期)' if today_abnormal else '✅ 正常'}")
        
        # 安全接口（自动回退）
        safe_data = api.get_minute_time_data_safe(0, '000001', date=TODAY)
        safe_ok = False
        if safe_data:
            prices = [x['price'] for x in safe_data]
            vols = [x['vol'] for x in safe_data]
            safe_ok = 0 < min(prices) < 100 and 0 < max(prices) < 100 and all(v >= 0 for v in vols)
            print(f"  安全回退: price=[{min(prices):.2f}~{max(prices):.2f}], vol=[{min(vols)}~{max(vols)}] {'✅ 正常' if safe_ok else '❌ 异常'}")
        
        results['Bug1_minute_time_data'] = safe_ok
        return safe_ok

def test_bug3():
    """Bug 3: 涨跌停价应用层计算"""
    api = PatchedTdxHq_API()
    with api.connect(HOST, PORT):
        df = api.get_security_quotes_safe([(0, '000001'), (1, '600000')])
        
        ok = True
        for _, row in df.iterrows():
            code = row['code']
            lc = row['last_close']
            lu = row['limit_up']
            ld = row['limit_down']
            
            expected_lu = round(lc * 1.10, 2)
            expected_ld = round(lc * 0.90, 2)
            
            match_lu = abs(lu - expected_lu) < 0.05
            match_ld = abs(ld - expected_ld) < 0.05
            
            status = '✅' if (match_lu and match_ld) else '❌'
            print(f"  {code}: last_close={lc}, limit_up={lu}(期望{expected_lu}), limit_down={ld}(期望{expected_ld}) {status}")
            ok = ok and match_lu and match_ld
        
        results['Bug3_limit_price'] = ok
        return ok

def test_kline_clean():
    """K线数据清洗验证"""
    api = PatchedTdxHq_API()
    with api.connect(HOST, PORT):
        df = api.get_security_bars_safe(9, 0, '000001', 0, 10)
        
        # 检查异常浮点
        abnormal = False
        for col in ['vol', 'amount']:
            if col in df.columns:
                has_abnormal = df[col].apply(lambda x: isinstance(x, float) and 0 < abs(x) < 1e-10).any()
                if has_abnormal:
                    abnormal = True
                    print(f"  ⚠️ {col} 存在异常浮点")
        
        # 检查成交量类型
        vol_is_int = pd.api.types.is_integer_dtype(df['vol']) if 'vol' in df.columns else False
        
        ok = not abnormal and vol_is_int
        print(f"  vol类型={df['vol'].dtype}, 异常浮点={abnormal} {'✅' if ok else '❌'}")
        
        results['Kline_clean'] = ok
        return ok

def test_index_quotes():
    """指数行情验证（买卖盘应为垃圾值，price正常）"""
    api = PatchedTdxHq_API()
    with api.connect(HOST, PORT):
        df = api.get_security_quotes_safe([(1, '000001')])
        
        price_ok = 3000 < df['price'].iloc[0] < 4000
        print(f"  上证指数 price={df['price'].iloc[0]} {'✅' if price_ok else '❌'}")
        
        # 指数买卖盘是垃圾值，这是已知限制
        bid1 = df['bid1'].iloc[0]
        bid_abnormal = bid1 > 100000
        print(f"  指数bid1={bid1} {'⚠️ 垃圾值(预期)' if bid_abnormal else '✅ 正常'}")
        
        results['Index_quotes'] = price_ok
        return price_ok

print("=" * 60)
print("pytdx 分段修复最终验证")
print("=" * 60)

import pandas as pd

test_bug2()
test_bug1()
test_bug3()
test_kline_clean()
test_index_quotes()

print("\n" + "=" * 60)
print("修复状态汇总")
print("=" * 60)

for name, ok in results.items():
    print(f"  {'✅' if ok else '❌'} {name}")

passed = sum(1 for v in results.values() if v)
total = len(results)
print(f"\n  通过: {passed}/{total}")

if passed == total:
    print("\n  🎉 所有修复验证通过！")
else:
    print(f"\n  ⚠️ {total - passed} 项未通过")
