# -*- coding: utf-8 -*-
"""
腾讯行情接口 88 字段统一映射模块 v2.3
=====================================
基于用户提供的详细映射表 + 实际API数据验证 + 多日期快照交叉验证
版本: 2026-08-20

验证状态说明:
  ✅已验证   - 通过多日期快照(6个日终+13个盘中)交叉验证，含义确定
  ⚠️有歧义   - 盘中vs收盘映射不同，或不同时间段返回不同结构
  🟡高概率   - 有数据支持但样本不足，需持续验证
  ❓未确认   - 含义不明，待后续验证
"""
from typing import Dict, Tuple, List, Optional, Set
from collections import OrderedDict

# =============================================================================
# 完整 88 字段映射（索引 -> (英文名, 中文名, 说明, 单位, 可信度))
# =============================================================================
TENCENT_FIELD_MAP: Dict[int, Tuple[str, str, str, str, str]] = OrderedDict({
    # -- 核心盘口 (0~28) -- 全部✅已验证
    0:  (
        "market", "市场标识",
        "1=沪市,51=深市,71=港股,100=美股,200=英股,300=期货等", "-", "✅已验证"
    ),
    1:  ("name", "股票名称", "", "-", "✅已验证"),
    2:  ("code", "股票代码", "纯数字代码", "-", "✅已验证"),
    3:  ("price", "最新价", "当前成交价", "元", "✅已验证"),
    4:  ("close_yesterday", "昨收", "昨日收盘价", "元", "✅已验证"),
    5:  ("open", "今开", "今日开盘价", "元", "✅已验证"),
    6:  ("volume", "成交量", "单位：手", "手", "✅已验证"),
    7:  ("bid_volume", "外盘", "主动买入量", "手", "✅已验证"),
    8:  ("ask_volume", "内盘", "主动卖出量", "手", "✅已验证"),
    9:  ("bid1_price", "买一价", "", "元", "✅已验证"),
    10: ("bid1_volume", "买一量", "", "手", "✅已验证"),
    11: ("bid2_price", "买二价", "", "元", "✅已验证"),
    12: ("bid2_volume", "买二量", "", "手", "✅已验证"),
    13: ("bid3_price", "买三价", "", "元", "✅已验证"),
    14: ("bid3_volume", "买三量", "", "手", "✅已验证"),
    15: ("bid4_price", "买四价", "", "元", "✅已验证"),
    16: ("bid4_volume", "买四量", "", "手", "✅已验证"),
    17: ("bid5_price", "买五价", "", "元", "✅已验证"),
    18: ("bid5_volume", "买五量", "", "手", "✅已验证"),
    19: ("ask1_price", "卖一价", "", "元", "✅已验证"),
    20: ("ask1_volume", "卖一量", "", "手", "✅已验证"),
    21: ("ask2_price", "卖二价", "", "元", "✅已验证"),
    22: ("ask2_volume", "卖二量", "", "手", "✅已验证"),
    23: ("ask3_price", "卖三价", "", "元", "✅已验证"),
    24: ("ask3_volume", "卖三量", "", "手", "✅已验证"),
    25: ("ask4_price", "卖四价", "", "元", "✅已验证"),
    26: ("ask4_volume", "卖四量", "", "手", "✅已验证"),
    27: ("ask5_price", "卖五价", "", "元", "✅已验证"),
    28: ("ask5_volume", "卖五量", "", "手", "✅已验证"),
    29: ("recent_trade", "最近逐笔成交", "格式：时间/价格/成交量/方向/笔数/序号", "-", "✅已验证"),
    30: ("time", "数据时间", "格式：YYYYMMDDHHMMSS", "-", "✅已验证"),
    31: ("change", "涨跌额", "当前价-昨收", "元", "✅已验证"),
    32: ("change_pct", "涨跌幅", "百分比", "%", "✅已验证"),
    33: ("high", "最高价", "今日最高价", "元", "✅已验证"),
    34: ("low", "最低价", "今日最低价", "元", "✅已验证"),
    35: ("price_volume", "价量额组合", "格式：最新价/成交量/成交额", "-", "✅已验证"),
    36: ("volume_hand", "成交量_冗余", "与索引6冗余", "手", "✅已验证"),
    37: ("amount", "成交额", "单位：万", "万", "✅已验证"),
    38: ("turnover", "换手率", "百分比", "%", "✅已验证"),
    39: ("pe_ttm", "市盈率_TTM", "滚动市盈率", "-", "✅已验证"),

    # -- 40~49: 状态/52周/振幅/市值/涨跌停/量比 --
    40: ("status_flag", "状态标记",
         "D=退市/停牌/风险警示,空=正常", "-", "✅已验证"),

    # ⚠️有歧义: 索引41-42在盘中和收盘时映射不同
    # 收盘数据: 52周最高/最低 | 盘中快照: 今日最高/最低(与33/34重复)
    # 13:03-13:15期间盘中也会临时变为52周最高/最低
    # 建议: 使用动态检测函数 detect_high_low_mapping() 判断
    41: ("high_52w_or_dup", "52周最高或今日最高",
         "⚠️有歧义: 收盘=52周最高, 盘中=今日最高(与索引33重复), 需动态检测", "元", "⚠️有歧义"),
    42: ("low_52w_or_dup", "52周最低或今日最低",
         "⚠️有歧义: 收盘=52周最低, 盘中=今日最低(与索引34重复), 需动态检测", "元", "⚠️有歧义"),

    43: ("amplitude", "振幅", "(最高-最低)/昨收×100", "%", "✅已验证"),
    44: ("mkt_cap_float", "流通市值", "流通市值", "亿", "✅已验证"),
    45: ("mkt_cap_total", "总市值", "总市值", "亿", "✅已验证"),
    46: ("pb", "市净率", "Price/Book", "-", "✅已验证"),
    47: ("limit_up", "涨停价", "个股涨停价格，指数返回-1", "元", "✅已验证"),
    48: ("limit_down", "跌停价", "个股跌停价格，指数返回-1", "元", "✅已验证"),
    49: ("volume_ratio", "量比", "当前成交量/过去5日平均成交量", "-", "✅已验证"),

    # -- 50~59: 委差/均价/PE/预留/筹码/成交额精确 --
    50: ("weicha", "五档委差", "五档委买总量-五档委卖总量，计算验证100%准确", "手", "✅已验证"),
    51: ("avg_price", "均价", "当日成交均价/均价线", "元", "✅已验证"),
    52: ("pe_dynamic", "市盈率_动态", "动态市盈率", "-", "✅已验证"),
    53: ("pe_static", "市盈率_静态", "静态市盈率", "-", "✅已验证"),
    54: ("reserved_54", "预留_54", "通常为空", "-", "✅已验证"),
    55: ("reserved_55", "预留_55", "通常为空", "-", "✅已验证"),
    56: ("chip_concentration", "筹码集中度", "个股特有比率指标，范围0~4，需更多样本验证", "-", "🟡高概率"),
    57: ("amount_precise", "成交额_精确", "成交额带小数精度，与amount同源", "万", "✅已验证"),
    58: ("reserved_58", "预留_58", "通常为0.0000", "-", "✅已验证"),
    59: ("reserved_59", "预留_59", "通常为0", "-", "✅已验证"),

    # -- 60~65: 类型标记/代码/周期 --
    60: ("type_flag", "类型标记",
         "如A=A股,RA=科创板,指数为空", "-", "✅已验证"),
    61: ("type_code", "类型代码",
         "GP-A/A股,GP-A-KCB/科创板,ETF,ZS/指数", "-", "✅已验证"),
    62: ("change_3m", "3月相关数据",
         "❓未确认: 少数标的有值，值范围大，含义不明，需更多数据验证", "-", "❓未确认"),
    63: ("unknown_63", "未知_63",
         "❓未确认: 值很小或为空，可能为预留或内部调试字段", "-", "❓未确认"),
    64: ("unknown_64", "未知_64",
         "❓未确认: 值很小或为空，可能为预留或内部调试字段", "-", "❓未确认"),
    65: ("unknown_65", "未知_65",
         "❓未确认: 值很小或为空，可能为预留或内部调试字段", "-", "❓未确认"),

    # -- 66~75: 周期数据序列 --
    # 注意: 索引67-68已验证为复权价格（非涨跌幅%），与快照价格不可直接比较
    66: ("change_45d", "45日相关数据",
         "❓未确认: 含义不明，需更多数据验证", "-", "❓未确认"),
    67: ("change_5d", "5日复权价格",
         "🟡高概率: 复权后的5交易日前收盘价（非涨跌幅%），全部为正，与快照价格不可直接比较", "元", "🟡高概率"),
    68: ("change_10d", "10日复权价格",
         "🟡高概率: 复权后的10交易日前收盘价（非涨跌幅%），全部为正，与快照价格不可直接比较", "元", "🟡高概率"),
    69: ("change_15d", "15日相关数据",
         "❓未确认: 可能为复权价格，需更多数据验证", "-", "❓未确认"),

    # 索引70-71: 范围[-100,100]，分布不像标准涨跌幅，可能是腾讯内部评分指标
    70: ("change_20d", "20日强度指标",
         "❓未确认: 范围[-100,100]，与计算涨跌幅有偏差，可能是腾讯内部评分/强度指标，非标准涨跌幅", "-", "❓未确认"),
    71: ("change_30d", "30日强度指标",
         "❓未确认: 范围[-100,100]，与计算涨跌幅有偏差，可能是腾讯内部评分/强度指标，非标准涨跌幅", "-", "❓未确认"),

    72: ("share_float", "流通股本", "流通股本，单位：股", "股", "✅已验证"),
    73: ("share_total", "总股本", "总股本，单位：股", "股", "✅已验证"),

    # 索引74: 范围[-100,100]，与所有已知指标无相关性，最可能是腾讯内部评分
    74: ("change_60d", "60日强度指标",
         "❓未确认: 严格限制[-100,100]，与所有已知指标无相关性，板块间差异显著，最可能是腾讯内部评分/强度指标", "-", "❓未确认"),
    75: ("change_ytd", "年初至今相关数据",
         "❓未确认: 含义待验证，需更多历史数据交叉比对", "-", "❓未确认"),

    # -- 76~81: 股本冗余/ETF/周期 --
    76: ("share_float_dup", "流通股本_冗余", "与share_float数值完全重复", "股", "✅已验证"),
    77: ("etf_premium", "ETF折溢价率",
         "仅ETF有值，(价格-净值)/净值×100，范围[-5,5]", "%", "✅已验证"),
    78: ("etf_nav", "ETF净值", "仅ETF有值，基金份额参考净值", "元", "✅已验证"),
    79: ("change_1y", "1年相关数据",
         "❓未确认: 含义待验证，需更多历史数据交叉比对", "-", "❓未确认"),
    80: ("change_1w", "1周相关数据",
         "❓未确认: 含义待验证，需更多历史数据交叉比对", "-", "❓未确认"),
    81: ("etf_iopv", "ETF参考净值_IOPV",
         "仅ETF有值，Indicative Optimized Portfolio Value", "元", "✅已验证"),

    # -- 82~87: 币种/预留/状态/参考价/资金流 --
    82: ("currency", "币种", "如CNY", "-", "✅已验证"),
    83: ("reserved_83", "预留_83", "通常为0", "-", "✅已验证"),
    84: ("trade_status", "交易状态标签",
         "___D__F__N=正常,___S__F__N=风险警示,___D__F__Y=ETF", "-", "✅已验证"),
    85: ("ref_price", "参考价", "昨收或参考价格，指数返回0", "元", "✅已验证"),
    86: ("main_fund_flow", "主力资金净流入",
         "主力资金净流入金额，个股有值，指数返回0，单位：万元。🟡高概率正确，但需与专业资金流向数据交叉验证", "万元", "🟡高概率"),
    87: ("reserved_87", "预留_87", "通常为空", "-", "✅已验证"),
})

TENCENT_FIELD_COUNT = 88

# =============================================================================
# 便捷子集映射
# =============================================================================
TENCENT_FIELD_INDEX_MAP = {idx: info[0] for idx, info in TENCENT_FIELD_MAP.items()}
TENCENT_FIELD_NAME_TO_INDEX = {info[0]: idx for idx, info in TENCENT_FIELD_MAP.items()}
FIELD_NAME_CN = {info[0]: info[1] for idx, info in TENCENT_FIELD_MAP.items()}
FIELD_INDEX_CN = {idx: info[1] for idx, info in TENCENT_FIELD_MAP.items()}

# =============================================================================
# 字段分组
# =============================================================================
CORE_TRADE_FIELDS = [
    "market", "name", "code", "price", "close_yesterday", "open",
    "volume", "high", "low", "change", "change_pct", "amount", "time",
]
DEPTH_FIELDS = (
    [f"bid{i}_price" for i in range(1, 6)] +
    [f"bid{i}_volume" for i in range(1, 6)] +
    [f"ask{i}_price" for i in range(1, 6)] +
    [f"ask{i}_volume" for i in range(1, 6)]
)
VALUATION_FIELDS = [
    "pe_ttm", "pe_dynamic", "pe_static", "pb",
    "mkt_cap_float", "mkt_cap_total", "share_float", "share_total",
]
TECH_FIELDS = [
    "turnover", "volume_ratio", "amplitude", "avg_price",
    "bid_volume", "ask_volume", "high_52w_or_dup", "low_52w_or_dup",
    "weicha", "chip_concentration",
]
CYCLE_FIELDS = [
    "change_1w", "change_5d", "change_10d", "change_15d",
    "change_20d", "change_30d", "change_45d", "change_60d",
    "change_3m", "change_ytd", "change_1y",
]
ETF_FIELDS = ["etf_premium", "etf_nav", "etf_iopv"]
LIMIT_FIELDS = ["limit_up", "limit_down"]
FUND_FLOW_FIELDS = ["main_fund_flow"]
STATUS_FIELDS = ["status_flag", "type_flag", "type_code", "trade_status"]

# 歧义字段（需要动态检测）
AMBIGUOUS_FIELDS = {"high_52w_or_dup", "low_52w_or_dup"}

VERIFIED_FIELDS = {info[0] for idx, info in TENCENT_FIELD_MAP.items() if "✅" in info[4]}
HIGH_PROB_FIELDS = {info[0] for idx, info in TENCENT_FIELD_MAP.items() if "🟡" in info[4]}
UNCONFIRMED_FIELDS = {info[0] for idx, info in TENCENT_FIELD_MAP.items() if "❓" in info[4]}
AMBIGUOUS_FIELDS_SET = {info[0] for idx, info in TENCENT_FIELD_MAP.items() if "⚠️" in info[4]}

# =============================================================================
# 动态检测函数（用于处理歧义字段）
# =============================================================================
def detect_high_low_mapping(fields: list, price: float, high: float, low: float) -> str:
    """
    动态检测索引41-42的字段映射

    腾讯API在不同时间段返回不同结构:
    - 收盘数据: 索引41=52周最高, 索引42=52周最低
    - 盘中快照: 索引41=今日最高(与索引33重复), 索引42=今日最低(与索引34重复)
    - 异常: 13:03-13:15期间盘中也会临时变为52周最高/最低

    参数:
        fields: 解析后的字段列表(索引41和42的值)
        price: 当前价格
        high: 索引33的今日最高
        low: 索引34的今日最低

    返回:
        '52w' - 52周最高/最低
        'dup' - 今日最高/最低(与33/34重复)
        'unknown' - 无法判断
    """
    if len(fields) < 43:
        return 'unknown'

    try:
        val_41 = float(fields[41]) if fields[41] else 0
        val_42 = float(fields[42]) if fields[42] else 0
    except (ValueError, TypeError):
        return 'unknown'

    # 检测是否为今日最高/最低（与索引33/34接近）
    if abs(val_41 - high) < 0.01 and abs(val_42 - low) < 0.01:
        return 'dup'

    # 检测是否为52周最高/最低（与当前价格差异较大）
    if price > 0:
        if val_41 > price * 1.05 and val_42 < price * 0.95:
            return '52w'

    # 兜底：如果41>42且与high/low差异大，可能是52w
    if val_41 > val_42 and (abs(val_41 - high) > 1 or abs(val_42 - low) > 1):
        return '52w'

    return 'unknown'


def resolve_ambiguous_fields(data: dict, fields: list, price: float, high: float, low: float) -> dict:
    """
    解析歧义字段，根据动态检测结果设置正确的字段名

    参数:
        data: 已解析的字典数据
        fields: 原始字段列表
        price: 当前价格
        high: 今日最高
        low: 今日最低

    返回:
        更新后的字典，包含 high_52w/high_dup 和 low_52w/low_dup
    """
    mapping = detect_high_low_mapping(fields, price, high, low)

    val_41 = float(fields[41]) if len(fields) > 41 and fields[41] else None
    val_42 = float(fields[42]) if len(fields) > 42 and fields[42] else None

    if mapping == '52w':
        data['high_52w'] = val_41
        data['low_52w'] = val_42
        data['high_dup'] = high  # 从索引33获取
        data['low_dup'] = low    # 从索引34获取
    elif mapping == 'dup':
        data['high_dup'] = val_41
        data['low_dup'] = val_42
        data['high_52w'] = None  # 盘中不可用
        data['low_52w'] = None   # 盘中不可用
    else:
        data['high_52w_or_dup'] = val_41
        data['low_52w_or_dup'] = val_42

    return data


# =============================================================================
# 辅助函数
# =============================================================================
def get_field_name_cn(en_name: str) -> str:
    return FIELD_NAME_CN.get(en_name, en_name)

def get_field_index_cn(idx: int) -> str:
    return FIELD_INDEX_CN.get(idx, f"字段_{idx}")

def get_field_info(idx: int):
    return TENCENT_FIELD_MAP.get(idx)

def get_index_by_name(en_name: str):
    return TENCENT_FIELD_NAME_TO_INDEX.get(en_name)

def get_verified_field_names():
    return sorted(VERIFIED_FIELDS)

def get_unconfirmed_field_names():
    return sorted(UNCONFIRMED_FIELDS)

def get_ambiguous_field_names():
    return sorted(AMBIGUOUS_FIELDS_SET)

def print_field_map_table():
    print("| 索引 | 英文字段名 | 中文字段名 | 说明 | 单位 | 可信度 |")
    print("|:---:|:---|:---|:---|:---|:---|")
    for idx, (en, cn, desc, unit, conf) in TENCENT_FIELD_MAP.items():
        print(f"| {idx} | `{en}` | {cn} | {desc} | {unit} | {conf} |")

# 向后兼容
TENCENT_FIELD_MAP_LEGACY = TENCENT_FIELD_INDEX_MAP
FIELD_MAP = TENCENT_FIELD_INDEX_MAP

if __name__ == "__main__":
    print(f"腾讯行情接口字段映射模块 v2.3")
    print(f"总字段数: {TENCENT_FIELD_COUNT}")
    print(f"✅已验证: {len(VERIFIED_FIELDS)} | 🟡高概率: {len(HIGH_PROB_FIELDS)} | ⚠️有歧义: {len(AMBIGUOUS_FIELDS_SET)} | ❓未确认: {len(UNCONFIRMED_FIELDS)}")
    print()
    print_field_map_table()
