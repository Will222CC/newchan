# -*- coding: utf-8 -*-
"""资金面分析模块 - 正确全市场成交额口径"""
import pandas as pd
import numpy as np
from typing import Dict, Any, Optional
from ..core.base_module import BaseAnalysisModule, AnalysisResult


class CapitalFlowModule(BaseAnalysisModule):
    """资金面分析：成交额结构、板块资金分布、ETF异动、大单博弈

    全市场成交额口径：上证指数 + 深证成指 + 北证50
    这三个指数的 amount_yi 代表各自交易所的全市场股票成交额
    """
    MODULE_NAME = "capital_flow"
    MODULE_DESC = "资金面全景分析"
    VERSION = "2.0.0"

    DEFAULT_CONFIG = {
        "etf_amount_threshold": 50,
        "stock_amount_threshold": 10,
        "top_n": 100,
    }

    def analyze(self, df: pd.DataFrame, context: Optional[Dict[str, Any]] = None) -> AnalysisResult:
        stock_df = self.pre_process(df)
        idx_df = df[df['分类'] == 'index'].copy()

        data = {}
        signals = []

        # ── 1. 全市场成交额（正确口径：三交易所指数之和） ──
        sh_index = idx_df[idx_df['名称'] == '上证指数']
        sz_index = idx_df[idx_df['名称'] == '深证成指']
        bj_index = idx_df[idx_df['名称'] == '北证50']

        sh_amount = sh_index['成交额(亿)'].sum() if len(sh_index) > 0 else 0
        sz_amount = sz_index['成交额(亿)'].sum() if len(sz_index) > 0 else 0
        bj_amount = bj_index['成交额(亿)'].sum() if len(bj_index) > 0 else 0
        total_market_amount = sh_amount + sz_amount + bj_amount

        data['total_market_amount'] = round(total_market_amount, 2)
        data['exchange_amount'] = {
            '沪市': round(sh_amount, 2),
            '深市': round(sz_amount, 2),
            '北交所': round(bj_amount, 2),
        }

        # ── 2. 三交易所股票成交额（按 market 字段统计） ──
        if 'market' in stock_df.columns:
            exchange_stock = {}
            for m, name in [('1', '沪市'), ('51', '深市'), ('62', '北交所')]:
                subset = stock_df[stock_df['market'] == m]
                exchange_stock[name] = {
                    '成交额(亿)': round(subset['成交额(亿)'].sum(), 2),
                    'count': len(subset),
                    'avg_change': round(subset['涨跌幅'].mean(), 2) if len(subset) > 0 else 0,
                }
            data['exchange_stock'] = exchange_stock

        # ── 3. 板块资金流向（按 board_type） ──
        if '板块' in stock_df.columns:
            board_flow = stock_df.groupby('板块', observed=False).agg({
                '成交额(亿)': 'sum',
                '涨跌幅': 'mean'
            }).round(2)
            board_flow['amount_pct'] = (board_flow['成交额(亿)'] / total_market_amount * 100).round(2)
            data['board_flow'] = board_flow.to_dict()

        # ── 4. 市值分层资金流向 ──
        if '市值档' in stock_df.columns:
            cap_flow = stock_df.groupby('市值档', observed=False).agg({
                '成交额(亿)': 'sum',
                '涨跌幅': 'mean',
                '换手率': 'mean'
            }).round(2)
            data['cap_flow'] = cap_flow.to_dict()

        # ── 5. ETF异动扫描 ──
        etf_df = df[(df['分类'] == 'fund') & (df['名称'].str.contains('ETF', na=False))]
        etf_active = etf_df[etf_df['成交额(亿)'] > self.config['etf_amount_threshold']].copy()
        etf_active = etf_active.nlargest(self.config['top_n'], '成交额(亿)')
        data['etf_active'] = etf_active[['名称', '代码', '涨跌幅', '成交额(亿)', '换手率']].to_dict('records') if len(etf_active) > 0 else []

        # ── 6. 个股大额成交 ──
        large_deal = stock_df[stock_df['成交额(亿)'] > self.config['stock_amount_threshold']].nlargest(self.config['top_n'], '成交额(亿)')
        data['large_deal'] = large_deal[['名称', '代码', '涨跌幅', '成交额(亿)', '换手率', '板块']].to_dict('records')

        # ── 7. 买卖盘力量 ──
        if '外盘' in stock_df.columns and '内盘' in stock_df.columns:
            valid = stock_df[(stock_df['外盘'] > 0) | (stock_df['内盘'] > 0)]
            if len(valid) > 0:
                total_bid = valid['外盘'].sum()
                total_ask = valid['内盘'].sum()
                data['bid_ask_ratio'] = round(total_bid / total_ask, 2) if total_ask > 0 else None

        # 信号
        if 'board_flow' in data:
            board_changes = data['board_flow'].get('涨跌幅', {})
            if board_changes.get('科创板', 0) < -5 and board_changes.get('主板', 0) > -3:
                signals.append("科创板大幅跑输主板，科技成长遭遇流动性危机")

        if sz_amount > sh_amount * 1.2:
            signals.append(f"深市成交({sz_amount:.0f}亿)显著高于沪市({sh_amount:.0f}亿)，创业板活跃度偏高")

        summary = f"全市场成交{data['total_market_amount']:.0f}亿(沪{sh_amount:.0f}+深{sz_amount:.0f}+北交{bj_amount:.0f})"
        if 'board_flow' in data and '涨跌幅' in data['board_flow']:
            kc = data['board_flow']['涨跌幅'].get('科创板', 0)
            summary += f"；科创板平均{kc:.2f}%"

        tables = {
            "大额成交个股": large_deal[['名称', '代码', '涨跌幅', '成交额(亿)', '换手率']].head(10) if len(large_deal) > 0 else pd.DataFrame(),
            "活跃ETF": etf_active[['名称', '涨跌幅', '成交额(亿)']].head(10) if len(etf_active) > 0 else pd.DataFrame()
        }

        return AnalysisResult(self.MODULE_NAME, data, summary, signals, tables)
