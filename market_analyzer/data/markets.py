# -*- coding: utf-8 -*-
"""
Market configuration — 核心配置与状态判断

职责：
  - 市场代码前缀映射、代码分类体系
  - 标的统一状态判断（get_stock_status）
  - 涨跌停规则
  - 交易活跃度判断

辅助函数见 utils.py，跟踪数据持久化见 tracking.py。
"""

from typing import Any, Dict, List, Tuple

# Internal standard -> Sina format prefix
MARKET_PREFIX: Dict[str, str] = {
    "sh": "sh",  # Shanghai A-share
    "sz": "sz",  # Shenzhen A-share
    "bj": "bj",  # Beijing A-share
    "hk": "hk",  # Hong Kong
    "us": "gb_",  # US stocks (Sina format)
    "cf": "hf_",  # Futures (Sina format)
}

# User input suffix -> internal standard
MARKET_SUFFIX_MAP: Dict[str, str] = {
    ".sh": "sh",
    ".sz": "sz",
    ".bj": "bj",
    ".hk": "hk",
    ".us": "us",
    ".SS": "sh",  # Eastmoney format
    ".SZ": "sz",
    ".BJ": "bj",
}

# Pure-digit code auto-detection rules
MARKET_AUTO_RULES: List[Tuple[str, str, str]] = [
    ("6", "sh", "Shanghai main / STAR Market (600xxx/601xxx/603xxx/605xxx/688xxx)"),
    ("0", "sz", "Shenzhen main board (000xxx/001xxx)"),
    ("3", "sz", "Shenzhen ChiNext (300xxx/301xxx)"),
    ("8", "bj", "Beijing NEEQ / BSE (8xxxx/82xxx/83xxx/87xxx/88xxx)"),
    ("4", "bj", "Beijing NEEQ (4xxxx)"),
    ("92", "bj", "Beijing BSE (92xxx)"),
]

# Market information
MARKET_INFO: Dict[str, Dict[str, any]] = {
    "sh": {
        "name": "Shanghai Stock Exchange",
        "short": "SSE",
        "boards": ["Main Board", "STAR Market"],
        "code_prefix": ["60", "68", "69"],  # 600-609 Main, 688-689 STAR, 690-699
        "timezone": "Asia/Shanghai",
        "trade_hours": [("09:30", "11:30"), ("13:00", "15:00")],
    },
    "sz": {
        "name": "Shenzhen Stock Exchange",
        "short": "SZSE",
        "boards": ["Main Board", "SME Board", "ChiNext"],
        "code_prefix": ["00", "30"],  # 000-001 Main, 002 SME, 300-301 ChiNext
        "timezone": "Asia/Shanghai",
        "trade_hours": [("09:30", "11:30"), ("13:00", "15:00")],
    },
    "bj": {
        "name": "Beijing Stock Exchange",
        "short": "BSE",
        "boards": ["BSE", "NEEQ"],
        "code_prefix": ["43", "83", "87", "88", "92"],
        "timezone": "Asia/Shanghai",
        "trade_hours": [("09:30", "11:30"), ("13:00", "15:00")],
    },
}

# ═══════════════════════════════════════════════════════
# 指数代码规则
# ═══════════════════════════════════════════════════════

# Index code prefix: market -> code prefixes that identify an index
INDEX_PREFIX: Dict[str, List[str]] = {
    "sh": ["000"],  # 上证指数: sh000001(上证指数), sh000016(上证50), sh000688(科创50)...
    "sz": ["399"],  # 深证/国证指数: sz399001(深证成指), sz399006(创业板指), sz399317(国证A指)...
    "bj": ["899"],  # 北证指数: bj899050(北证50), bj899601(北证专精特新)...
}

# Index market information
INDEX_INFO: Dict[str, Dict[str, Any]] = {
    "sh": {
        "name": "Shanghai Indices",
        "short": "SSE_INDEX",
        "code_prefix": ["000"],
        "description": "上证系列指数，如上证指数、上证50、科创50、沪深300、中证500等",
    },
    "sz": {
        "name": "Shenzhen Indices",
        "short": "SZSE_INDEX",
        "code_prefix": ["399"],
        "description": "深证系列/国证系列指数，如深证成指、创业板指、深证100、国证A指等",
    },
    "bj": {
        "name": "Beijing Indices",
        "short": "BSE_INDEX",
        "code_prefix": ["899"],
        "description": "北证系列指数，如北证50、北证专精特新等",
    },
}

# Helper: build tuple of all index symbol prefixes for fast startswith() matching
INDEX_SYMBOL_PREFIXES: Tuple[str, ...] = tuple(
    f"{mkt}{p}" for mkt, prefixes in INDEX_PREFIX.items() for p in prefixes
)


# ═══════════════════════════════════════════════════════
# 全市场代码分类体系
# ═══════════════════════════════════════════════════════
# 按代码前缀将 A 股市场所有证券分为 6 大类：
#   stock — A股个股（含主板/科创板/创业板/北交所）
#   index — 指数（上证系列/深证系列）
#   bond  — 债券（含可转债/债券回购）
#   fund  — ETF/LOF/封闭式基金
#   reit  — 基础设施REITs
#   bshare — B股

CODE_CATEGORY: Dict[str, Dict[str, any]] = {
    "stock": {
        "name": "A股个股",
        "description": "沪深北交易所A股股票（含主板/科创板/创业板/北交所）",
        "code_prefix": {
            "sh": ["60", "68"],  # 600-609 主板, 688-689 科创板
            "sz": ["00", "30"],  # 000-003 深市主板+SME, 300-302 创业板
            "bj": ["92"],  # 北交所
        },
    },
    "index": {
        "name": "指数",
        "description": "上证系列指数、深证/国证系列指数、北证系列指数",
        "code_prefix": {
            "sh": ["000"],
            "sz": ["399"],
            "bj": ["899"],
        },
    },
    "bond": {
        "name": "债券",
        "description": "可转债、债券、债券回购",
        "code_prefix": {
            "sh": ["110", "111", "113", "118", "132", "204"],
            "sz": ["123", "127", "128", "131"],
        },
    },
    "fund": {
        "name": "ETF/LOF/基金",
        "description": "ETF交易型开放式基金、LOF上市型开放式基金、封闭式基金、科创板基金等",
        "code_prefix": {
            "sh": [
                "501",
                "502",
                "506",
                "510",
                "511",
                "512",
                "513",
                "515",
                "516",
                "517",
                "518",
                "520",
                "526",
                "530",
                "551",
                "560",
                "561",
                "562",
                "563",
                "588",
                "589",
                "880",
                "881",
                "999",
            ],
            "sz": [
                "159",
                "160",
                "161",
                "162",
                "163",
                "164",
                "165",
                "166",
                "167",
                "168",
                "169",
                "180",
            ],
        },
    },
    "reit": {
        "name": "REITs",
        "description": "基础设施证券投资基金",
        "code_prefix": {
            "sh": ["508", "900"],
        },
    },
    "bshare": {
        "name": "B股",
        "description": "人民币特种股票",
        "code_prefix": {
            "sz": ["200", "201"],
        },
    },
}

# 构建快速分类表: (market, code_prefix) -> category
CODE_CATEGORY_MAP: Dict[Tuple[str, str], str] = {}
for _cat, _info in CODE_CATEGORY.items():
    for _mkt, _prefixes in _info["code_prefix"].items():
        for _p in _prefixes:
            CODE_CATEGORY_MAP[(_mkt, _p)] = _cat


def get_code_category(symbol: str) -> str:
    """获取证券代码的分类。

    匹配策略：
      1. 先尝试2位前缀精确匹配（主要针对个股 60/68/00/30）
      2. 再尝试3位前缀精确匹配（主要针对基金/债券/指数等）

    Args:
        symbol: 证券代码，如 "sh600519"、"sz159915"、"sh000001"

    Returns:
        分类名称: "stock" / "index" / "bond" / "fund" / "reit" / "bshare" / "unknown"
    """
    sym = symbol.lower().strip()
    if len(sym) < 5:
        return "unknown"

    for mkt in ("sh", "sz", "bj"):
        if sym.startswith(mkt):
            code = sym[len(mkt) :]
            p2 = code[:2]
            key2 = (mkt, p2)
            if key2 in CODE_CATEGORY_MAP:
                return CODE_CATEGORY_MAP[key2]
            p3 = code[:3]
            key3 = (mkt, p3)
            if key3 in CODE_CATEGORY_MAP:
                return CODE_CATEGORY_MAP[key3]
            return "unknown"

    return "unknown"


# ═══════════════════════════════════════════════════════
# 标的统一状态体系
# ═══════════════════════════════════════════════════════
# 所有标的的状态统一由 get_stock_status() 判断，返回以下之一：
#
#   "normal"      — 正常交易（有成交量）
#   "delisted"    — 退市/吸收合并（无交易，有历史价格，无市值缺口）
#   "ipo"         — IPO暂缓/未发行（无交易，current=0, 发行价未确定）
#   "ipo_issued"  — 已发行待上市（无交易，current>0, 发行价已确定，总市值空）
#   "suspended"   — 停牌（无交易，有实时行情时间戳/涨停价）
#   "unknown"     — 无法分类
#
# 通用约定：
#   1. API层（无快照数据）使用 is_tradeable_stock(symbol, name) 轻量过滤
#   2. 快照层（有完整数据）使用 get_stock_status(...) 完整判断
#   3. 所有脚本统一使用这两个函数，不重复实现分类逻辑
# ═══════════════════════════════════════════════════════

# ── 名称特征（退市标的名称常见标记） ──
_DELISTED_NAME_MARKERS = [
    "退市",  # 退市XX（已退市，如退市紫晶、退市泽达）
    "已合并",  # 百联股份(已合并)
]
_DELISTED_NAME_SUFFIX = "退"  # 名称末尾带"退"（如 云创退、广道退）
_DELISTED_NAME_PREFIXES = ["PT"]  # PT类（如 PT水仙）

# ── 已知退市/吸收合并标的代码列表（名称无法判断但代码确认为退市） ──
DELISTED_SYMBOLS: set = {
    # 吸收合并标的
    "sh600849",  # 上药转换 → 被上海医药吸收合并
    "sh601313",  # 江南嘉捷 → 被三六零借壳
    "sz000022",  # 深赤湾A → 被招商港口吸收合并
    "sz000043",  # 中航善达 → 被招商积余吸收合并
    "sz002710",  # 慈铭体检 → 被美年健康吸收合并
    "sz300361",  # 奥赛康 → 借壳上市后更名
}


def is_delisted_by_name(name: str) -> bool:
    """根据名称判断是否为已退市/不可交易标的。"""
    if not name:
        return False
    for marker in _DELISTED_NAME_MARKERS:
        if marker in name:
            return True
    if name.endswith(_DELISTED_NAME_SUFFIX):
        return True
    for prefix in _DELISTED_NAME_PREFIXES:
        if name.startswith(prefix):
            return True
    return False


# ── NaN 判断辅助 ──


def _is_none_or_nan(val) -> bool:
    """判断值是否为 None 或 NaN（兼容 pandas NaN 和 Python None）。"""
    if val is None:
        return True
    try:
        import math

        return math.isnan(val)
    except (TypeError, ValueError):
        return False


def _is_not_none_or_nan(val) -> bool:
    """判断值是否非 None 且非 NaN。"""
    return not _is_none_or_nan(val)


# ── 统一状态判断（核心函数） ──


def get_stock_status(
    symbol: str,
    name: str,
    current: float = 0.0,
    yesterday_close: float = 0.0,
    volume_hand: int = 0,
    amount_wan: float = 0.0,
    market_cap_total: float = None,
    market_cap_circ: float = None,
    time: str = "09:00:00",
    limit_up: float = -1.0,
) -> str:
    """统一判断标的当前状态（基于快照数据）。

    判断优先级：
      1. 代码分类非个股 → "unknown"
      2. 有交易数据 → "normal"
      3. 停牌特征 (time非默认 / limit_up有值) → "suspended"
      4. 已知退市代码列表 → "delisted"  (优先级高于IPO，防止退市股被误判)
      5. IPO暂缓/未发行 (current=0, yesterday_close=0) → "ipo"
      6. 已发行待上市 (current>0, mcap_total空, mcap_circ有值) → "ipo_issued"
      7. 退市特征 (current>0, mcap_total有值, mcap_circ有值) → "delisted"
      8. 名称特征 → "delisted"
      9. 其余 → "unknown"

    Args:
        symbol: 证券代码
        name: 证券名称
        current: 当前价
        yesterday_close: 昨收价
        volume_hand: 成交量（手）
        amount_wan: 成交额（万元）
        market_cap_total: 总市值（亿）
        market_cap_circ: 流通市值（亿）
        time: 时间戳
        limit_up: 涨停价

    Returns:
        状态: "normal" / "delisted" / "ipo" / "ipo_issued" / "suspended" / "unknown"
    """
    # 0) 非个股不处理
    if get_code_category(symbol) != "stock":
        return "unknown"

    # 1) 有交易数据 → 正常交易
    if volume_hand > 0 or amount_wan > 0:
        return "normal"

    # 2) 停牌特征：有实时行情时间戳 或 涨停价有值
    if (time and time != "09:00:00") or (limit_up != -1.0):
        return "suspended"

    # 3) 已知退市代码列表（优先级高于IPO特征，防止退市股被误判为IPO）
    if symbol.lower() in DELISTED_SYMBOLS:
        return "delisted"

    # 4) IPO特征
    #    子组A: IPO暂缓/未发行 (current=0, yesterday_close=0)
    if current == 0.0 and yesterday_close == 0.0:
        return "ipo"
    #    子组B: 已发行待上市 (current>0, mcap_total空, mcap_circ有值)
    if current > 0 and _is_none_or_nan(market_cap_total) and _is_not_none_or_nan(market_cap_circ):
        return "ipo_issued"

    # 5) 退市特征：有历史价格且市值数据完整
    if (
        current > 0
        and _is_not_none_or_nan(market_cap_total)
        and _is_not_none_or_nan(market_cap_circ)
    ):
        return "delisted"

    # 6) 名称特征退市
    if is_delisted_by_name(name):
        return "delisted"

    return "unknown"


# ── API层轻量过滤（无快照数据时使用） ──


def is_tradeable_stock(symbol: str, name: str) -> bool:
    """API层轻量过滤：判断代码+名称是否像一个可交易的个股。

    只检查代码分类和名称特征，**不检查成交量**。
    停牌股当天无成交但复牌后正常交易，不应在此过滤掉。

    快照层使用 get_stock_status() 做完整判断。

    Args:
        symbol: 证券代码，如 "sh600519"
        name: 证券名称，如 "贵州茅台"

    Returns:
        True 表示该标的可能是可交易个股
    """
    if get_code_category(symbol) != "stock":
        return False
    if is_delisted_by_name(name):
        return False
    if symbol.lower() in DELISTED_SYMBOLS:
        return False
    return True


# ═══════════════════════════════════════════════════════
# 涨跌停规则
# ═══════════════════════════════════════════════════════
# 2026-07-06 起，主板 ST 股涨跌幅限制已从 5% 调整为 10%，
# 与主板普通股票一致。
# 涨跌停判断采用精确价法：涨停价 = round(昨收 × (1 + 限制%), 2)
# 当前价 >= 涨停价 → 涨停，当前价 <= 跌停价 → 跌停

# 各板块涨跌幅限制（按代码前缀匹配）
LIMIT_BOARDS: Dict[str, Dict[str, any]] = {
    "main": {
        "name": "主板",
        "code_prefix": ["60", "00"],
        "limit_pct": 10.0,
        "description": "沪市主板(60xxx) + 深市主板(00xxx)，含ST/*ST",
    },
    "star": {
        "name": "科创板",
        "code_prefix": ["68"],
        "limit_pct": 20.0,
        "description": "科创板(688xxx/689xxx)",
    },
    "chnext": {
        "name": "创业板",
        "code_prefix": ["30"],
        "limit_pct": 20.0,
        "description": "创业板(300xxx/301xxx)",
    },
    "bse": {
        "name": "北交所",
        "code_prefix": ["43", "83", "87", "88", "92"],
        "limit_pct": 30.0,
        "description": "北交所(43xxx/83xxx/87xxx/88xxx/92xxx)",
    },
}

# 构建快速匹配表：code_prefix -> limit_pct
CODE_LIMIT_MAP: Dict[str, float] = {}
for _board, _info in LIMIT_BOARDS.items():
    for _p in _info["code_prefix"]:
        CODE_LIMIT_MAP[_p] = _info["limit_pct"]


def get_limit_pct(symbol: str) -> float:
    """根据股票代码获取涨跌幅限制百分比。

    Args:
        symbol: 股票代码，如 "sh600519" 或 "sz300750"

    Returns:
        涨跌幅限制百分比，如 10.0, 20.0, 30.0
    """
    code = symbol[2:] if len(symbol) > 2 else symbol
    for prefix, pct in CODE_LIMIT_MAP.items():
        if code.startswith(prefix):
            return pct
    return 10.0  # 默认主板


def is_limit_up_exact(price: float, prev_close: float, symbol: str) -> bool:
    """精确判断是否涨停。

    交易所的涨停价计算方式：round(昨收 × (1 + 涨跌幅限制), 2)
    若当前价 >= 涨停价，说明已封死涨停。

    Args:
        price: 当前价
        prev_close: 昨收价
        symbol: 股票代码

    Returns:
        True 表示涨停
    """
    if prev_close <= 0:
        return False
    limit_pct = get_limit_pct(symbol)
    limit_price = round(prev_close * (1 + limit_pct / 100), 2)
    return price >= limit_price


def is_limit_down_exact(price: float, prev_close: float, symbol: str) -> bool:
    """精确判断是否跌停。

    交易所的跌停价计算方式：round(昨收 × (1 - 涨跌幅限制), 2)
    若当前价 <= 跌停价，说明已封死跌停。
    """
    if prev_close <= 0:
        return False
    limit_pct = get_limit_pct(symbol)
    limit_price = round(prev_close * (1 - limit_pct / 100), 2)
    return price <= limit_price


# ═══════════════════════════════════════════════════════
# 交易活跃度判断
# ═══════════════════════════════════════════════════════


def has_trading_data(volume_hand: int = 0, amount_wan: float = 0.0) -> bool:
    """判断是否有交易数据（成交量 > 0 或 成交额 > 0）。"""
    return volume_hand > 0 or amount_wan > 0


# ═══════════════════════════════════════════════════════
# 向后兼容导出（从 tracking.py / utils.py 重新导出）
# ═══════════════════════════════════════════════════════
# 新代码应直接从 tracking.py 和 utils.py 导入，
# 从 markets.py 导入仍可工作（兼容旧导入路径）。
# 注：以下相对导入在当前独立运行模式下已注释，如需使用请确保 tracking.py / utils.py 存在。

# from .tracking import (
#     SUSPENDED_SYMBOLS,
#     IPO_TRACKING,
#     check_ipo_status,
#     update_tracking,
#     get_tracking_data,
#     tracked_ipo_info,
#     ipo_monitor,
# )
# from .utils import (
#     split_snapshot_quotes,
#     compute_market_stats,
#     classify_no_trade_quotes,
# )
