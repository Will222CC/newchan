# -*- coding: utf-8 -*-
"""个股扫描模块"""
import pandas as pd
import numpy as np
from typing import Dict, Any, Optional
from ..core.base_module import BaseAnalysisModule, AnalysisResult


class StockScannerModule(BaseAnalysisModule):
    """个股异常信号扫描：逆势抗跌、放量杀跌、缩量跌停、量价背离"""
    MODULE_NAME = "stock_scanner"
    MODULE_DESC = "个股异常信号扫描"
    VERSION = "1.0.0"

    DEFAULT_CONFIG = {
        "resist_min_amount": 5,
        "resist_min_change": -1,
        "crash_max_change": -7,
        "crash_min_amount": 10,
        "crash_min_turnover": 5,
        "top_n": 100,
    }

    def analyze(self, df: pd.DataFrame, context: Optional[Dict[str, Any]] = None) -> AnalysisResult:
        stock_df = self.pre_process(df)
        data = {}
        signals = []

        if len(stock_df) == 0:
            return AnalysisResult(self.MODULE_NAME, {}, "无股票数据", [])

        cfg = self.config

        # 1. 逆势抗跌标的
        resist = stock_df[
            (stock_df['涨跌幅'] > cfg['resist_min_change']) &
            (stock_df['成交额(亿)'] > cfg['resist_min_amount'])
        ].nlargest(cfg['top_n'], '成交额(亿)')
        data['resist_stocks'] = resist[['名称', '代码', '涨跌幅', '成交额(亿)', '换手率', '板块']].to_dict('records')

        # 2. 放量杀跌
        crash = stock_df[
            (stock_df['涨跌幅'] < cfg['crash_max_change']) &
            (stock_df['成交额(亿)'] > cfg['crash_min_amount']) &
            (stock_df['换手率'] > cfg['crash_min_turnover'])
        ].nsmallest(cfg['top_n'], '涨跌幅')
        data['crash_stocks'] = crash[['名称', '代码', '涨跌幅', '成交额(亿)', '换手率', '板块']].to_dict('records')

        # 3. 缩量跌停
        if '是否跌停' in stock_df.columns:
            dry_limit = stock_df[
                (stock_df['是否跌停'] == True) &
                (stock_df['换手率'] < 1)
            ]
            data['dry_limit_down'] = dry_limit[['名称', '代码', '换手率', '成交额(亿)']].to_dict('records')
            if len(dry_limit) > 5:
                signals.append(f"缩量跌停个股达{len(dry_limit)}只，警惕流动性陷阱")

        # 4. 量价背离：恐慌盘
        stock_df['成交额Z分'] = (stock_df['成交额(亿)'] - stock_df['成交额(亿)'].mean()) / stock_df['成交额(亿)'].std()
        panic = stock_df[
            (stock_df['涨跌幅'] < -5) &
            (stock_df['成交额Z分'] > 2)
        ].nsmallest(cfg['top_n'], '涨跌幅')
        data['panic_sell'] = panic[['名称', '代码', '涨跌幅', '成交额(亿)', '成交额Z分']].to_dict('records')

        # 5. 新股/次新股
        new_stocks = stock_df[stock_df['名称'].str.contains(r'^[NC]', na=False, regex=True)]
        if len(new_stocks) > 0:
            data['new_stocks'] = {
                'count': len(new_stocks),
                'avg_change': round(new_stocks['涨跌幅'].mean(), 2),
                'max_change': round(new_stocks['涨跌幅'].max(), 2),
                'min_change': round(new_stocks['涨跌幅'].min(), 2),
                'break_rate': round(len(new_stocks[new_stocks['涨跌幅'] < 0]) / len(new_stocks) * 100, 2)
            }
            if data['new_stocks']['break_rate'] > 50:
                signals.append(f"新股破发率{data['new_stocks']['break_rate']:.0f}%，打新收益模型失效")

        summary = f"扫描完成：抗跌{len(resist)}只、放量杀跌{len(crash)}只、恐慌盘{len(panic)}只"

        tables = {
            "逆势抗跌": resist[['名称', '代码', '涨跌幅', '成交额(亿)', '换手率']].head(10) if len(resist) > 0 else pd.DataFrame(),
            "放量杀跌": crash[['名称', '代码', '涨跌幅', '成交额(亿)', '换手率']].head(10) if len(crash) > 0 else pd.DataFrame()
        }

        return AnalysisResult(self.MODULE_NAME, data, summary, signals, tables)
