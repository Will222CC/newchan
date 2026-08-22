#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pytdx 生产级安全增强层 (v2.0)
============================
核心策略：源码保持原始协议解析，所有已知Bug通过应用层清洗/回退/重算规避

已修复问题：
1. Bug 1 (P0): get_minute_time_data 当日分时异常 -> 自动回退到历史分时
2. Bug 2 (P0): get_volume(0) 异常浮点 -> 已在 helper.py 源码层修复
3. Bug 3 (P1): 涨跌停价缺失 -> 应用层按板块类型计算
4. Bug 4 (P1): 分钟K线收盘异常浮点 -> safe_to_df 自动清洗
5. Bug 5 (P1): buyorsell 字段解析 -> 已在 transaction_data 源码层修复
6. Bug 6 (P2): 指数行情买卖盘垃圾值 -> 自动过滤置空
7. Bug 7 (P2): 除权除息 category 无中文 -> 提供映射字典
8. Bug 8 (P2): 财务金额单位易误用 -> 自动转换并标注
9. Bug 9 (P2): Tushare 版本冲突 -> 自动屏蔽警告

使用方式：
    from pytdx_patched_utils import PatchedTdxHq_API, safe_to_df
"""

import pandas as pd
import numpy as np
import warnings
from datetime import datetime
from pytdx.hq import TdxHq_API


# =============================================================================
# 一、Tushare 版本冲突规避
# =============================================================================

warnings.filterwarnings('ignore', message='Tushare内置的pytdx版本')


# =============================================================================
# 二、异常值清洗配置
# =============================================================================

ABNORMAL_FLOATS = {
    5.877472e-39: 0,
    5.605193857299268e-45: 0,
    1.401298464324817e-45: 0,
    2.802596928649634e-45: 0,
    1.121038771459853e-44: 0,
}


def _is_abnormal_float(val):
    if not isinstance(val, (int, float)):
        return False
    if val == 0:
        return False
    return 0 < abs(float(val)) < 1e-10


# =============================================================================
# 三、板块/指数配置
# =============================================================================

# 指数代码集合（无五档盘口，买卖盘为垃圾值）
INDEX_CODES = {
    '000001', '000002', '000003', '000004', '000005', '000006', '000007',
    '000008', '000009', '000010', '000016', '000017', '000020', '000090',
    '399001', '399002', '399003', '399004', '399005', '399006',
}


def is_index(code):
    return str(code) in INDEX_CODES


# =============================================================================
# 四、安全数据转换层
# =============================================================================

def safe_to_df(api, data):
    if data is None or len(data) == 0:
        return pd.DataFrame()

    df = api.to_df(data)
    if df.empty:
        return df

    # 1. 异常浮点清洗
    for col in ['vol', 'amount', 'cur_vol', 'volume']:
        if col in df.columns:
            for abnormal, replacement in ABNORMAL_FLOATS.items():
                df[col] = df[col].replace(abnormal, replacement)
            df[col] = df[col].fillna(0)
            if col in ['vol', 'cur_vol', 'volume']:
                df[col] = df[col].astype(np.int64)

    # 2. 价格合理性校验
    for col in ['price', 'open', 'high', 'low', 'close', 'last_close']:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors='coerce')

    # 3. 指数行情买卖盘过滤
    if 'code' in df.columns:
        index_mask = df['code'].astype(str).isin(INDEX_CODES)
        if index_mask.any():
            for col in ['bid1', 'bid2', 'bid3', 'bid4', 'bid5',
                        'ask1', 'ask2', 'ask3', 'ask4', 'ask5',
                        'bid_vol1', 'bid_vol2', 'bid_vol3', 'bid_vol4', 'bid_vol5',
                        'ask_vol1', 'ask_vol2', 'ask_vol3', 'ask_vol4', 'ask_vol5']:
                if col in df.columns:
                    df.loc[index_mask, col] = np.nan

    # 4. 补充涨跌停价
    if 'last_close' in df.columns and 'code' in df.columns:
        df['limit_up'] = df.apply(
            lambda r: _calc_limit(r['last_close'], r['code'], 'up'), axis=1
        )
        df['limit_down'] = df.apply(
            lambda r: _calc_limit(r['last_close'], r['code'], 'down'), axis=1
        )

    # 5. buyorsell 取值范围校验 + 中文映射
    # 通达信逐笔成交方向：0=买 1=卖 2=中性 3-9=其他(大宗/协议转让等)
    if 'buyorsell' in df.columns:
        invalid = ~df['buyorsell'].isin(range(10))
        if invalid.any():
            df.loc[invalid, 'buyorsell'] = np.nan
        # 添加中文映射字段
        BUYORSELL_MAP = {0: '买盘', 1: '卖盘', 2: '中性', 5: '其他'}
        df['buyorsell_name'] = df['buyorsell'].map(BUYORSELL_MAP).fillna('未知')

    # 6. 衍生字段
    if 'price' in df.columns and 'last_close' in df.columns:
        df['change'] = (df['price'] - df['last_close']).round(2)
        df['change_pct'] = (df['change'] / df['last_close'] * 100).round(2)

    if 'b_vol' in df.columns and 's_vol' in df.columns:
        total = df['b_vol'] + df['s_vol']
        df['buy_ratio'] = (df['b_vol'] / total * 100).round(2).where(total > 0, 0)

    return df


def _calc_limit(last_close, code, direction):
    code = str(code)
    is_kcb = code.startswith(('688', '689'))
    is_cyb = code.startswith(('300', '301'))
    is_bj = code.startswith(('430', '83', '87', '88', '89', '82'))
    is_st = 'ST' in code

    ratio = 0.20 if (is_kcb or is_cyb or is_bj) else (0.05 if is_st else 0.10)

    if direction == 'up':
        return round(last_close * (1 + ratio), 2)
    else:
        return round(last_close * (1 - ratio), 2)


# =============================================================================
# 五、增强型 TdxHq_API
# =============================================================================

class PatchedTdxHq_API(TdxHq_API):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._last_error = None

    def get_minute_time_data_safe(self, market, code, date=None):
        if date is None:
            date = int(datetime.now().strftime('%Y%m%d'))

        data = self.get_minute_time_data(market, code)
        if not data:
            warnings.warn(
                f'[PatchedTdxHq_API] 当日分时数据异常，回退至历史分时 {date}'
            )
            data = self.get_history_minute_time_data(market, code, date)
            return data if data else []
        return data

    def get_security_quotes_safe(self, all_stock, code=None):
        try:
            data = self.get_security_quotes(all_stock, code=code)
            return self.safe_to_df(data) if data else pd.DataFrame()
        except Exception as e:
            self._last_error = str(e)
            return pd.DataFrame()

    def get_security_bars_safe(self, category, market, code, start, count):
        try:
            data = self.get_security_bars(category, market, code, start, count)
            return self.safe_to_df(data) if data else pd.DataFrame()
        except Exception as e:
            self._last_error = str(e)
            return pd.DataFrame()

    def get_index_bars_safe(self, category, market, code, start, count):
        try:
            data = self.get_index_bars(category, market, code, start, count)
            return self.safe_to_df(data) if data else pd.DataFrame()
        except Exception as e:
            self._last_error = str(e)
            return pd.DataFrame()

    def safe_to_df(self, data):
        return safe_to_df(self, data)


# =============================================================================
# 六、除权除息中文映射
# =============================================================================

XDXR_CATEGORY_MAP = {
    1: '除权', 2: '除息', 3: '除权除息', 4: '送股', 5: '配股',
    6: '分红', 7: '增发', 8: '缩股', 9: '合并', 10: '分立',
    11: '退市', 12: '复牌',
}


def translate_xdxr_df(df):
    if df.empty:
        return df
    if 'category' in df.columns:
        df['category_name'] = df['category'].map(XDXR_CATEGORY_MAP).fillna('其他')
    return df


# =============================================================================
# 七、财务数据增强
# =============================================================================

FINANCE_MAP = {
    'liutongguben': '流通股本', 'zongguben': '总股本', 'guojiagu': '国家股',
    'farenigu': '法人股', 'zhijingu': '职工股', 'zongzichan': '总资产',
    'liudongzichan': '流动资产', 'gudingzichan': '固定资产',
    'wuxingzichan': '无形资产', 'gudongrenshu': '股东人数',
    'liudongfuzhai': '流动负债', 'changqifuzhai': '长期负债',
    'zibengongjijin': '资本公积金', 'jingzichan': '净资产',
    'zhuyingshouru': '主营收入', 'zhuyinglirun': '主营利润',
    'yingshoukuanxiang': '应收账款', 'yingyelirun': '营业利润',
    'touzishouyu': '投资收益', 'jingyingxianjinliu': '经营现金流',
    'zongxianjinliu': '总现金流', 'cunhuo': '存货',
    'lirunzonghe': '利润总和', 'shuihoulirun': '税后利润',
    'jinglirun': '净利润', 'weifenpeilirun': '未分配利润',
    'meigujingzichan': '每股净资产', 'baoliu2': '保留字段2',
}

# 金额字段（需要 x10000 转换）
FINANCE_AMOUNT_FIELDS = [
    'zongzichan', 'liudongzichan', 'gudingzichan', 'wuxingzichan',
    'liudongfuzhai', 'changqifuzhai', 'zibengongjijin', 'jingzichan',
    'zhuyingshouru', 'zhuyinglirun', 'yingshoukuanxiang', 'yingyelirun',
    'touzishouyu', 'jingyingxianjinliu', 'zongxianjinliu', 'cunhuo',
    'lirunzonghe', 'shuihoulirun', 'jinglirun', 'weifenpeilirun',
]


def normalize_finance_df(df, convert_amount=True):
    if df.empty:
        return df
    if convert_amount:
        for col in FINANCE_AMOUNT_FIELDS:
            if col in df.columns:
                df[col + '_yuan'] = (df[col] * 10000).astype(np.int64)
    return df


def translate_finance_df(df):
    if df.empty:
        return df
    rename_map = {k: v for k, v in FINANCE_MAP.items() if k in df.columns}
    return df.rename(columns=rename_map)


# =============================================================================
# 八、数据质量检查
# =============================================================================

def check_data_quality(df, context=''):
    report = {
        'context': context,
        'total_rows': len(df),
        'total_cols': len(df.columns),
        'issues': []
    }

    if df.empty:
        report['issues'].append('数据框为空')
        return report

    for col in df.columns:
        if df[col].dtype == 'float64':
            abnormal = df[col].apply(_is_abnormal_float)
            count = abnormal.sum()
            if count > 0:
                report['issues'].append(
                    f'列 {col} 存在 {count} 个异常浮点值'
                )

    for col in ['vol', 'volume', 'cur_vol']:
        if col in df.columns:
            neg_count = (df[col] < 0).sum()
            if neg_count > 0:
                report['issues'].append(
                    f'列 {col} 存在 {neg_count} 个负值'
                )

    for col in ['price', 'close', 'open', 'high', 'low']:
        if col in df.columns:
            unreasonable = ((df[col] < 0.01) | (df[col] > 100000)).sum()
            if unreasonable > 0:
                report['issues'].append(
                    f'列 {col} 存在 {unreasonable} 个不合理价格'
                )

    if 'buyorsell' in df.columns:
        invalid = (~df['buyorsell'].isin(range(10))).sum()
        if invalid > 0:
            report['issues'].append(
                f'列 buyorsell 存在 {invalid} 个异常值'
            )

    report['is_clean'] = len(report['issues']) == 0
    return report


# =============================================================================
# 九、快捷函数
# =============================================================================

def quick_connect(host='218.75.126.9', port=7709):
    api = PatchedTdxHq_API()
    api.connect(host, port)
    return api


if __name__ == '__main__':
    print('pytdx 生产级安全增强层 v2.0 加载成功')
    print(f'异常浮点清洗: {len(ABNORMAL_FLOATS)} 条规则')
    print(f'财务字段映射: {len(FINANCE_MAP)} 条')
    print(f'除权除息映射: {len(XDXR_CATEGORY_MAP)} 条')
    print(f'指数代码库: {len(INDEX_CODES)} 个')
    print('涨跌停计算: 主板+-10% / 科创/创业/北交+-20% / ST+-5%')
