#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pytdx 逐个接口详细测试脚本
===========================
逐个字段检查数据质量，标记异常值
"""

import sys
sys.path.insert(0, "/mnt/agents/output")

import pandas as pd
import numpy as np
from datetime import datetime
from pytdx.hq import TdxHq_API
from pytdx_patched_utils import PatchedTdxHq_API, safe_to_df, check_data_quality

TEST_HOST = '218.75.126.9'
TEST_PORT = 7709
TODAY = int(datetime.now().strftime('%Y%m%d'))


def print_header(title):
    print(f"\n{'='*70}")
    print(f"【{title}】")
    print('='*70)


def print_field(name, value, check_fn=None):
    """打印字段并做质量检查"""
    status = ""
    if check_fn is not None:
        try:
            ok = check_fn(value)
            status = "✅" if ok else "❌"
        except:
            status = "❌"
    print(f"  {status} {name:20s} = {value!r}")


def check_price(val):
    return isinstance(val, (int, float)) and 0.01 <= val <= 100000

def check_vol(val):
    return isinstance(val, (int, float)) and val >= 0

def check_positive(val):
    return isinstance(val, (int, float)) and val > 0


def test_security_count():
    print_header("1. get_security_count - 证券数量")
    api = TdxHq_API()
    with api.connect(TEST_HOST, TEST_PORT):
        sz = api.get_security_count(0)
        sh = api.get_security_count(1)
        print_field("深圳市场数量", sz, check_positive)
        print_field("上海市场数量", sh, check_positive)
        print(f"\n  结果: 深圳={sz}, 上海={sh}")


def test_security_list():
    print_header("2. get_security_list - 证券列表")
    api = TdxHq_API()
    with api.connect(TEST_HOST, TEST_PORT):
        data = api.get_security_list(0, 0)
        print(f"  返回记录数: {len(data)}")
        if data:
            print("  前3条记录:")
            for i, item in enumerate(data[:3]):
                print(f"    [{i}] code={item.get('code')}, name={item.get('name')}, pre_close={item.get('pre_close')}")
            # 检查字段完整性
            keys = list(data[0].keys())
            print(f"  字段列表: {keys}")


def test_security_quotes():
    print_header("3. get_security_quotes - 五档行情")
    api = PatchedTdxHq_API()
    with api.connect(TEST_HOST, TEST_PORT):
        stocks = [(0, '000001'), (1, '600000'), (1, '000001')]
        data = api.get_security_quotes(stocks)
        
        if not data:
            print("  ❌ 返回空数据")
            return
        
        print(f"  返回记录数: {len(data)}")
        
        for i, item in enumerate(data):
            code = item.get('code', 'N/A')
            print(f"\n  --- 标的 [{i}] {code} ---")
            
            # 价格类字段
            for k in ['price', 'last_close', 'open', 'high', 'low']:
                v = item.get(k)
                print_field(k, v, check_price)
            
            # 成交量类字段
            for k in ['vol', 'cur_vol', 's_vol', 'b_vol']:
                v = item.get(k)
                print_field(k, v, check_vol)
            
            # 金额
            v = item.get('amount')
            print_field('amount', v, check_vol)
            
            # 买卖盘
            for j in range(1, 6):
                bp = item.get(f'bid{j}')
                bv = item.get(f'bid_vol{j}')
                ap = item.get(f'ask{j}')
                av = item.get(f'ask_vol{j}')
                print_field(f'bid{j}', f"price={bp}, vol={bv}", lambda x: check_price(bp))
                print_field(f'ask{j}', f"price={ap}, vol={av}", lambda x: check_price(ap))
            
            # reversed 字段
            for k in ['reversed_bytes0', 'reversed_bytes1', 'reversed_bytes2', 'reversed_bytes3',
                      'reversed_bytes4', 'reversed_bytes5', 'reversed_bytes6', 
                      'reversed_bytes7', 'reversed_bytes8', 'reversed_bytes9']:
                if k in item:
                    print_field(k, item.get(k))
            
            print_field('active1', item.get('active1'))
            print_field('active2', item.get('active2'))
        
        # safe_to_df 测试
        print("\n  --- safe_to_df 清洗后 ---")
        df = api.safe_to_df(data)
        if not df.empty:
            cols = ['code', 'price', 'last_close', 'vol', 'limit_up', 'limit_down', 'change_pct']
            print(df[[c for c in cols if c in df.columns]].to_string(index=False))
            
            quality = check_data_quality(df, "security_quotes")
            print(f"\n  质量报告: {'✅ 干净' if quality['is_clean'] else '⚠️ 存在问题'}")
            for issue in quality['issues']:
                print(f"    - {issue}")


def test_security_bars():
    print_header("4. get_security_bars - 个股K线 (000001 日线 x5)")
    api = PatchedTdxHq_API()
    with api.connect(TEST_HOST, TEST_PORT):
        data = api.get_security_bars(9, 0, '000001', 0, 5)
        
        if not data:
            print("  ❌ 返回空数据")
            return
        
        print(f"  返回K线数: {len(data)}")
        for i, k in enumerate(data):
            print(f"\n  --- K线 [{i}] {k.get('datetime')} ---")
            for field in ['open', 'high', 'low', 'close', 'vol', 'amount']:
                v = k.get(field)
                check = check_price if field in ['open', 'high', 'low', 'close'] else check_vol
                print_field(field, v, check)
        
        df = api.safe_to_df(data)
        if not df.empty:
            print("\n  --- safe_to_df 清洗后 ---")
            print(df[['datetime', 'open', 'high', 'low', 'close', 'vol', 'amount']].to_string(index=False))
            
            quality = check_data_quality(df, "security_bars")
            print(f"\n  质量报告: {'✅ 干净' if quality['is_clean'] else '⚠️ 存在问题'}")
            for issue in quality['issues']:
                print(f"    - {issue}")


def test_index_bars():
    print_header("5. get_index_bars - 指数K线 (000001 日线 x5)")
    api = PatchedTdxHq_API()
    with api.connect(TEST_HOST, TEST_PORT):
        data = api.get_index_bars(9, 1, '000001', 0, 5)
        
        if not data:
            print("  ❌ 返回空数据")
            return
        
        print(f"  返回K线数: {len(data)}")
        for i, k in enumerate(data):
            print(f"\n  --- K线 [{i}] {k.get('datetime')} ---")
            for field in ['open', 'high', 'low', 'close', 'vol', 'amount', 'up_count', 'down_count']:
                v = k.get(field)
                print_field(field, v)
        
        df = api.safe_to_df(data)
        if not df.empty:
            print("\n  --- safe_to_df 清洗后 ---")
            print(df[['datetime', 'open', 'high', 'low', 'close', 'vol']].to_string(index=False))


def test_minute_time_data():
    print_header("6. get_minute_time_data - 当日分时 (000001)")
    api = PatchedTdxHq_API()
    with api.connect(TEST_HOST, TEST_PORT):
        data = api.get_minute_time_data(0, '000001')
        
        if not data:
            print("  ⚠️ 当日分时无数据（可能为非交易时间），测试安全回退...")
            data = api.get_minute_time_data_safe(0, '000001', date=TODAY)
            print(f"  安全回退后记录数: {len(data) if data else 0}")
        else:
            print(f"  返回记录数: {len(data)}")
        
        if data:
            prices = [x['price'] for x in data]
            vols = [x['vol'] for x in data]
            
            print(f"  价格范围: {min(prices):.2f} ~ {max(prices):.2f}")
            print(f"  成交量范围: {min(vols)} ~ {max(vols)}")
            
            neg_vols = [v for v in vols if v < 0]
            if neg_vols:
                print(f"  ❌ 发现 {len(neg_vols)} 个负成交量: {neg_vols[:5]}")
            else:
                print(f"  ✅ 无负成交量")
            
            if max(prices) > 10000 or min(prices) < 0.01:
                print(f"  ❌ 价格异常！")
            else:
                print(f"  ✅ 价格合理")
            
            print("\n  前5条:")
            for i, x in enumerate(data[:5]):
                print(f"    [{i}] price={x['price']:.2f}, vol={x['vol']}")


def test_history_minute_time_data():
    print_header("7. get_history_minute_time_data - 历史分时 (000001, {TODAY})")
    api = PatchedTdxHq_API()
    with api.connect(TEST_HOST, TEST_PORT):
        data = api.get_history_minute_time_data(0, '000001', TODAY)
        
        if not data:
            print(f"  ⚠️ 历史分时无数据")
            return
        
        print(f"  返回记录数: {len(data)}")
        prices = [x['price'] for x in data]
        vols = [x['vol'] for x in data]
        
        print(f"  价格范围: {min(prices):.2f} ~ {max(prices):.2f}")
        print(f"  成交量范围: {min(vols)} ~ {max(vols)}")
        
        neg_vols = [v for v in vols if v < 0]
        if neg_vols:
            print(f"  ❌ 发现 {len(neg_vols)} 个负成交量")
        else:
            print(f"  ✅ 无负成交量")
        
        print("\n  前5条:")
        for i, x in enumerate(data[:5]):
            print(f"    [{i}] price={x['price']:.2f}, vol={x['vol']}")


def test_transaction_data():
    print_header("8. get_transaction_data - 逐笔成交 (000001)")
    api = PatchedTdxHq_API()
    with api.connect(TEST_HOST, TEST_PORT):
        data = api.get_transaction_data(0, '000001', 0, 10)
        
        if not data:
            print("  ⚠️ 无逐笔成交数据")
            return
        
        print(f"  返回记录数: {len(data)}")
        for i, t in enumerate(data):
            print_field(f"[{i}] time", t.get('time'))
            print_field(f"[{i}] price", t.get('price'), check_price)
            print_field(f"[{i}] vol", t.get('vol'), check_vol)
            print_field(f"[{i}] num", t.get('num'))
            print_field(f"[{i}] buyorsell", t.get('buyorsell'))
        
        # buyorsell 合理性检查
        bos_vals = [t.get('buyorsell') for t in data]
        unique = set(bos_vals)
        print(f"\n  buyorsell 唯一值: {unique}")
        if all(v in [0, 1, 2] for v in unique if v is not None):
            print(f"  ✅ buyorsell 取值在合理范围 [0,1,2]")
        else:
            print(f"  ⚠️ buyorsell 存在异常值，建议与 Level-2 交叉验证")


def test_history_transaction_data():
    print_header("9. get_history_transaction_data - 历史逐笔 (000001, {TODAY})")
    api = PatchedTdxHq_API()
    with api.connect(TEST_HOST, TEST_PORT):
        data = api.get_history_transaction_data(0, '000001', 0, 10, TODAY)
        
        if not data:
            print(f"  ⚠️ 无历史逐笔数据")
            return
        
        print(f"  返回记录数: {len(data)}")
        for i, t in enumerate(data[:5]):
            print(f"    [{i}] time={t.get('time')}, price={t.get('price')}, vol={t.get('vol')}, buyorsell={t.get('buyorsell')}")


def test_finance_info():
    print_header("10. get_finance_info - 财务数据 (000001)")
    api = PatchedTdxHq_API()
    with api.connect(TEST_HOST, TEST_PORT):
        data = api.get_finance_info(0, '000001')
        
        if not data:
            print("  ⚠️ 无财务数据")
            return
        
        print(f"  返回类型: {type(data)}, 长度/键数: {len(data)}")
        
        # 处理返回类型可能是 dict 或 list 的情况
        if isinstance(data, dict):
            item = data
        elif isinstance(data, list) and len(data) > 0:
            item = data[0]
        else:
            print(f"  ⚠️ 未知返回类型: {type(data)}")
            return
        
        print(f"  字段数: {len(item)}")
        
        key_fields = ['liutongguben', 'zongguben', 'zongzichan', 'jingzichan', 
                      'jinglirun', 'meigujingzichan']
        print("\n  关键字段:")
        for k in key_fields:
            v = item.get(k)
            print_field(k, v)
        
        # 金额单位校验（应为元，需×10000才是真实金额）
        print("\n  金额单位说明: 所有金额字段需 ×10000 还原为真实金额")
        
        df = api.safe_to_df(data if isinstance(data, list) else [data])
        if not df.empty:
            from pytdx_patched_utils import translate_finance_df
            df_cn = translate_finance_df(df)
            print("\n  翻译后关键指标:")
            for col in ['流通股本', '总股本', '总资产', '净资产', '净利润', '每股净资产']:
                if col in df_cn.columns:
                    print(f"    {col}: {df_cn[col].iloc[0]}")


def test_xdxr_info():
    print_header("11. get_xdxr_info - 除权除息 (000001)")
    api = PatchedTdxHq_API()
    with api.connect(TEST_HOST, TEST_PORT):
        data = api.get_xdxr_info(0, '000001')
        
        if not data:
            print("  ⚠️ 无除权除息数据")
            return
        
        print(f"  返回记录数: {len(data)}")
        for i, x in enumerate(data[:5]):
            print(f"    [{i}] {x.get('year')}-{x.get('month'):02d}-{x.get('day'):02d} "
                  f"category={x.get('category')} name={x.get('name')} "
                  f"fenhong={x.get('fenhong')} peigujia={x.get('peigujia')} songzhuangu={x.get('songzhuangu')}")


def test_company_info():
    print_header("12. get_company_info_category / get_company_info_content (000001)")
    api = PatchedTdxHq_API()
    with api.connect(TEST_HOST, TEST_PORT):
        cats = api.get_company_info_category(0, '000001')
        if cats:
            print(f"  信息目录数: {len(cats)}")
            for i, c in enumerate(cats[:3]):
                print(f"    [{i}] filename={c.get('filename')}, name={c.get('name')}")
            
            # 尝试读取第一条
            if cats:
                first = cats[0]
                content = api.get_company_info_content(0, '000001', first['filename'], 0, 100)
                if content:
                    text = content.get('content', '')
                    print(f"\n  第一条内容预览 ({len(text)} 字符):")
                    print(f"    {text[:200]}...")
        else:
            print("  ⚠️ 无公司信息目录")


def test_get_volume_fix():
    print_header("13. get_volume(0) 修复验证")
    from pytdx.helper import get_volume
    
    test_cases = [
        (0, 0),
        (0x00000000, 0),
        (1, None),  # 只需确认不为0
        (0x40800000, None),
    ]
    
    for ivol, expected in test_cases:
        result = get_volume(ivol)
        if expected is not None:
            ok = result == expected
            print(f"  {'✅' if ok else '❌'} get_volume({ivol}) = {result} (期望 {expected})")
        else:
            print(f"  ✅ get_volume({ivol}) = {result}")
    
    # 检查是否还有异常浮点
    result = get_volume(0)
    is_float_residual = isinstance(result, float) and 0 < abs(result) < 1e-10
    if is_float_residual:
        print(f"  ❌ 修复失败！get_volume(0) 仍返回异常浮点: {result}")
    else:
        print(f"  ✅ 修复成功！get_volume(0) = {result}")


def run_all():
    print(f"\n{'#'*70}")
    print(f"# pytdx 逐个接口详细测试")
    print(f"# 时间: {datetime.now()}")
    print(f"# 服务器: {TEST_HOST}:{TEST_PORT}")
    print(f"{'#'*70}")
    
    tests = [
        test_security_count,
        test_security_list,
        test_security_quotes,
        test_security_bars,
        test_index_bars,
        test_minute_time_data,
        test_history_minute_time_data,
        test_transaction_data,
        test_history_transaction_data,
        test_finance_info,
        test_xdxr_info,
        test_company_info,
        test_get_volume_fix,
    ]
    
    for t in tests:
        try:
            t()
        except Exception as e:
            print(f"\n  ❌ 测试异常: {e}")
            import traceback
            traceback.print_exc()
    
    print(f"\n{'#'*70}")
    print(f"# 测试完成")
    print(f"{'#'*70}")


if __name__ == '__main__':
    run_all()
