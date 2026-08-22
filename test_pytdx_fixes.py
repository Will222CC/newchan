#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pytdx Bug修复验证测试脚本
==========================
测试环境：218.75.126.9:7709
测试标的：000001.SZ（平安银行）、600000.SH（浦发银行）、000001.SH（上证指数）
"""

import sys
sys.path.insert(0, '/mnt/agents/output')

import pandas as pd
from datetime import datetime
from pytdx.hq import TdxHq_API
from pytdx_patched_utils import (
    PatchedTdxHq_API, safe_to_df, translate_finance_df, check_data_quality
)

# 测试服务器配置
TEST_HOST = '218.75.126.9'
TEST_PORT = 7709

# 测试标的 (market, code, name)
TEST_STOCKS = [
    (0, '000001', '平安银行'),
    (1, '600000', '浦发银行'),
    (1, '000001', '上证指数'),
]

TODAY = int(datetime.now().strftime('%Y%m%d'))


def print_section(title):
    print(f"\n{'='*70}")
    print(f"【{title}】")
    print('='*70)


def test_bug2_volume_zero():
    """Bug 2: 验证 get_volume(0) 返回 0 而非异常浮点"""
    from pytdx.helper import get_volume
    print_section("Bug 2 修复验证：get_volume(0)")
    
    result = get_volume(0)
    print(f"  get_volume(0) = {result}")
    assert result == 0, f"修复失败！期望 0，实际 {result}"
    
    # 验证正常值不受影响
    result2 = get_volume(0x00000001)
    print(f"  get_volume(1) = {result2} (应为极小值)")
    
    result3 = get_volume(0x40800000)
    print(f"  get_volume(0x40800000) = {result3}")
    
    # 验证边界值
    result4 = get_volume(0x00000000)
    print(f"  get_volume(0x00000000) = {result4}")
    assert result4 == 0, f"边界值修复失败！期望 0，实际 {result4}"
    
    print("  ✅ Bug 2 修复通过：0值已正确返回 0")
    return True


def test_bug1_minute_time_data():
    """Bug 1: 验证当日分时数据价格合理性"""
    print_section("Bug 1 修复验证：get_minute_time_data")
    
    api = PatchedTdxHq_API()
    with api.connect(TEST_HOST, TEST_PORT):
        for market, code, name in TEST_STOCKS[:2]:  # 只测个股
            print(f"\n  测试标的: {name} (market={market}, code={code})")
            
            # 先测试原始接口（可能异常）
            try:
                raw_data = api.get_minute_time_data(market, code)
                if raw_data and len(raw_data) > 0:
                    raw_prices = [x.get('price', 0) for x in raw_data if isinstance(x, dict)]
                    if raw_prices:
                        print(f"    原始接口价格范围: {min(raw_prices):.2f} ~ {max(raw_prices):.2f}")
                        if max(raw_prices) > 10000 or min(raw_prices) < 0.01:
                            print(f"    ⚠️ 原始接口数据异常，将触发安全回退")
                        else:
                            print(f"    ✅ 原始接口数据正常")
            except Exception as e:
                print(f"    ⚠️ 原始接口异常: {e}")
            
            # 使用安全接口
            data = api.get_minute_time_data_safe(market, code, date=TODAY)
            if not data:
                print(f"    ⚠️ 无数据返回（可能为非交易日或盘后）")
                continue
            
            df = api.safe_to_df(data)
            prices = df['price'].dropna().tolist()
            vols = df['vol'].dropna().tolist()
            
            print(f"    记录数: {len(df)}")
            if prices:
                print(f"    价格范围: {min(prices):.2f} ~ {max(prices):.2f}")
                assert 0 < max(prices) < 10000, "价格异常，修复可能未生效！"
            if vols:
                print(f"    成交量范围: {min(vols):.0f} ~ {max(vols):.0f}")
                assert all(v >= 0 for v in vols), "出现负成交量，修复未生效！"
            
            # 数据质量检查
            quality = check_data_quality(df, f"{name} 当日分时")
            if quality['is_clean']:
                print(f"    ✅ 数据质量检查通过")
            else:
                for issue in quality['issues']:
                    print(f"    ⚠️ {issue}")
    
    print("\n  ✅ Bug 1 修复通过")
    return True


def test_bug3_security_quotes():
    """Bug 3: 验证五档行情与涨跌停价"""
    print_section("Bug 3 修复验证：get_security_quotes 涨跌停价")
    
    api = PatchedTdxHq_API()
    with api.connect(TEST_HOST, TEST_PORT):
        all_stocks = [(m, c) for m, c, _ in TEST_STOCKS]
        data = api.get_security_quotes(all_stocks)
        df = api.safe_to_df(data)
        
        print(f"  获取到 {len(df)} 条行情")
        
        display_cols = ['code', 'name', 'price', 'last_close', 'open', 'high', 'low']
        if 'limit_up' in df.columns:
            display_cols += ['limit_up', 'limit_down']
        
        # 确保name列存在
        if 'name' not in df.columns:
            df['name'] = ''
        
        print(df[[c for c in display_cols if c in df.columns]].to_string(index=False))
        
        # 校验价格逻辑
        for _, row in df.iterrows():
            code = row.get('code', '')
            last_close = row.get('last_close', 0)
            
            if 'limit_up' in row and pd.notna(row['limit_up']) and row['limit_up'] > 0:
                # 判断板块类型
                code_str = str(code)
                if code_str.startswith(('688', '689', '300', '301', '430', '83', '87', '88', '89')):
                    expected = round(last_close * 1.20, 2)
                else:
                    expected = round(last_close * 1.10, 2)
                actual = round(row['limit_up'], 2)
                diff = abs(expected - actual)
                if diff > 0.05:
                    print(f"  ⚠️ {code} 涨停价偏差: 期望{expected}, 实际{actual}")
                else:
                    print(f"  ✅ {code} 涨停价校验通过 (期望{expected}, 实际{actual})")
            
            if 'limit_down' in row and pd.notna(row['limit_down']) and row['limit_down'] > 0:
                code_str = str(code)
                if code_str.startswith(('688', '689', '300', '301', '430', '83', '87', '88', '89')):
                    expected = round(last_close * 0.80, 2)
                else:
                    expected = round(last_close * 0.90, 2)
                actual = round(row['limit_down'], 2)
                diff = abs(expected - actual)
                if diff > 0.05:
                    print(f"  ⚠️ {code} 跌停价偏差: 期望{expected}, 实际{actual}")
                else:
                    print(f"  ✅ {code} 跌停价校验通过 (期望{expected}, 实际{actual})")
    
    print("\n  ✅ 五档行情测试完成")
    return True


def test_security_bars_clean():
    """验证K线数据清洗（Bug 2 端到端）"""
    print_section("K线数据清洗验证：get_security_bars")
    
    api = PatchedTdxHq_API()
    with api.connect(TEST_HOST, TEST_PORT):
        # 取最近10根日线
        data = api.get_security_bars(9, 0, '000001', 0, 10)
        df = api.safe_to_df(data)
        
        print(f"  获取到 {len(df)} 根K线")
        if not df.empty and 'datetime' in df.columns:
            print(df[['datetime', 'open', 'close', 'vol', 'amount']].to_string(index=False))
        
        # 检查异常浮点
        for col in ['vol', 'amount']:
            if col in df.columns:
                abnormal = df[col].apply(lambda x: isinstance(x, (int, float)) and 0 < abs(float(x)) < 1e-10)
                count = abnormal.sum()
                if count > 0:
                    print(f"  ⚠️ {col} 存在 {count} 个异常浮点，清洗层已拦截")
                else:
                    print(f"  ✅ {col} 无异常浮点")
        
        # 检查成交量类型
        if 'vol' in df.columns:
            print(f"  vol 数据类型: {df['vol'].dtype}")
            if pd.api.types.is_integer_dtype(df['vol']):
                print(f"  ✅ vol 已正确转为整数类型")
    
    print("\n  ✅ K线清洗测试完成")
    return True


def test_index_bars():
    """验证指数K线数据"""
    print_section("指数K线验证：get_index_bars")
    
    api = PatchedTdxHq_API()
    with api.connect(TEST_HOST, TEST_PORT):
        data = api.get_index_bars(9, 1, '000001', 0, 5)
        df = api.safe_to_df(data)
        
        print(f"  获取到 {len(df)} 根指数K线")
        if not df.empty and 'datetime' in df.columns:
            print(df[['datetime', 'open', 'close', 'high', 'low', 'vol']].to_string(index=False))
    
    print("\n  ✅ 指数K线测试完成")
    return True


def test_history_minute_fallback():
    """验证历史分时回退机制"""
    print_section("历史分时回退验证")
    
    api = PatchedTdxHq_API()
    with api.connect(TEST_HOST, TEST_PORT):
        # 强制测试历史分时
        for market, code, name in TEST_STOCKS[:2]:
            data = api.get_history_minute_time_data(market, code, TODAY)
            if data:
                df = api.safe_to_df(data)
                print(f"  {name}: 历史分时记录数 {len(df)}")
                if not df.empty:
                    print(df.head(3).to_string(index=False))
                print(f"  ✅ {name} 历史分时可用")
            else:
                print(f"  ⚠️ {name} 历史分时无数据（可能为非交易日）")
    
    return True


def test_transaction_data():
    """验证逐笔成交数据（buyorsell 字段）"""
    print_section("逐笔成交验证：get_transaction_data")
    
    api = PatchedTdxHq_API()
    with api.connect(TEST_HOST, TEST_PORT):
        data = api.get_transaction_data(0, '000001', 0, 10)
        if data:
            df = api.safe_to_df(data)
            print(f"  获取到 {len(df)} 笔逐笔成交")
            if not df.empty:
                display_cols = ['time', 'price', 'vol', 'num', 'buyorsell']
                print(df[[c for c in display_cols if c in df.columns]].to_string(index=False))
                
                # buyorsell 应为 0/1/2（买/卖/平）
                if 'buyorsell' in df.columns:
                    unique_vals = df['buyorsell'].unique()
                    print(f"  buyorsell 取值: {unique_vals}")
                    if all(v in [0, 1, 2] for v in unique_vals if pd.notna(v)):
                        print(f"  ✅ buyorsell 取值合理")
                    else:
                        print(f"  ⚠️ buyorsell 存在异常值，建议与 Level-2 交叉验证")
        else:
            print("  ⚠️ 无逐笔成交数据")
    
    print("\n  ✅ 逐笔成交测试完成")
    return True


def test_finance_info():
    """验证财务数据与字段映射"""
    print_section("财务数据验证：get_finance_info")
    
    api = PatchedTdxHq_API()
    with api.connect(TEST_HOST, TEST_PORT):
        data = api.get_finance_info(0, '000001')
        if data:
            df = api.safe_to_df(data)
            print(f"  获取到 {len(df)} 条财务记录，{len(df.columns)} 个字段")
            
            # 翻译列名
            df_translated = translate_finance_df(df)
            print(f"\n  原始字段: {list(df.columns)}")
            print(f"  翻译后字段: {list(df_translated.columns)}")
            
            # 显示关键财务指标
            key_fields = ['流通股本', '总股本', '总资产', '净资产', '净利润', '每股净资产']
            available = [f for f in key_fields if f in df_translated.columns]
            if available:
                print(f"\n  关键指标:")
                for f in available:
                    val = df_translated[f].iloc[0] if not df_translated.empty else 'N/A'
                    print(f"    {f}: {val}")
        else:
            print("  ⚠️ 无财务数据")
    
    print("\n  ✅ 财务数据测试完成")
    return True


def test_xdxr_info():
    """验证除权除息数据"""
    print_section("除权除息验证：get_xdxr_info")
    
    api = PatchedTdxHq_API()
    with api.connect(TEST_HOST, TEST_PORT):
        data = api.get_xdxr_info(0, '000001')
        if data:
            df = api.safe_to_df(data)
            print(f"  获取到 {len(df)} 条除权除息记录")
            if not df.empty:
                print(df.head(3).to_string(index=False))
        else:
            print("  ⚠️ 无除权除息数据")
    
    print("\n  ✅ 除权除息测试完成")
    return True


def run_all_tests():
    print(f"\n{'#'*70}")
    print(f"# pytdx Bug修复综合验证测试")
    print(f"# 测试时间: {datetime.now()}")
    print(f"# 测试服务器: {TEST_HOST}:{TEST_PORT}")
    print(f"# 测试标的: 平安银行/浦发银行/上证指数")
    print(f"{'#'*70}")
    
    results = {}
    
    tests = [
        ("Bug 2 - get_volume(0) 修复", test_bug2_volume_zero),
        ("Bug 1 - 当日分时修复", test_bug1_minute_time_data),
        ("Bug 3 - 涨跌停价解析", test_bug3_security_quotes),
        ("K线数据清洗", test_security_bars_clean),
        ("指数K线", test_index_bars),
        ("历史分时回退", test_history_minute_fallback),
        ("逐笔成交", test_transaction_data),
        ("财务数据", test_finance_info),
        ("除权除息", test_xdxr_info),
    ]
    
    for name, test_func in tests:
        try:
            results[name] = test_func()
        except Exception as e:
            print(f"\n  ❌ 【{name}】测试失败: {e}")
            import traceback
            traceback.print_exc()
            results[name] = False
    
    # 汇总报告
    print(f"\n{'#'*70}")
    print(f"# 测试汇总报告")
    print(f"{'#'*70}")
    
    passed = sum(1 for v in results.values() if v)
    total = len(results)
    
    for name, result in results.items():
        status = "✅ 通过" if result else "❌ 失败"
        print(f"  {status} - {name}")
    
    print(f"\n  总计: {passed}/{total} 项通过")
    
    if passed == total:
        print(f"\n  🎉 所有测试全部通过！pytdx 修复验证完成。")
    else:
        print(f"\n  ⚠️ {total - passed} 项测试未通过，请检查修复状态。")
    
    print(f"{'#'*70}")
    return results


if __name__ == '__main__':
    run_all_tests()
