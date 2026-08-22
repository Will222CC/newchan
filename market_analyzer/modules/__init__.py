# -*- coding: utf-8 -*-
"""分析模块集合 - 带容错导入"""

__all__ = []

# 基础模块（优先导入）
try:
    from .sentiment import SentimentModule
    __all__.append("SentimentModule")
except Exception as e:
    print(f"[modules] SentimentModule 导入跳过: {e}")
    SentimentModule = None

try:
    from .sector_rotation import SectorRotationModule
    __all__.append("SectorRotationModule")
except Exception as e:
    print(f"[modules] SectorRotationModule 导入跳过: {e}")
    SectorRotationModule = None

try:
    from .index_tech import IndexTechModule
    __all__.append("IndexTechModule")
except Exception as e:
    print(f"[modules] IndexTechModule 导入跳过: {e}")
    IndexTechModule = None

try:
    from .chips_module import ChipsModule
    __all__.append("ChipsModule")
except Exception as e:
    print(f"[modules] ChipsModule 导入跳过: {e}")
    ChipsModule = None

try:
    from .etf_analysis_module import ETFAnalysisModule
    __all__.append("ETFAnalysisModule")
except Exception as e:
    print(f"[modules] ETFAnalysisModule 导入跳过: {e}")
    ETFAnalysisModule = None

try:
    from .order_book_module import OrderBookModule
    __all__.append("OrderBookModule")
except Exception as e:
    print(f"[modules] OrderBookModule 导入跳过: {e}")
    OrderBookModule = None

try:
    from .valuation import ValuationModule
    __all__.append("ValuationModule")
except Exception as e:
    print(f"[modules] ValuationModule 导入跳过: {e}")
    ValuationModule = None

try:
    from .strategy_generator import StrategyGeneratorModule
    __all__.append("StrategyGeneratorModule")
except Exception as e:
    print(f"[modules] StrategyGeneratorModule 导入跳过: {e}")
    StrategyGeneratorModule = None

# v2.1 新增模块
try:
    from .trend_engine import TrendEngineModule
    __all__.append("TrendEngineModule")
except Exception as e:
    print(f"[modules] TrendEngineModule 导入跳过: {e}")
    TrendEngineModule = None

try:
    from .financial_quality import FinancialQualityModule
    __all__.append("FinancialQualityModule")
except Exception as e:
    print(f"[modules] FinancialQualityModule 导入跳过: {e}")
    FinancialQualityModule = None

try:
    from .fund_flow_module import FundFlowModule
    __all__.append("FundFlowModule")
except Exception as e:
    print(f"[modules] FundFlowModule 导入跳过: {e}")
    FundFlowModule = None

try:
    from .report_generator import ReportGenerator
    __all__.append("ReportGenerator")
except Exception as e:
    print(f"[modules] ReportGenerator 导入跳过: {e}")
    ReportGenerator = None

# 其他模块（容错导入）
import importlib

_optional_modules = [
    ("CapitalFlowModule", ".capital_flow"),
    ("StockScannerModule", ".stock_scanner"),
    ("VolatilityModule", ".volatility_module"),
    ("PatternsModule", ".patterns_module"),
    ("RelativeStrengthModule", ".relative_strength_module"),
    ("GapsModule", ".gaps_module"),
    ("ScoringModule", ".scoring_module"),
    ("BreadthModule", ".breadth_module"),
    ("LimitUpLadderModule", ".limit_up_ladder"),
    ("CostDeviationModule", ".cost_deviation_module"),
    ("IntradayMomentumModule", ".intraday_momentum_module"),
    ("CapTierModule", ".cap_tier_module"),
    ("StockIndexAnalyzerModule", ".stock_index_analyzer"),
]

for class_name, module_path in _optional_modules:
    try:
        module = importlib.import_module(module_path, package=__package__)
        cls = getattr(module, class_name, None)
        if cls:
            globals()[class_name] = cls
            __all__.append(class_name)
    except Exception as e:
        # 静默跳过可选模块，但记录到变量供调试
        globals()[class_name] = None

# 兼容导出
try:
    from .stock_index_analyzer import analyze_stock
    __all__.append("analyze_stock")
except Exception:
    analyze_stock = None

# v3.1 崩盘板块检测引擎
try:
    from .crash_sector_engine_v3 import CrashSectorEngine, CrashSectorConfig
    __all__.extend(["CrashSectorEngine", "CrashSectorConfig"])
except Exception as e:
    print(f"[modules] CrashSectorEngine 导入跳过: {e}")
    CrashSectorEngine = None
    CrashSectorConfig = None
