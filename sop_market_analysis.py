#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
A股复盘SOP统一入口脚本
========================
整合全市场扫描 + 模块化分析引擎 + 策略报告生成

【SOP流程】
Step 1: 数据获取（腾讯API全市场扫描）
Step 2: 数据标准化（DataLoader）
Step 3: 模块化分析（14个分析模块并行/串行执行）
Step 4: 策略生成（基于全模块结果输出明日策略）
Step 5: 报告输出（JSON + Markdown）

【用法】
    python sop_market_analysis.py --date 20260819 --output ./report

【依赖】
    pip install pandas numpy requests pyarrow scipy
"""

import sys
import json
import argparse
from pathlib import Path
from datetime import datetime, time

sys.path.insert(0, '/mnt/agents/output')

import pandas as pd

from market_analyzer.data import TencentQuoteAPI
from market_analyzer.core.data_loader import DataLoader
from market_analyzer.core.analyzer import MarketAnalyzer
from market_analyzer.modules import (
    CapitalFlowModule, IndexTechModule, SectorRotationModule,
    SentimentModule, StockScannerModule, ValuationModule,
    ChipsModule, VolatilityModule, PatternsModule,
    RelativeStrengthModule, GapsModule, ScoringModule,
    BreadthModule, LimitUpLadderModule, StrategyGeneratorModule,
    OrderBookModule, CostDeviationModule, IntradayMomentumModule,
    CapTierModule, ETFAnalysisModule, StockIndexAnalyzerModule,
)
from market_analyzer.report.report_generator import ReportGenerator
from market_analyzer.report.intraday_report_generator import IntradayReportGenerator
from db_manager import load_snapshot_from_db, save_snapshot_to_db
from market_analyzer.core.history_loader import HistoryLoader, build_history_context


# =============================================================================
# Step 1: 全市场数据获取（三层优先级）
# =============================================================================
# 数据获取优先级：
#   1. 本地parquet文件（最快）
#   2. 本地SQLite数据库 daily_snapshot 表（次快）
#   3. 腾讯API实时下载（最慢，下载后自动持久化到本地）

def load_data_with_priority(trade_date: str, output_dir: str, parquet_path: str = None, 
                            batch_size: int = 400, snapshot_time: str = None) -> pd.DataFrame:
    """按优先级加载数据：指定快照 → parquet → SQLite → 腾讯API
    
    Args:
        trade_date: 交易日期，如 20260820
        output_dir: 输出目录根路径
        parquet_path: 直接指定parquet文件路径
        batch_size: API批次大小
        snapshot_time: 盘中快照时间，如 1043，将从 snapshots/ 目录加载
    """
    
    # 第0层：指定快照文件（盘中分析用）
    if snapshot_time:
        snapshot_dir = Path(output_dir) / "snapshots"
        snapshot_parquet = snapshot_dir / f"snapshot_{snapshot_time}.parquet"
        if snapshot_parquet.exists():
            print(f"\n[数据层0] 从盘中快照加载: {snapshot_parquet}")
            df_raw = pd.read_parquet(snapshot_parquet)
            print(f"  加载: {len(df_raw)} 条 (快照时间: {snapshot_time})")
            return df_raw
        print(f"\n[数据层0] 快照不存在: {snapshot_parquet}，降级到下一层")
    
    # 第1层：指定parquet文件
    if parquet_path and Path(parquet_path).exists():
        print(f"\n[数据层1] 从parquet加载: {parquet_path}")
        df_raw = pd.read_parquet(parquet_path)
        print(f"  加载: {len(df_raw)} 条")
        return df_raw
    
    # 自动查找默认路径的parquet（盘后数据）
    default_parquet = Path(output_dir) / f"{trade_date}.parquet"
    if default_parquet.exists():
        print(f"\n[数据层1] 从parquet加载: {default_parquet}")
        df_raw = pd.read_parquet(default_parquet)
        print(f"  加载: {len(df_raw)} 条")
        return df_raw
    
    # 第2层：本地SQLite数据库
    print(f"\n[数据层2] 检查本地数据库...")
    df_raw = load_snapshot_from_db(trade_date)
    if len(df_raw) > 0:
        print(f"  加载: {len(df_raw)} 条")
        return df_raw
    
    # 第3层：腾讯API实时下载
    print(f"\n[数据层3] 本地无数据，从腾讯API下载...")
    df_raw = fetch_market_data(batch_size=batch_size)
    
    # 自动持久化到本地
    print(f"\n[持久化] 保存到本地...")
    
    # 保存parquet（使用 pyarrow 原生 API，避免 pandas 兼容性问题）
    from parquet_utils import save_parquet
    default_parquet.parent.mkdir(parents=True, exist_ok=True)
    save_parquet(df_raw, default_parquet, compression='zstd')
    print(f"  [Parquet] {default_parquet}")
    
    # 保存到数据库
    try:
        save_snapshot_to_db(df_raw, trade_date)
    except Exception as e:
        print(f"  [DB] 保存失败（非致命）: {e}")
    
    return df_raw


def generate_all_stock_codes() -> list:
    """生成A股全市场代码列表"""
    codes = []
    codes += [f"sh{i:06d}" for i in range(600000, 610000)]
    codes += [f"sh{i:06d}" for i in range(688000, 690000)]
    codes += [f"sz{i:06d}" for i in range(1, 10000)]
    codes += [f"sz{i:06d}" for i in range(300000, 310000)]
    codes += [f"bj{i:06d}" for i in range(430000, 430500)]
    codes += [f"bj{i:06d}" for i in range(830000, 830500)]
    codes += [f"bj{i:06d}" for i in range(870000, 870500)]
    return codes


def fetch_market_data(batch_size: int = 400) -> pd.DataFrame:
    """获取全市场实时行情数据"""
    print("=" * 70)
    print("[SOP Step 1] 全市场数据获取")
    print("=" * 70)

    api = TencentQuoteAPI(batch_size=batch_size)

    # 核心指数
    print("\n>>> 获取核心指数...")
    df_index = api.get_index_quotes()
    print(f"    指数: {len(df_index)} 个")

    # 重点ETF
    print(">>> 获取重点ETF...")
    df_etf = api.get_etf_quotes()
    print(f"    ETF: {len(df_etf)} 只")

    # 全市场个股
    print(">>> 扫描全市场个股...")
    codes = generate_all_stock_codes()
    print(f"    标的数: {len(codes)}")
    df_stocks = api.get_batch_quotes(codes, as_dataframe=True)
    print(f"    成功: {len(df_stocks)} 条")

    # 合并
    df_all = pd.concat([df_index, df_etf, df_stocks], ignore_index=True)
    print(f"\n[Step 1完成] 总计 {len(df_all)} 条数据")
    return df_all


# =============================================================================
# 时间识别与报告路由
# =============================================================================

def get_report_type(force_intraday: bool = False, force_post_market: bool = False) -> str:
    """
    根据当前时间判断报告类型
    
    交易时间: 9:15-15:00 为盘中，其余为盘后
    可通过 force 参数强制指定
    
    Returns:
        "intraday" 或 "post_market"
    """
    if force_intraday:
        return "intraday"
    if force_post_market:
        return "post_market"
    
    now = datetime.now()
    current_time = now.time()
    
    # 交易时间判断（考虑盘前集合竞价 9:15-9:25 和盘中 9:30-15:00）
    market_open = time(9, 15)
    market_close = time(15, 0)
    
    if market_open <= current_time <= market_close:
        return "intraday"
    else:
        return "post_market"


def get_report_type_desc(report_type: str) -> str:
    """获取报告类型描述"""
    return {
        "intraday": "盘中应对策略",
        "post_market": "盘后复盘报告",
    }.get(report_type, "未知")


# =============================================================================
# Step 2: 数据标准化
# =============================================================================

def standardize_data(df: pd.DataFrame) -> pd.DataFrame:
    """标准化数据"""
    print("\n" + "=" * 70)
    print("[SOP Step 2] 数据标准化")
    print("=" * 70)

    loader = DataLoader()
    df_std = loader._standardize(df)
    print(f"[Step 2完成] 标准化后: {len(df_std)} 行, {len(df_std.columns)} 列")
    return df_std


# =============================================================================
# Step 3: 模块化分析
# =============================================================================

def run_analysis(df: pd.DataFrame, trade_date: str, base_dir: str = "/mnt/agents/output/market_data") -> dict:
    """执行全模块分析（含历史数据）"""
    print("\n" + "=" * 70)
    print("[SOP Step 3] 模块化分析引擎")
    print("=" * 70)

    engine = MarketAnalyzer()

    # 注册所有分析模块
    modules = [
        ("sentiment", SentimentModule),
        ("capital_flow", CapitalFlowModule),
        ("index_tech", IndexTechModule),
        ("sector_rotation", SectorRotationModule),
        ("stock_scanner", StockScannerModule),
        ("valuation", ValuationModule),
        ("chips", ChipsModule),
        ("volatility", VolatilityModule),
        ("patterns", PatternsModule),
        ("relative_strength", RelativeStrengthModule),
        ("gaps", GapsModule),
        ("scoring", ScoringModule),
        ("breadth", BreadthModule),
        ("limit_up_ladder", LimitUpLadderModule),
        ("order_book", OrderBookModule),
        ("cost_deviation", CostDeviationModule),
        ("intraday_momentum", IntradayMomentumModule),
        ("cap_tier", CapTierModule),
        ("etf_analysis", ETFAnalysisModule),
        ("stock_index_analyzer", StockIndexAnalyzerModule),
    ]

    for name, mod_class in modules:
        engine.register(mod_class, name=name)
        print(f"  [注册] {name}")

    # 加载历史数据（供需要历史数据的模块使用）
    print("\n>>> 加载历史数据...")
    history_context = build_history_context(trade_date, base_dir)
    print(f"    可用历史日期: {len(history_context['available_dates'])} 天")
    print(f"    最近7天数据: {list(history_context['history'].keys())}")
    print(f"    涨停历史: {len(history_context['limit_up_history'])} 天")

    # 执行分析（第一轮：基础模块，传入历史context）
    print("\n>>> 执行基础分析模块...")
    results = engine.execute(df, context=history_context)

    # 构建context供策略生成器使用（合并历史数据）
    context = {}
    for name, result in results.items():
        if result:
            context[name] = result.data
    context.update(history_context)  # 合并历史数据

    # 第二轮：策略生成（依赖context）
    print(">>> 生成明日策略...")
    engine.register(StrategyGeneratorModule, name="strategy")
    strategy_result = engine.modules["strategy"].analyze(df, context)
    results["strategy"] = strategy_result
    context["strategy"] = strategy_result.data

    print(f"\n[Step 3完成] 共 {len(results)} 个模块")
    return results, context


# =============================================================================
# Step 4 & 5: 报告生成与保存（支持盘中/盘后双模式）
# =============================================================================

def generate_report(results: dict, context: dict, trade_date: str, output_dir: str, 
                    report_type: str = "post_market"):
    """
    生成并保存报告（自动根据时间路由盘中/盘后模板）
    
    Args:
        results: 分析结果字典
        context: 上下文数据
        trade_date: 交易日期
        output_dir: 输出目录
        report_type: "intraday" 或 "post_market"
    """
    print("\n" + "=" * 70)
    print(f"[SOP Step 4/5] 报告生成与保存 | 模式: {get_report_type_desc(report_type)}")
    print("=" * 70)

    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    # 1. 保存JSON（通用）
    json_path = out_path / f"{trade_date}_analysis.json"
    json_data = {}
    for name, result in results.items():
        if result:
            json_data[name] = result.to_dict()

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(json_data, f, ensure_ascii=False, indent=2, default=str)
    print(f"  [JSON] {json_path}")

    # 2. 根据报告类型生成对应报告
    if report_type == "intraday":
        md_path = _generate_intraday_report(results, context, trade_date, out_path)
    else:
        md_path = _generate_post_market_report(results, context, trade_date, out_path)

    print(f"\n[Step 4/5完成] 报告已保存")
    return json_path, md_path


def _generate_post_market_report(results: dict, context: dict, trade_date: str, out_path: Path):
    """生成盘后复盘报告（原逻辑）"""
    md_path = out_path / f"{trade_date}_report.md"
    gen = ReportGenerator(trade_date)
    gen.add_header(f"A股市场复盘报告 ({trade_date})")

    # 大盘定性
    strategy_data = results.get("strategy")
    if strategy_data:
        gen.sections.append(f"## 大盘定性\n\n")
        gen.sections.append(f"**{strategy_data.data.get('market_qualify', '未知')}**\n\n")
        gen.sections.append(f"情绪指数: {strategy_data.data.get('sentiment_score', 5):.1f}/10 ({strategy_data.data.get('mood', '中性')})\n\n")

    # 各模块结果
    module_order = [
        "sentiment", "capital_flow", "index_tech", "sector_rotation",
        "chips", "volatility", "patterns", "relative_strength",
        "gaps", "scoring", "breadth", "limit_up_ladder",
        "stock_scanner", "valuation",
    ]

    for name in module_order:
        if name in results and results[name]:
            gen.add_module_result(results[name], level=2)

    # 明日策略
    if strategy_data:
        gen.sections.append("## 明日策略\n\n")
        forecast = strategy_data.data.get("forecast", {})
        gen.sections.append("### 大盘预判\n\n")
        gen.sections.append(f"- **支撑**: {forecast.get('support', 'N/A')}\n")
        gen.sections.append(f"- **压力**: {forecast.get('pressure', 'N/A')}\n")
        gen.sections.append(f"- **乐观情景**: {forecast.get('optimistic', 'N/A')}\n")
        gen.sections.append(f"- **中性情景**: {forecast.get('neutral', 'N/A')}\n")
        gen.sections.append(f"- **悲观情景**: {forecast.get('pessimistic', 'N/A')}\n\n")

        sector_cfg = strategy_data.data.get("sector_config", {})
        gen.sections.append("### 板块配置\n\n")
        gen.sections.append(f"- **主攻**: {', '.join(sector_cfg.get('主攻', []))}\n")
        gen.sections.append(f"- **防御**: {', '.join(sector_cfg.get('防御', []))}\n")
        gen.sections.append(f"- **回避**: {', '.join(sector_cfg.get('回避', []))}\n")
        gen.sections.append(f"- **风格判断**: {sector_cfg.get('风格', '未知')}\n\n")

        pos = strategy_data.data.get("position_discipline", {})
        gen.sections.append("### 仓位纪律\n\n")
        gen.sections.append(f"- **总仓位区间**: {pos.get('总仓位', 'N/A')}\n")
        gen.sections.append(f"- **开仓条件**: {pos.get('开仓条件', 'N/A')}\n")
        gen.sections.append(f"- **止损信号**: {pos.get('止损信号', 'N/A')}\n\n")

        watch = strategy_data.data.get("watch_list", [])
        gen.sections.append("### 观察清单\n\n")
        for i, w in enumerate(watch, 1):
            gen.sections.append(f"{i}. **{w.get('name', 'N/A')}** ({w.get('code', 'N/A')})\n")
            gen.sections.append(f"   - 逻辑: {w.get('logic', 'N/A')}\n")
            gen.sections.append(f"   - 观察要点: {w.get('观察要点', 'N/A')}\n\n")

        # 关键异常信号
        key_signals = strategy_data.data.get("key_signals", [])
        if key_signals:
            gen.sections.append("### 关键异常信号\n\n")
            for sig in key_signals:
                gen.sections.append(f"- {sig}\n")
            gen.sections.append("\n")

    gen.save(str(md_path))
    print(f"  [Markdown-盘后] {md_path}")
    return md_path


def _generate_intraday_report(results: dict, context: dict, trade_date: str, out_path: Path):
    """生成盘中应对策略报告"""
    md_path = out_path / f"{trade_date}_intraday_report.md"
    gen = IntradayReportGenerator(trade_date)
    
    # 使用分析结果生成盘中报告
    report_content = gen.generate(results, context)
    
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(report_content)
    
    print(f"  [Markdown-盘中] {md_path}")
    return md_path


# =============================================================================
# 主程序
# =============================================================================

def main():
    parser = argparse.ArgumentParser(description="A股复盘SOP统一入口（支持盘中/盘后自动识别）")
    parser.add_argument("--date", type=str, default=datetime.now().strftime("%Y%m%d"),
                        help="交易日期，如 20260819")
    parser.add_argument("--output", type=str, default="/mnt/agents/output/market_data",
                        help="输出目录")
    parser.add_argument("--parquet", type=str, default=None,
                        help="直接使用已有parquet文件，跳过数据获取")
    parser.add_argument("--batch-size", type=int, default=400,
                        help="腾讯API批次大小")
    parser.add_argument("--snapshot", type=str, default=None,
                        help="指定盘中快照时间分析，如 1043 (将从 snapshots/snapshot_1043.parquet 加载)")
    parser.add_argument("--intraday", action="store_true",
                        help="强制使用盘中应对策略模式（覆盖自动判断）")
    parser.add_argument("--post-market", action="store_true",
                        help="强制使用盘后复盘报告模式（覆盖自动判断）")
    args = parser.parse_args()

    trade_date = args.date
    output_dir = f"{args.output}/{trade_date[:4]}/{trade_date[4:6]}/{trade_date[6:]}"

    # 判断报告类型
    report_type = get_report_type(
        force_intraday=args.intraday,
        force_post_market=args.post_market
    )
    
    # 如果指定了快照，强制为盘中模式
    if args.snapshot:
        report_type = "intraday"
        print(f"[CLI] 指定快照 {args.snapshot}，强制盘中模式")

    print("\n" + "=" * 70)
    print(f"A股复盘SOP | 日期: {trade_date} | 模式: {get_report_type_desc(report_type)}")
    if args.snapshot:
        print(f"[CLI] 分析快照: {args.snapshot}")
    print(f"当前时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 70)

    # Step 1 & 2: 数据获取与标准化（四层优先级：快照 → parquet → SQLite → API）
    df_raw = load_data_with_priority(trade_date, output_dir, args.parquet, args.batch_size, args.snapshot)
    df_std = standardize_data(df_raw)

    # Step 3: 分析（传入历史数据）
    results, context = run_analysis(df_std, trade_date, args.output)

    # Step 4 & 5: 报告（根据时间自动路由盘中/盘后模板）
    json_path, md_path = generate_report(results, context, trade_date, output_dir, report_type)

    print("\n" + "=" * 70)
    print("SOP执行完成")
    print(f"  报告模式: {get_report_type_desc(report_type)}")
    if args.snapshot:
        print(f"  分析快照: {args.snapshot}")
    print(f"  JSON: {json_path}")
    print(f"  Markdown: {md_path}")
    print("=" * 70)


if __name__ == "__main__":
    main()
