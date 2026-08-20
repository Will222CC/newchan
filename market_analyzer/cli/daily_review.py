#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
A股每日复盘一键入口
===================
整合 DataProvider 四层数据获取 + 全分析模块 + 综合报告生成

用法:
    python -m market_analyzer.cli.daily_review [options]

选项:
    --watchlist     观察清单，逗号分隔，如 "sh600519,sz000001"
    --output        输出文件路径
    --post-market   盘后补全模式（获取历史K线/财务/板块等深度数据）
    --save-data     保存原始数据到本地
    --verbose       详细输出

版本: 2.1.0
"""

import sys
import argparse
import json
from pathlib import Path
from datetime import datetime
from typing import List, Optional

sys.path.insert(0, '/mnt/agents/output')

import pandas as pd

from market_analyzer.data.data_provider import DataProvider
from market_analyzer.modules.sentiment import SentimentModule
from market_analyzer.modules.sector_rotation import SectorRotationModule
from market_analyzer.modules.trend_engine import TrendEngineModule
from market_analyzer.modules.financial_quality import FinancialQualityModule
from market_analyzer.modules.fund_flow_module import FundFlowModule
from market_analyzer.modules.report_generator import ReportGenerator


DEFAULT_WATCHLIST = [
    "sh600519", "sz000001", "sz300750", "sh601127", "sh601398",
    "sh600036", "sz002594", "sz000858", "sh600900", "sh601899",
    "sh601012", "sz300059", "sh603259", "sz002230", "sh600276",
]


def preprocess_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """标准化 DataFrame，确保所有分析模块需要的列存在"""
    df = df.copy()

    # 基础列映射
    if 'name' in df.columns and '名称' not in df.columns:
        df['名称'] = df['name']
    if 'code' in df.columns and '代码' not in df.columns:
        df['代码'] = df['code']
    if 'change_pct' in df.columns and '涨跌幅' not in df.columns:
        df['涨跌幅'] = df['change_pct']
    if 'amount' in df.columns and '成交额(亿)' not in df.columns:
        df['成交额(亿)'] = df['amount'] / 10000
    if 'turnover' in df.columns and '换手率' not in df.columns:
        df['换手率'] = df['turnover']
    if 'volume' in df.columns and '成交量' not in df.columns:
        df['成交量'] = df['volume']

    # 缺失列填充
    for col, default in [
        ('分类', 'stock'),
        ('板块', '主板'),
        ('涨跌停幅度', 10.0),
        ('精确涨停', False),
        ('精确跌停', False),
        ('外盘', 0),
        ('内盘', 0),
    ]:
        if col not in df.columns:
            df[col] = default

    return df


def run_daily_review(
    watchlist: List[str] = None,
    output_path: Optional[str] = None,
    post_market: bool = False,
    save_data: bool = False,
    verbose: bool = False,
) -> dict:
    """
    执行每日复盘

    Args:
        watchlist: 观察清单股票代码
        output_path: 报告输出路径
        post_market: 是否执行盘后补全（获取历史K线/财务/板块等）
        save_data: 是否保存原始数据
        verbose: 是否详细输出

    Returns:
        包含报告和各模块结果的字典
    """
    watchlist = watchlist or DEFAULT_WATCHLIST
    output_path = output_path or f"/mnt/agents/output/market_data/review_{datetime.now().strftime('%Y%m%d_%H%M')}.txt"

    print("=" * 70)
    print("A股每日复盘 v2.1")
    print(f"时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"观察清单: {len(watchlist)} 只")
    print("=" * 70)

    # ── 1. 数据获取 ──
    print("\n【1/5】数据获取（四层策略）")
    provider = DataProvider()

    df_index = provider.get_index_quotes()
    print(f"  指数: {len(df_index)} 条")

    df_stocks = provider.get_realtime_quotes(watchlist)
    print(f"  个股: {len(df_stocks)} 条")

    if df_stocks.empty:
        print("  ❌ 无法获取数据，复盘终止")
        return {}

    df_stocks = preprocess_dataframe(df_stocks)

    # 盘后补全
    if post_market:
        print("\n【1.5/5】盘后数据补全")
        _ = provider.post_market_complete(watchlist)

    # 保存原始数据
    if save_data:
        save_dir = Path("/mnt/agents/output/market_data")
        save_dir.mkdir(parents=True, exist_ok=True)
        from parquet_utils import save_parquet
        save_parquet(df_stocks, save_dir / f"snapshot_{datetime.now().strftime('%Y%m%d')}.parquet", compression='zstd')
        print(f"  数据已保存: {save_dir}")

    # ── 2. 执行分析模块 ──
    print("\n【2/5】执行分析模块")
    context = {"watchlist": watchlist}

    modules_results = {}

    # 情绪分析
    print("  → SentimentModule")
    result = SentimentModule().analyze(df_stocks)
    modules_results["sentiment"] = result.data
    if verbose:
        print(f"    情绪: {result.data.get('mood')}, 评分: {result.data.get('sentiment_score')}")

    # 板块轮动
    print("  → SectorRotationModule")
    result = SectorRotationModule().analyze(df_stocks)
    modules_results["sector_rotation"] = result.data
    if verbose:
        print(f"    领涨: {list(result.data.get('sector_leader', {}).keys())[:3]}")

    # 趋势引擎
    print("  → TrendEngineModule")
    result = TrendEngineModule().analyze(df_stocks, context)
    modules_results["trend_engine"] = result.data
    if verbose:
        print(f"    趋势评分: {result.data.get('avg_trend_score')}, 多头: {result.data.get('bull_count')}")

    # 财务质量
    print("  → FinancialQualityModule")
    result = FinancialQualityModule().analyze(df_stocks, context)
    modules_results["financial_quality"] = result.data
    if verbose:
        print(f"    财务评分: {result.data.get('avg_score')}, 高风险: {result.data.get('high_risk_count')}")

    # 资金流向
    print("  → FundFlowModule")
    result = FundFlowModule().analyze(df_stocks, context)
    modules_results["fund_flow"] = result.data
    if verbose:
        print(f"    机构主导度: {result.data.get('institution_dominance')}%, 集中度: {result.data.get('concentration_top3')}%")

    # ── 3. 生成综合报告 ──
    print("\n【3/5】生成综合报告")
    full_context = {
        **modules_results,
        "watchlist": watchlist,
    }

    report = ReportGenerator().analyze(df_stocks, full_context)
    report_text = report.data.get("report_text", "")

    print(f"  信号数: {len(report.signals)}")
    for sig in report.signals[:5]:
        print(f"    ⚡ {sig}")

    # ── 4. 保存报告 ──
    print("\n【4/5】保存报告")
    output_file = Path(output_path)
    output_file.parent.mkdir(parents=True, exist_ok=True)

    with open(output_file, "w", encoding="utf-8") as f:
        f.write(report_text)

    # 同时保存JSON格式
    json_path = output_file.with_suffix(".json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump({
            "timestamp": datetime.now().isoformat(),
            "watchlist": watchlist,
            "summary": report.summary,
            "signals": report.signals,
            "data": {k: _serialize(v) for k, v in report.data.items()},
        }, f, ensure_ascii=False, indent=2, default=str)

    print(f"  文本报告: {output_file}")
    print(f"  JSON报告: {json_path}")

    # ── 5. 输出摘要 ──
    print("\n【5/5】复盘摘要")
    print(f"  大盘定性: {report.data.get('market_qualify', 'N/A')}")
    print(f"  综合评分: {report.data.get('emotion', {}).get('综合评分', 'N/A')}")
    print(f"  情绪: {report.data.get('emotion', {}).get('情绪状态', 'N/A')}")
    print(f"  仓位建议: {report.data.get('strategy', {}).get('仓位纪律', {}).get('总仓位', 'N/A')}")
    print(f"  观察清单: {len(report.data.get('watch_list', []))} 只")

    print("\n" + "=" * 70)
    print("复盘完成")
    print("=" * 70)

    return {
        "report": report,
        "modules": modules_results,
        "output_file": str(output_file),
        "json_file": str(json_path),
    }


def _serialize(obj):
    """序列化对象用于JSON导出"""
    if isinstance(obj, pd.DataFrame):
        return obj.to_dict("records")
    elif isinstance(obj, pd.Series):
        return obj.to_dict()
    elif isinstance(obj, dict):
        return {k: _serialize(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [_serialize(v) for v in obj]
    return obj


def main():
    parser = argparse.ArgumentParser(description="A股每日复盘一键入口")
    parser.add_argument("--watchlist", type=str, default=None,
                        help="观察清单，逗号分隔，如 'sh600519,sz000001'")
    parser.add_argument("--output", type=str, default=None,
                        help="输出文件路径")
    parser.add_argument("--post-market", action="store_true",
                        help="盘后补全模式")
    parser.add_argument("--save-data", action="store_true",
                        help="保存原始数据")
    parser.add_argument("--verbose", action="store_true",
                        help="详细输出")

    args = parser.parse_args()

    watchlist = args.watchlist.split(",") if args.watchlist else None

    run_daily_review(
        watchlist=watchlist,
        output_path=args.output,
        post_market=args.post_market,
        save_data=args.save_data,
        verbose=args.verbose,
    )


if __name__ == "__main__":
    main()
