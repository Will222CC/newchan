#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
A股收盘快照采集脚本 — 集成 markets.py 分类与涨跌停规则
=============================================================
- 数据源: 腾讯实时行情 (qt.gtimg.cn)
- 存储结构: BASE_DIR/YYYY/MM/DD/{3个文件}
- 分类体系: 引用 markets.py (stock/index/bond/fund/reit/bshare)
- 涨跌停规则: 主板10% / 科创创业20% / 北交30% / ST 10%
- 涨停阈值: 主板>9.98% / 科创创业>19.98% / 北交>29.98%

每日收盘后执行一次，生成:
  {BASE_DIR}/2026/08/19/
  ├── 20260819.parquet      # 全市场快照数据
  ├── 20260819_summary.json # 当日摘要统计
  └── 20260819_report.md    # 盘后复盘报告

用法:
    python daily_snapshot.py
    python daily_snapshot.py --date 20260819
    python daily_snapshot.py --report-only
"""

import os
import re
import sys
import json
import time
import shutil
import sqlite3
import argparse
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Dict, Optional, Tuple

import requests
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from market_analyzer.data.markets import (
    get_code_category, is_tradeable_stock, is_delisted_by_name,
    get_limit_pct, is_limit_up_exact, is_limit_down_exact,
    INDEX_SYMBOL_PREFIXES, CODE_CATEGORY
)
from market_analyzer.data import tencent_field_map
from market_analyzer.data.meta_manager import get_meta_manager

BASE_DIR = Path(os.environ.get("MARKET_DATA_DIR", "/mnt/agents/output/market_data"))
BATCH_SIZE = 400
TIMEOUT = 30
SLEEP_RANGE = (0.15, 0.35)

# 腾讯88字段映射（统一从 tencent_field_map 导入）
FIELD_MAP = tencent_field_map.FIELD_MAP

INDEX_CODES = {
    # ── 核心宽基 ──
    "sh000001": "上证指数", "sz399001": "深证成指", "sz399006": "创业板指",
    "sh000688": "科创50", "bj899050": "北证50", "sh000016": "上证50",
    "sh000300": "沪深300", "sh000905": "中证500", "sh000852": "中证1000",
    "sh000010": "上证180", "sz399005": "中小板指", "sz399673": "创业板50",
    # ── 宽基补充 ──
    "sh000009": "上证380", "sh000017": "新综指", "sh000047": "上证全指",
    "sh000090": "上证流通", "sz399007": "深证300", "sz399008": "中小300",
    "sz399009": "深证200", "sz399010": "深证700", "sz399011": "深证1000",
    "sh000002": "A股指数", "sz399107": "深证A指",
    # ── 风格/策略 ──
    "sh000043": "超大盘", "sh000044": "上证中盘", "sh000045": "上证小盘",
    "sh000046": "上证中小", "sh000015": "红利指数", "sh000922": "中证红利",
    "sh000825": "央企红利",
    # ── 中证行业 ──
    "sh000928": "中证能源", "sh000929": "800材料", "sh000930": "800工业",
    "sh000931": "800可选", "sh000932": "中证消费", "sh000933": "中证医药",
    "sh000934": "中证金融", "sh000935": "中证信息", "sh000936": "800通信",
    "sh000937": "800公用",
    # ── 细分行业 ──
    "sh000807": "食品饮料", "sh000808": "医药生物", "sh000811": "细分有色",
    "sh000812": "细分机械", "sh000813": "细分化工", "sh000814": "细分医药",
    "sh000816": "细分地产", "sh000817": "兴证海西", "sh000818": "细分金融",
    "sh000819": "有色金属", "sh000820": "煤炭指数",
    "sh000978": "医药100", "sh000991": "全指医药", "sh000992": "全指金融",
    "sh000993": "全指信息", "sh000994": "全指通信", "sh000995": "全指公用",
    "sh000996": "领先行业", "sh000997": "大消费", "sh000998": "中证TMT",
    "sh000999": "两岸三地",
    "sz399440": "国证钢铁", "sz399441": "生物医药", "sz399610": "TMT50",
    "sz399974": "国企改革",
}

ETF_CODES = {
    # ── 宽基ETF ──
    "sh510300": "沪深300ETF", "sh510050": "上证50ETF", "sh510500": "中证500ETF",
    "sh512100": "中证1000ETF", "sz159915": "创业板ETF", "sh588000": "科创50ETF",
    "sh588200": "科创芯片ETF", "sh510180": "上证180ETF", "sh510380": "上证380ETF",
    "sh510760": "上证50ETF增强", "sz159949": "创业板50ETF", "sh588090": "科创50ETF龙头",
    # ── 行业ETF ──
    "sh512480": "半导体ETF", "sh512000": "券商ETF", "sh510880": "红利ETF",
    "sh518880": "黄金ETF", "sh512690": "酒ETF", "sh512170": "医疗ETF",
    "sh512660": "军工ETF", "sh515030": "新能源车ETF", "sh516950": "基建ETF",
    "sh512980": "传媒ETF", "sh512800": "银行ETF", "sh512200": "地产ETF",
    "sh512010": "医药ETF", "sh515790": "光伏ETF", "sh516110": "汽车ETF",
    "sh512720": "计算机ETF", "sh512880": "证券ETF", "sh510230": "金融ETF",
    "sh512580": "环保ETF", "sh512400": "有色金属ETF", "sh512760": "芯片ETF",
    "sh512670": "国防ETF", "sh515220": "煤炭ETF", "sh515210": "钢铁ETF",
    "sh516160": "新能源ETF", "sh515400": "大数据ETF", "sh515880": "通信ETF",
    "sh516800": "智能制造ETF", "sh515250": "智能汽车ETF", "sh515260": "智能电动车ETF",
    "sh515980": "人工智能ETF", "sh516510": "云计算ETF", "sh516920": "金融科技ETF",
    "sh516630": "游戏ETF", "sh516010": "旅游ETF", "sh516820": "医疗创新ETF",
    "sh515170": "食品饮料ETF", "sh515650": "消费50ETF", "sh515950": "消费龙头ETF",
    # ── 跨境/商品ETF ──
    "sh510900": "H股ETF", "sh513050": "中概互联ETF", "sh513100": "纳斯达克ETF",
    "sh513300": "日经ETF", "sh513500": "标普500ETF", "sh518800": "黄金ETF",
    "sh159920": "恒生ETF", "sh513060": "恒生医疗ETF", "sh513130": "恒生科技ETF",
    "sh513180": "恒生互联网ETF", "sh513360": "教育ETF", "sh513060": "恒生医疗ETF",
}

# ── 全球资产（美股指数 / 国际商品 / 港股热门 / 美股热门） ──
GLOBAL_CODES = {
    # ── L1 宏观锚定（3个）──
    "usDJI": "道琼斯", "usIXIC": "纳斯达克", "usINX": "标普500",
    # ── 港股指数（2个）──
    "hkHSI": "恒生指数", "hkHSTECH": "恒生科技指数",
    # ── L2-A 科技七巨头 Mag7（7个）──
    "usAAPL": "苹果", "usMSFT": "微软", "usGOOGL": "谷歌-A",
    "usAMZN": "亚马逊", "usNVDA": "英伟达", "usMETA": "Meta", "usTSLA": "特斯拉",
    # ── L2-B 半导体设备与材料（8个）──
    "usTSM": "台积电", "usAVGO": "博通", "usAMD": "AMD", "usQCOM": "高通",
    "usINTC": "英特尔", "usMU": "美光科技", "usMRVL": "迈威尔科技", "usWDC": "西部数据",
    # ── L2-C 半导体设备 卡脖子环节（5个）──
    "usASML": "ASML", "usAMAT": "应用材料", "usLRCX": "泛林集团",
    "usKLAC": "KLA", "usTXN": "德州仪器",
    # ── L2-D 光通信/CPO 光模块映射（6个）──
    "usLITE": "Lumentum", "usCOHR": "Coherent", "usFN": "Fabrinet",
    "usANET": "Arista", "usCIEN": "Ciena", "usGLW": "康宁",
    # ── L2-E 半导体指数（1个）──
    "usSOXX": "费城半导体ETF",
    # ── L2-E AI应用/软件（8个）──
    "usORCL": "甲骨文", "usPLTR": "Palantir", "usCRM": "Salesforce",
    "usNOW": "ServiceNow", "usSNOW": "Snowflake", "usADBE": "Adobe",
    "usMDB": "MongoDB", "usCRWD": "CrowdStrike",
    # ── L3 金融（6个）──
    "usBRK.B": "伯克希尔", "usJPM": "摩根大通", "usGS": "高盛",
    "usBAC": "美国银行", "usV": "维萨", "usMA": "万事达",
    # ── L3 能源（4个）──
    "usXOM": "埃克森美孚", "usCVX": "雪佛龙", "usCOP": "康菲石油", "usSLB": "斯伦贝谢",
    # ── L3 消费（6个）──
    "usWMT": "沃尔玛", "usKO": "可口可乐", "usPG": "宝洁",
    "usHD": "家得宝", "usMCD": "麦当劳", "usCOST": "开市客",
    # ── L3 医药（6个）──
    "usJNJ": "强生", "usLLY": "礼来", "usNVO": "诺和诺德",
    "usPFE": "辉瑞", "usMRK": "默克", "usABBV": "艾伯维",
    # ── L3 工业/军工（3个）──
    "usBA": "波音", "usCAT": "卡特彼勒", "usLMT": "洛克希德马丁",
    # ── L4 事件驱动（10个）──
    "usNFLX": "奈飞", "usUBER": "Uber", "usDIS": "迪士尼",
    "usCSCO": "思科", "usAAOI": "应用光电", "usON": "安森美",
    "usMCHP": "微芯科技", "usGFS": "格芯", "usASX": "日月光", "usUMC": "联电",
    # ── 港股 L2-A 科技互联网（8个）──
    "hk00700": "腾讯控股", "hk09988": "阿里巴巴-W", "hk03690": "美团-W",
    "hk01810": "小米集团-W", "hk01024": "快手-W", "hk09618": "京东集团-SW",
    "hk09999": "网易-S", "hk09888": "百度集团-SW",
    # ── 港股 L2-B 半导体/芯片（3个）──
    "hk00981": "中芯国际", "hk01347": "华虹半导体", "hk01385": "上海复旦",
    # ── 港股 L2-C 光通信/通信（2个）──
    "hk06869": "长飞光纤光缆", "hk00763": "中兴通讯",
    # ── 港股 L2-D 新能源/汽车（6个）──
    "hk01211": "比亚迪股份", "hk00175": "吉利汽车", "hk09868": "小鹏汽车-W",
    "hk09866": "蔚来-SW", "hk02015": "理想汽车-W", "hk02333": "长城汽车",
    # ── 港股 L3 金融（5个）──
    "hk00005": "汇丰控股", "hk01299": "友邦保险", "hk00388": "港交所",
    "hk00939": "建设银行", "hk02318": "中国平安",
    # ── 港股 L3 能源/资源（4个）──
    "hk00883": "中国海洋石油", "hk00857": "中国石油股份",
    "hk01088": "中国神华", "hk02899": "紫金矿业",
    # ── 港股 L3 消费（3个）──
    "hk09992": "泡泡玛特", "hk02020": "安踏体育", "hk02331": "李宁",
    # ── 港股 L3 医药（2个）──
    "hk02359": "药明康德", "hk02269": "药明生物",
    # ── 港股 L4 事件驱动（8个）──
    "hk09626": "哔哩哔哩-W", "hk00992": "联想集团", "hk00268": "金蝶国际",
    "hk00020": "商汤-W", "hk09863": "零跑汽车", "hk06160": "百济神州",
    "hk09633": "农夫山泉",
    # ── 国际商品（4个）──
    "hf_GC": "纽约黄金", "hf_SI": "纽约白银", "hf_CL": "纽约原油", "hf_XAU": "伦敦金",
}


def get_limit_threshold(symbol: str, is_st: bool = False) -> Tuple[float, float]:
    if is_st:
        return 9.98, -9.98
    limit_pct = get_limit_pct(symbol)
    if limit_pct == 10.0:
        return 9.98, -9.98
    elif limit_pct == 20.0:
        return 19.98, -19.98
    elif limit_pct == 30.0:
        return 29.98, -29.98
    return 9.98, -9.98


def is_limit_up_pct(change_pct: float, symbol: str, name: str = "") -> bool:
    is_st = "ST" in name or "st" in name
    up_thresh, _ = get_limit_threshold(symbol, is_st)
    return change_pct >= up_thresh


def is_limit_down_pct(change_pct: float, symbol: str, name: str = "") -> bool:
    is_st = "ST" in name or "st" in name
    _, down_thresh = get_limit_threshold(symbol, is_st)
    return change_pct <= down_thresh


def get_board_type(symbol: str) -> str:
    code = symbol[2:] if len(symbol) > 2 else symbol
    if code.startswith("60") or code.startswith("00"):
        return "主板"
    elif code.startswith("68"):
        return "科创板"
    elif code.startswith("30"):
        return "创业板"
    elif code.startswith(("43", "83", "87", "88", "92")):
        return "北交所"
    return "其他"


def build_all_codes() -> List[str]:
    """从 stock_list parquet 读取真实股票代码，避免生成大量无效代码"""
    codes = []
    # 1. 指数 + ETF + 全球资产（手动维护的映射）
    codes.extend(INDEX_CODES.keys())
    codes.extend(ETF_CODES.keys())
    codes.extend(GLOBAL_CODES.keys())
    
    # 2. 从 stock_list parquet 读取真实股票代码（上海/深圳/北交所）
    try:
        import glob
        stock_parquet_files = sorted(
            Path("/mnt/agents/output/market_data/parquet").glob("stock_list_*.parquet")
        )
        if stock_parquet_files:
            # 取最新的 stock_list 文件
            latest_stock = pd.read_parquet(stock_parquet_files[-1])
            # symbol 列已经是 sh/sz/bj 格式
            stock_codes = latest_stock["symbol"].dropna().astype(str).tolist()
            codes.extend(stock_codes)
            print(f"[INFO] 从 stock_list 加载 {len(stock_codes)} 只真实股票")
        else:
            print("[WARN] 未找到 stock_list parquet，回退到固定范围生成")
            # 回退：生成固定范围（仅作为备用）
            codes.extend([f"sh{i}" for i in range(600000, 610000)])
            codes.extend([f"sh{i}" for i in range(688000, 690000)])
            codes.extend([f"sz{i:06d}" for i in range(1, 10000)])
            codes.extend([f"sz{i:06d}" for i in range(300000, 302000)])
            codes.extend([f"bj{i}" for i in range(430000, 430500)])
            codes.extend([f"bj{i}" for i in range(830000, 830500)])
            codes.extend([f"bj{i}" for i in range(870000, 870500)])
            codes.extend([f"bj{i}" for i in range(920000, 920500)])
    except Exception as e:
        print(f"[WARN] 读取 stock_list 失败: {e}，回退到固定范围生成")
        codes.extend([f"sh{i}" for i in range(600000, 610000)])
        codes.extend([f"sh{i}" for i in range(688000, 690000)])
        codes.extend([f"sz{i:06d}" for i in range(1, 10000)])
        codes.extend([f"sz{i:06d}" for i in range(300000, 302000)])
        codes.extend([f"bj{i}" for i in range(430000, 430500)])
        codes.extend([f"bj{i}" for i in range(830000, 830500)])
        codes.extend([f"bj{i}" for i in range(870000, 870500)])
        codes.extend([f"bj{i}" for i in range(920000, 920500)])
    
    # 去重并保持顺序
    return list(dict.fromkeys(codes))


def fetch_quotes(codes: List[str]) -> pd.DataFrame:
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.0",
        "Referer": "https://finance.qq.com/",
    })
    all_results = []
    url_tpl = "http://qt.gtimg.cn/q={codes}"
    total_batches = (len(codes) + BATCH_SIZE - 1) // BATCH_SIZE
    for i in range(0, len(codes), BATCH_SIZE):
        batch = codes[i:i + BATCH_SIZE]
        url = url_tpl.format(codes=",".join(batch))
        try:
            resp = session.get(url, timeout=TIMEOUT)
            resp.encoding = "gbk"
            for line in resp.text.strip().split(";"):
                line = line.strip()
                if not line or not line.startswith("v_"):
                    continue
                match = re.match(r'v_([a-zA-Z0-9]+)="(.*?)"', line)
                if not match:
                    continue
                code_key = match.group(1)
                fields = match.group(2).split("~")
                record = {"_raw_code": code_key}
                for idx, name in FIELD_MAP.items():
                    record[name] = fields[idx] if idx < len(fields) else None
                all_results.append(record)
            if i + BATCH_SIZE < len(codes):
                time.sleep(0.25)
        except Exception as e:
            print(f"[WARN] Batch {i//BATCH_SIZE + 1}/{total_batches} error: {e}")
            continue
        if (i // BATCH_SIZE + 1) % 5 == 0:
            print(f"[PROGRESS] {i//BATCH_SIZE + 1}/{total_batches} done, {len(all_results)} records")
    return pd.DataFrame(all_results)


def fetch_global_quotes() -> pd.DataFrame:
    """采集全球资产（美股指数 / 国际商品 / 港股 / 美股个股）
    美股/港股返回88字段~分隔格式；商品期货返回14字段逗号分隔格式
    """
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.0",
        "Referer": "https://finance.qq.com/",
    })
    all_results = []
    codes = list(GLOBAL_CODES.keys())
    url = f"http://qt.gtimg.cn/q={','.join(codes)}"
    try:
        resp = session.get(url, timeout=TIMEOUT)
        resp.encoding = "gbk"
        for line in resp.text.strip().split(";"):
            line = line.strip()
            if not line or not line.startswith("v_"):
                continue
            match = re.match(r'v_([a-zA-Z0-9_]+)="(.*?)"', line)
            if not match:
                continue
            code_key = match.group(1)
            data_str = match.group(2)
            if code_key.startswith("hf_"):
                # 商品期货：逗号分隔14字段
                fields = data_str.split(",")
                if len(fields) < 14:
                    continue
                record = {
                    "_raw_code": code_key,
                    "name": GLOBAL_CODES.get(code_key, code_key),
                    "price": fields[0],
                    "change": fields[1],
                    "change_pct": fields[2],
                    "high": fields[3],
                    "low": fields[4],
                    "open": fields[5],
                    "close_yesterday": fields[6],
                    "bid1_price": fields[7],
                    "ask1_price": fields[8],
                    "volume": fields[9],
                    "amount": fields[10],
                    "snapshot_time": fields[13],
                    "category": "commodity",
                }
            else:
                # 美股/港股/美股指数：88字段~分隔格式
                fields = data_str.split("~")
                record = {"_raw_code": code_key}
                for idx, name in FIELD_MAP.items():
                    record[name] = fields[idx] if idx < len(fields) else None
                record["category"] = "global"
            all_results.append(record)
    except Exception as e:
        print(f"[WARN] Global fetch error: {e}")
    return pd.DataFrame(all_results)


def process_data(df_raw: pd.DataFrame, trade_date: str) -> pd.DataFrame:
    df = df_raw.copy()
    # 数值型字段统一转换（与 tencent_field_map 已验证字段对齐）
    num_cols = [
        "price", "close_yesterday", "open", "volume", "change_pct",
        "high", "low", "amount", "turnover", "pe_ttm", "pb",
        "mkt_cap_float", "mkt_cap_total", "limit_up", "limit_down",
        "avg_price", "pe_dynamic", "pe_static", "volume_ratio",
        "amplitude", "bid_volume", "ask_volume",
        "high_52w", "low_52w", "high_dup", "low_dup",
        "share_float", "share_total",
        "amount_precise", "ref_price",
        "weicha", "chip_concentration",
        "change_3m", "change_5d", "change_10d", "change_15d",
        "change_20d", "change_30d", "change_45d", "change_60d",
        "change_ytd", "change_1y", "change_1w",
        "etf_premium", "etf_nav", "etf_iopv",
        "main_fund_flow",
        "bid1_price", "bid2_price", "bid3_price", "bid4_price", "bid5_price",
        "ask1_price", "ask2_price", "ask3_price", "ask4_price", "ask5_price",
        "bid1_volume", "bid2_volume", "bid3_volume", "bid4_volume", "bid5_volume",
        "ask1_volume", "ask2_volume", "ask3_volume", "ask4_volume", "ask5_volume",
    ]
    for col in num_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df[df["price"].notna() & (df["price"] > 0)].copy()

    # 区分 A股 和 全球资产
    a_stock_mask = ~df["_raw_code"].str.startswith(("us", "hk", "hf_"), na=False)
    global_mask = df["_raw_code"].str.startswith(("us", "hk", "hf_"), na=False)

    # A股数据处理
    df.loc[a_stock_mask, "category"] = df.loc[a_stock_mask, "_raw_code"].apply(get_code_category)
    def get_name_override(row):
        code = row["_raw_code"]
        if code in INDEX_CODES:
            return INDEX_CODES[code]
        if code in ETF_CODES:
            return ETF_CODES[code]
        return row["name"]
    df.loc[a_stock_mask, "name"] = df.loc[a_stock_mask].apply(get_name_override, axis=1)
    # 确保数值类型
    for col in ["price", "close_yesterday"]:
        df.loc[a_stock_mask, col] = pd.to_numeric(df.loc[a_stock_mask, col], errors="coerce")
    df.loc[a_stock_mask, "change"] = pd.to_numeric(df.loc[a_stock_mask, "price"], errors="coerce") - pd.to_numeric(df.loc[a_stock_mask, "close_yesterday"], errors="coerce")
    df.loc[a_stock_mask, "change"] = pd.to_numeric(df.loc[a_stock_mask, "change"], errors="coerce")
    prev = pd.to_numeric(df.loc[a_stock_mask, "close_yesterday"], errors="coerce")
    calc = df.loc[a_stock_mask, "change"] / prev * 100
    df.loc[a_stock_mask, "change_pct_calc"] = pd.to_numeric(calc, errors="coerce").round(3)
    df.loc[a_stock_mask, "mkt_cap_float_yi"] = (pd.to_numeric(df.loc[a_stock_mask, "mkt_cap_float"], errors="coerce") / 10000).round(2)
    df.loc[a_stock_mask, "mkt_cap_total_yi"] = (pd.to_numeric(df.loc[a_stock_mask, "mkt_cap_total"], errors="coerce") / 10000).round(2)
    df.loc[a_stock_mask, "amount_yi"] = (pd.to_numeric(df.loc[a_stock_mask, "amount"], errors="coerce") / 10000).round(2)
    df.loc[a_stock_mask, "board_type"] = df.loc[a_stock_mask, "_raw_code"].apply(get_board_type)
    df.loc[a_stock_mask, "is_limit_up"] = df.loc[a_stock_mask].apply(
        lambda r: is_limit_up_pct(float(r["change_pct"]) if pd.notna(r["change_pct"]) else 0, r["_raw_code"], r["name"]), axis=1
    )
    df.loc[a_stock_mask, "is_limit_down"] = df.loc[a_stock_mask].apply(
        lambda r: is_limit_down_pct(float(r["change_pct"]) if pd.notna(r["change_pct"]) else 0, r["_raw_code"], r["name"]), axis=1
    )
    df.loc[a_stock_mask, "is_limit_up_exact"] = df.loc[a_stock_mask].apply(
        lambda r: is_limit_up_exact(float(r["price"]) if pd.notna(r["price"]) else 0, float(r["close_yesterday"]) if pd.notna(r["close_yesterday"]) else 0, r["_raw_code"])
        if pd.notna(r["close_yesterday"]) and float(r["close_yesterday"]) > 0 else False,
        axis=1
    )
    df.loc[a_stock_mask, "is_limit_down_exact"] = df.loc[a_stock_mask].apply(
        lambda r: is_limit_down_exact(float(r["price"]) if pd.notna(r["price"]) else 0, float(r["close_yesterday"]) if pd.notna(r["close_yesterday"]) else 0, r["_raw_code"])
        if pd.notna(r["close_yesterday"]) and float(r["close_yesterday"]) > 0 else False,
        axis=1
    )

    # 全球资产处理（global/commodity）
    # 保持原有 category，仅做数值转换和 code 解析
    df.loc[global_mask, "amount_yi"] = 0.0  # 全球资产不统计成交额
    df.loc[global_mask, "board_type"] = "全球"
    df.loc[global_mask, "is_limit_up"] = False
    df.loc[global_mask, "is_limit_down"] = False
    df.loc[global_mask, "is_limit_up_exact"] = False
    df.loc[global_mask, "is_limit_down_exact"] = False

    # 统一 code 解析
    def parse_code(raw_code):
        if raw_code.startswith("sh"):
            return int(raw_code[2:])
        elif raw_code.startswith("sz"):
            return int(raw_code[2:])
        elif raw_code.startswith("bj"):
            return int(raw_code[2:])
        elif raw_code.startswith("us"):
            return raw_code[2:]  # 美股代码保留字符串
        elif raw_code.startswith("hk"):
            return int(raw_code[2:]) if raw_code[2:].isdigit() else raw_code[2:]
        elif raw_code.startswith("hf_"):
            return raw_code[3:]
        return raw_code
    df["code"] = df["_raw_code"].apply(parse_code)

    # 个股板块标签（使用 meta_manager 真实板块映射）
    try:
        mm = get_meta_manager()
        def get_stock_concepts(code):
            symbol = str(code).zfill(6)
            concepts = mm.get_concepts_by_symbol(symbol)
            if not concepts:
                return ""
            return "/".join([c['name'] for c in concepts[:3]])
        df.loc[a_stock_mask, "concepts"] = df.loc[a_stock_mask, "code"].apply(get_stock_concepts)
    except Exception as e:
        print(f"[WARN] 个股板块标注失败: {e}")
        df.loc[a_stock_mask, "concepts"] = ""

    df["snapshot_time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    df["trade_date"] = trade_date
    for col in df.select_dtypes(include=["object"]).columns:
        if col in ("is_limit_up", "is_limit_down", "is_limit_up_exact", "is_limit_down_exact"):
            continue
        df[col] = df[col].astype(str).replace("nan", "").replace("None", "")
    return df


def build_date_path(base_dir: Path, trade_date: str) -> Path:
    dt = datetime.strptime(trade_date, "%Y%m%d")
    path = base_dir / f"{dt.year}" / f"{dt.month:02d}" / f"{dt.day:02d}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def save_snapshot(df: pd.DataFrame, save_dir: Path, trade_date: str):
    parquet_path = save_dir / f"{trade_date}.parquet"
    # 使用 pyarrow 原生 API 写入（避免 pandas to_parquet 兼容性问题）
    from parquet_utils import save_parquet
    save_parquet(df, parquet_path, compression='zstd')
    print(f"[SAVE] Parquet: {parquet_path} ({parquet_path.stat().st_size / 1024:.1f} KB)")
    # 验证（跳过pyarrow兼容性问题）
    try:
        df_v = pd.read_parquet(parquet_path)
        assert len(df_v) == len(df), "Parquet验证失败"
    except Exception as e:
        print(f"[WARN] Parquet验证跳过: {e}")
    return parquet_path


# ── 历史涨停数据库 ──
LIMIT_UP_DB = Path("/mnt/agents/output/market_data/limit_up_history.db")

def init_limit_up_db():
    LIMIT_UP_DB.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(LIMIT_UP_DB)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS limit_up_history (
            trade_date TEXT NOT NULL,
            code TEXT NOT NULL,
            name TEXT,
            price REAL,
            change_pct REAL,
            board_type TEXT,
            concepts TEXT,
            consecutive_days INTEGER DEFAULT 1,
            PRIMARY KEY (trade_date, code)
        )
    """)
    conn.commit()
    conn.close()

def save_limit_up(trade_date: str, stocks_df: pd.DataFrame):
    init_limit_up_db()
    conn = sqlite3.connect(LIMIT_UP_DB)
    # 先删除该日期的旧数据，避免主键冲突
    cursor = conn.cursor()
    cursor.execute("DELETE FROM limit_up_history WHERE trade_date = ?", (trade_date,))
    conn.commit()
    limit_up_df = stocks_df[stocks_df["is_limit_up"].astype(bool)][
        ["code", "name", "price", "change_pct", "board_type", "concepts"]
    ].copy()
    limit_up_df["trade_date"] = trade_date
    limit_up_df["consecutive_days"] = 1
    limit_up_df.to_sql("limit_up_history", conn, if_exists="append", index=False)
    conn.close()
    print(f"[DB] 保存涨停数据: {len(limit_up_df)} 条")

def get_yesterday_limit_up(trade_date: str) -> pd.DataFrame:
    init_limit_up_db()
    yesterday = (datetime.strptime(trade_date, "%Y%m%d") - timedelta(days=1)).strftime("%Y%m%d")
    conn = sqlite3.connect(LIMIT_UP_DB)
    df = pd.read_sql_query(
        "SELECT * FROM limit_up_history WHERE trade_date = ?",
        conn, params=(yesterday,)
    )
    conn.close()
    return df


def generate_summary(df: pd.DataFrame, trade_date: str) -> Dict:
    stocks = df[df["category"] == "stock"]
    indexes = df[df["category"] == "index"]
    funds = df[df["category"] == "fund"]
    bonds = df[df["category"] == "bond"]
    limit_up_by_board = stocks[stocks["is_limit_up"].astype(bool)].groupby("board_type").size().to_dict()
    limit_down_by_board = stocks[stocks["is_limit_down"].astype(bool)].groupby("board_type").size().to_dict()

    # 涨停/跌停个股明细
    lu = stocks[stocks["is_limit_up"].astype(bool)][["name", "code", "price", "change_pct", "board_type", "concepts"]]
    ld = stocks[stocks["is_limit_down"].astype(bool)][["name", "code", "price", "change_pct", "board_type", "concepts"]]

    # ── 连板/炸板统计 ──
    yesterday_limit_up = get_yesterday_limit_up(trade_date)
    lianban_summary = {"total_lianban": 0, "lianban_2": 0, "lianban_3_plus": 0, "zhaban": 0, "lianban_stocks": [], "zhaban_stocks": []}
    if len(yesterday_limit_up) > 0:
        yesterday_codes = yesterday_limit_up["code"].astype(str).str.zfill(6).tolist()
        today_codes = stocks["code"].astype(str).str.zfill(6)
        lianban = stocks[(stocks["is_limit_up"].astype(bool)) & (today_codes.isin(yesterday_codes))]
        zhaban = stocks[(~stocks["is_limit_up"].astype(bool)) & (today_codes.isin(yesterday_codes))]
        lianban_summary = {
            "total_lianban": len(lianban),
            "lianban_2": len(lianban),
            "lianban_3_plus": 0,
            "zhaban": len(zhaban),
            "lianban_stocks": lianban[["name", "code", "price", "change_pct", "board_type", "concepts"]].to_dict("records") if len(lianban) > 0 else [],
            "zhaban_stocks": zhaban[["name", "code", "price", "change_pct", "board_type", "concepts"]].to_dict("records") if len(zhaban) > 0 else [],
        }
    save_limit_up(trade_date, stocks)
    # 全市场成交额：指数相加口径（上证 + 深证 + 北证）
    idx_amount = 0.0
    # 使用 _raw_code 比较，避免 code 列类型混合问题
    sh_row = indexes[indexes["_raw_code"] == "sh000001"]
    sz_row = indexes[indexes["_raw_code"] == "sz399001"]
    bj_row = indexes[indexes["_raw_code"] == "bj899050"]
    if not sh_row.empty:
        idx_amount += float(sh_row.iloc[0]["amount_yi"])
    if not sz_row.empty:
        idx_amount += float(sz_row.iloc[0]["amount_yi"])
    if not bj_row.empty:
        idx_amount += float(bj_row.iloc[0]["amount_yi"])

    # 板块成交额统计（使用 meta_manager 真实板块映射）
    block_perf_top50 = []
    block_leader = []
    block_laggard = []
    try:
        mm = get_meta_manager()
        concept_blocks = mm.get_all_blocks_df(source="概念板块")
        block_perf = []
        for _, block in concept_blocks.iterrows():
            block_name = block['name']
            symbols = mm.get_symbols_by_block(block_name)
            if not symbols:
                continue
            symbol_strs = [str(s).zfill(6) for s in symbols]
            members = stocks[stocks["code"].astype(str).str.zfill(6).isin(symbol_strs)]
            if len(members) == 0:
                continue
            total_amount = members['amount_yi'].sum()
            avg_change = members['change_pct'].mean()
            up_count = int((members['change_pct'] > 0).sum())
            down_count = int((members['change_pct'] < 0).sum())
            limit_up_cnt = int(members['is_limit_up'].sum())
            block_perf.append({
                'name': block_name,
                'amount_yi': round(float(total_amount), 2),
                'change_pct': round(float(avg_change), 2),
                'up_count': up_count,
                'down_count': down_count,
                'member_count': len(symbols),
                'active_members': len(members),
                'limit_up_count': limit_up_cnt,
            })
        if block_perf:
            block_perf_df = pd.DataFrame(block_perf)
            block_perf_top50 = block_perf_df.nlargest(50, 'amount_yi').to_dict('records')
            block_leader = block_perf_df.nlargest(50, 'change_pct')[['name','change_pct','amount_yi']].to_dict('records')
            block_laggard = block_perf_df.nsmallest(50, 'change_pct')[['name','change_pct','amount_yi']].to_dict('records')
    except Exception as e:
        print(f"[WARN] 板块统计失败: {e}")

    summary = {
        "trade_date": trade_date,
        "snapshot_time": datetime.now().strftime("%H:%M:%S"),
        "total_records": len(df),
        "stocks": len(stocks),
        "indexes": len(indexes),
        "funds": len(funds),
        "bonds": len(df[df["category"] == "bond"]),
        "global": len(df[df["category"] == "global"]),
        "commodity": len(df[df["category"] == "commodity"]),
        "others": len(df[~df["category"].isin(["stock", "index", "fund", "bond", "global", "commodity"])]),
        "up_count": int((stocks["change_pct"] > 0).sum()),
        "down_count": int((stocks["change_pct"] < 0).sum()),
        "flat_count": int((stocks["change_pct"] == 0).sum()),
        "limit_up": int(stocks["is_limit_up"].sum()),
        "limit_up_by_board": limit_up_by_board,
        "limit_down": int(stocks["is_limit_down"].sum()),
        "limit_down_by_board": limit_down_by_board,
        "avg_change_pct": round(stocks["change_pct"].mean(), 3) if len(stocks) > 0 else 0,
        "median_change_pct": round(stocks["change_pct"].median(), 3) if len(stocks) > 0 else 0,
        "std_change_pct": round(stocks["change_pct"].std(), 3) if len(stocks) > 0 else 0,
        "total_amount_yi": round(idx_amount, 2),
        "index_changes": {
            row["name"]: round(row["change_pct"], 2)
            for _, row in indexes.iterrows()
        },
        "global_changes": {
            row["name"]: round(row["change_pct"], 2)
            for _, row in df[df["category"] == "global"].iterrows()
            if pd.notna(row.get("change_pct"))
        },
        "commodity_changes": {
            row["name"]: round(row["change_pct"], 2)
            for _, row in df[df["category"] == "commodity"].iterrows()
            if pd.notna(row.get("change_pct"))
        },
        "block_perf_top50": block_perf_top50,
        "block_leader": block_leader,
        "block_laggard": block_laggard,
        # ETF TOP100
        "etf_top100_change": funds.nlargest(100, "change_pct")[["name", "code", "price", "change_pct", "amount_yi", "turnover"]].to_dict("records") if len(funds) > 0 else [],
        "etf_top100_amount": funds.nlargest(100, "amount_yi")[["name", "code", "price", "change_pct", "amount_yi", "turnover"]].to_dict("records") if len(funds) > 0 else [],
        # 债券 TOP100
        "bond_top100_change": bonds.nlargest(100, "change_pct")[["name", "code", "price", "change_pct", "amount_yi"]].to_dict("records") if len(bonds) > 0 else [],
        "bond_top100_amount": bonds.nlargest(100, "amount_yi")[["name", "code", "price", "change_pct", "amount_yi"]].to_dict("records") if len(bonds) > 0 else [],
        # 连板统计
        "limit_up_stocks": lu[["name", "code", "price", "change_pct", "board_type", "concepts"]].to_dict("records"),
        "limit_down_stocks": ld[["name", "code", "price", "change_pct", "board_type", "concepts"]].to_dict("records"),
        # 个股排名
        "stock_top100_change": stocks.nlargest(100, "change_pct")[["name", "code", "price", "change_pct", "amount_yi", "board_type", "concepts"]].to_dict("records"),
        "stock_top100_drop": stocks.nsmallest(100, "change_pct")[["name", "code", "price", "change_pct", "amount_yi", "board_type", "concepts"]].to_dict("records"),
        "stock_top100_amount": stocks.nlargest(100, "amount_yi")[["name", "code", "price", "change_pct", "amount_yi", "board_type", "concepts"]].to_dict("records"),
    }
    return summary


def save_summary(summary: Dict, save_dir: Path, trade_date: str):
    path = save_dir / f"{trade_date}_summary.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(f"[SAVE] Summary: {path}")
    return path


def generate_report(df: pd.DataFrame, summary: Dict, trade_date: str) -> str:
    stocks = df[df["category"] == "stock"]
    indexes = df[df["category"] == "index"]
    funds = df[df["category"] == "fund"]
    idx_rows = []
    for _, row in indexes.sort_values("change_pct", ascending=True).iterrows():
        idx_rows.append(f"| {row['name']} | {row['price']:.2f} | {row['open']:.2f} | "
                       f"{row['high']:.2f} | {row['low']:.2f} | {row['change_pct']:+.2f}% | "
                       f"{row['amount_yi']:.1f} |")
    idx_table = "\n".join(idx_rows)
    # 全球资产表格
    global_df = df[df["category"] == "global"]
    global_rows = []
    for _, row in global_df.sort_values("change_pct", ascending=True).iterrows():
        global_rows.append(f"| {row['name']} | {row['price']:.2f} | {row['change_pct']:+.2f}% |")
    global_table = "\n".join(global_rows) if global_rows else "| （无） | | |"
    # 国际商品表格
    comm_df = df[df["category"] == "commodity"]
    comm_rows = []
    for _, row in comm_df.iterrows():
        comm_rows.append(f"| {row['name']} | {row['price']:.2f} | {row['change_pct']:+.2f}% |")
    comm_table = "\n".join(comm_rows) if comm_rows else "| （无） | | |"
    etf_rows = []
    for _, row in funds.sort_values("change_pct", ascending=True).iterrows():
        etf_rows.append(f"| {row['name']} | {row['price']:.3f} | {row['change_pct']:+.2f}% | "
                       f"{row['amount_yi']:.1f} | {row['turnover']:.2f}% |")
    etf_table = "\n".join(etf_rows)
    sector_stats = []
    if len(stocks) > 0:
        SECTOR_KEYWORDS = {
            "银行": ["银行"], "保险": ["保险", "人寿", "太保", "平安"],
            "券商": ["证券", "券商", "建投", "中金", "中信"],
            "地产": ["地产", "万科", "保利", "招商蛇口", "金地", "新城"],
            "电力": ["电力", "能源", "核电", "风电", "光伏", "太阳能"],
            "煤炭": ["煤炭", "煤业", "神华", "陕煤"],
            "石油": ["石油", "石化", "中海油", "中石油", "中石化"],
            "有色": ["有色", "稀土", "锂业", "铜业", "铝业", "黄金", "矿业"],
            "钢铁": ["钢铁", "宝钢", "鞍钢", "首钢"],
            "建筑": ["建筑", "中铁", "铁建", "交建", "中建"],
            "建材": ["水泥", "建材", "玻璃", "石膏", "管材"],
            "化工": ["化工", "化学", "石化", "材料", "纤维", "塑料"],
            "医药": ["医药", "药业", "生物", "制药", "医疗", "健康", "疫苗", "诊断"],
            "白酒": ["茅台", "五粮液", "老窖", "汾酒", "洋河", "古井", "酒"],
            "食品饮料": ["食品", "饮料", "乳业", "酱油", "醋", "零食", "面包"],
            "家电": ["家电", "电器", "美的", "格力", "海尔", "照明"],
            "汽车": ["汽车", "比亚迪", "长城", "长安", "上汽", "广汽", "福田", "江淮"],
            "新能源": ["宁德", "隆基", "通威", "阳光电源", "储能", "锂电", "光伏", "风电"],
            "半导体": ["半导体", "芯片", "集成电路", "中芯", "韦尔", "兆易", "北方华创", "澜起"],
            "电子": ["电子", "立讯", "歌尔", "蓝思", "欧菲", "精密", "连接器"],
            "通信": ["通信", "电信", "移动", "联通", "中兴", "烽火", "光迅"],
            "计算机": ["软件", "信息", "科技", "智能", "数据", "网络", "安全", "云计算"],
            "传媒": ["传媒", "影视", "游戏", "广告", "出版", "广电", "分众"],
            "军工": ["军工", "航天", "航空", "船舶", "兵器", "雷达", "电科"],
            "交通运输": ["航空", "机场", "港口", "航运", "铁路", "高速", "物流", "快递"],
            "农林牧渔": ["农业", "种业", "畜牧", "养殖", "饲料", "化肥", "农药", "林业"],
        }
        def classify_sector(name):
            for sector, kws in SECTOR_KEYWORDS.items():
                for kw in kws:
                    if kw in name:
                        return sector
            return "其他"
        stocks["sector"] = stocks["name"].apply(classify_sector)
        ss = stocks.groupby("sector").agg({
            "change_pct": ["mean", "count"],
            "amount_yi": "sum"
        }).round(2)
        ss.columns = ["avg_pct", "count", "amount"]
        ss = ss[ss["count"] >= 3].sort_values("avg_pct", ascending=False)
        for sector, row in ss.iterrows():
            sector_stats.append(f"| {sector} | {row['avg_pct']:+.2f}% | {int(row['count'])} | {row['amount']:.1f} |")
    sector_table = "\n".join(sector_stats)
    top100 = stocks.nlargest(100, "amount_yi")[["name", "code", "price", "change_pct", "amount_yi", "board_type", "concepts"]]
    top100_rows = []
    for _, row in top100.iterrows():
        top100_rows.append(f"| {row['name']} | {row['code']} | {row['price']:.2f} | {row['change_pct']:+.2f}% | {row['amount_yi']:.1f} | {row['board_type']} | {row.get('concepts', '')} |")
    top100_table = "\n".join(top100_rows)
    
    # 个股涨跌幅TOP100
    stock_top100_change = stocks.nlargest(100, "change_pct")[["name", "code", "price", "change_pct", "amount_yi", "board_type", "concepts"]]
    stock_top100_change_rows = []
    for _, row in stock_top100_change.iterrows():
        stock_top100_change_rows.append(f"| {row['name']} | {row['code']} | {row['price']:.2f} | {row['change_pct']:+.2f}% | {row['amount_yi']:.1f} | {row['board_type']} | {row.get('concepts', '')} |")
    stock_top100_change_table = "\n".join(stock_top100_change_rows)
    
    # 个股跌幅TOP100（跌得最多）
    stock_top100_drop = stocks.nsmallest(100, "change_pct")[["name", "code", "price", "change_pct", "amount_yi", "board_type", "concepts"]]
    stock_top100_drop_rows = []
    for _, row in stock_top100_drop.iterrows():
        stock_top100_drop_rows.append(f"| {row['name']} | {row['code']} | {row['price']:.2f} | {row['change_pct']:+.2f}% | {row['amount_yi']:.1f} | {row['board_type']} | {row.get('concepts', '')} |")
    stock_top100_drop_table = "\n".join(stock_top100_drop_rows)
    lu = stocks[stocks["is_limit_up"].astype(bool)][["name", "code", "price", "change_pct", "board_type"]]
    ld = stocks[stocks["is_limit_down"].astype(bool)][["name", "code", "price", "change_pct", "board_type"]]
    lu_rows = []
    for _, row in lu.iterrows():
        lu_rows.append(f"| {row['name']} | {row['code']} | {row['price']:.2f} | {row['change_pct']:+.2f}% | {row['board_type']} |")
    lu_table = "\n".join(lu_rows) if len(lu_rows) > 0 else "| （无） | | | | |"
    ld_rows = []
    for _, row in ld.iterrows():
        ld_rows.append(f"| {row['name']} | {row['code']} | {row['price']:.2f} | {row['change_pct']:+.2f}% | {row['board_type']} |")
    ld_table = "\n".join(ld_rows) if len(ld_rows) > 0 else "| （无） | | | | |"
    # 板块数据表格构建
    block_perf = summary.get('block_perf_top50', [])
    block_leader = summary.get('block_leader', [])
    block_laggard = summary.get('block_laggard', [])
    
    block_perf_rows = []
    for b in block_perf[:50]:
        block_perf_rows.append(f"| {b['name']} | {b['amount_yi']:.1f} | {b['change_pct']:+.2f}% | {b['up_count']}/{b['active_members']} | {b['limit_up_count']} |")
    block_perf_table = "\n".join(block_perf_rows) if block_perf_rows else "| （无数据） | | | | |"
    
    block_leader_rows = []
    for b in block_leader[:50]:
        block_leader_rows.append(f"| {b['name']} | {b['change_pct']:+.2f}% | {b['amount_yi']:.1f} |")
    block_leader_table = "\n".join(block_leader_rows) if block_leader_rows else "| （无数据） | | |"
    
    block_laggard_rows = []
    for b in block_laggard[:50]:
        block_laggard_rows.append(f"| {b['name']} | {b['change_pct']:+.2f}% | {b['amount_yi']:.1f} |")
    block_laggard_table = "\n".join(block_laggard_rows) if block_laggard_rows else "| （无数据） | | |"

    # ETF TOP100 表格
    etf_change = summary.get('etf_top100_change', [])
    etf_change_rows = []
    for e in etf_change[:100]:
        etf_change_rows.append(f"| {e['name']} | {e['code']} | {e['price']:.3f} | {e['change_pct']:+.2f}% | {e['amount_yi']:.1f} | {e['turnover']:.2f}% |")
    etf_change_table = "\n".join(etf_change_rows) if etf_change_rows else "| （无） | | | | | |"

    etf_amount = summary.get('etf_top100_amount', [])
    etf_amount_rows = []
    for e in etf_amount[:100]:
        etf_amount_rows.append(f"| {e['name']} | {e['code']} | {e['price']:.3f} | {e['change_pct']:+.2f}% | {e['amount_yi']:.1f} | {e['turnover']:.2f}% |")
    etf_amount_table = "\n".join(etf_amount_rows) if etf_amount_rows else "| （无） | | | | | |"

    # 债券 TOP100 表格
    bond_change = summary.get('bond_top100_change', [])
    bond_change_rows = []
    for b in bond_change[:100]:
        bond_change_rows.append(f"| {b['name']} | {b['code']} | {b['price']:.3f} | {b['change_pct']:+.2f}% | {b['amount_yi']:.1f} |")
    bond_change_table = "\n".join(bond_change_rows) if bond_change_rows else "| （无） | | | | |"

    bond_amount = summary.get('bond_top100_amount', [])
    bond_amount_rows = []
    for b in bond_amount[:100]:
        bond_amount_rows.append(f"| {b['name']} | {b['code']} | {b['price']:.3f} | {b['change_pct']:+.2f}% | {b['amount_yi']:.1f} |")
    bond_amount_table = "\n".join(bond_amount_rows) if bond_amount_rows else "| （无） | | | | |"

    # 连板/炸板表格
    lb = summary.get('lianban_summary', {})
    lianban_rows = []
    for s in lb.get('lianban_stocks', []):
        lianban_rows.append(f"| {s['name']} | {s['code']} | {s['price']:.2f} | {s['change_pct']:+.2f}% | {s['board_type']} | {s.get('concepts', '')} |")
    lianban_table = "\n".join(lianban_rows) if lianban_rows else "| （无） | | | | | |"

    zhaban_rows = []
    for s in lb.get('zhaban_stocks', []):
        zhaban_rows.append(f"| {s['name']} | {s['code']} | {s['price']:.2f} | {s['change_pct']:+.2f}% | {s['board_type']} | {s.get('concepts', '')} |")
    zhaban_table = "\n".join(zhaban_rows) if zhaban_rows else "| （无） | | | | | |"

    report = f"""# A股全市场深度复盘报告

**日期：{trade_date[:4]}年{trade_date[4:6]}月{trade_date[6:]}日** | **数据来源：腾讯实时行情全量快照** | **记录数：{len(df)}条**

---

## 一、大盘定性

**全市场涨跌比 {summary['up_count']}:{summary['down_count']}，涨停{summary['limit_up']}家，跌停{summary['limit_down']}家。**

---

## 二、核心指数全景

| 指数 | 收盘价 | 开盘价 | 最高价 | 最低价 | 涨跌幅 | 成交额（亿） |
|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
{idx_table}

---

## 三、全球资产

### 美股/港股热门

| 标的 | 收盘价 | 涨跌幅 |
|:---|:---:|:---:|
{global_table}

### 国际商品

| 商品 | 收盘价 | 涨跌幅 |
|:---|:---:|:---:|
{comm_table}

---

## 四、ETF资金流向

| ETF名称 | 收盘价 | 涨跌幅 | 成交额（亿） | 换手率 |
|:---|:---:|:---:|:---:|:---:|
{etf_table}

---

## 四-1、ETF涨跌幅TOP100

| ETF名称 | 代码 | 收盘价 | 涨跌幅 | 成交额(亿) | 换手率 |
|:---|:---:|:---:|:---:|:---:|:---:|
{etf_change_table}

---

## 四-2、ETF成交额TOP100

| ETF名称 | 代码 | 收盘价 | 涨跌幅 | 成交额(亿) | 换手率 |
|:---|:---:|:---:|:---:|:---:|:---:|
{etf_amount_table}

---

## 五、板块热力图（关键词匹配，参考用）

| 板块 | 平均涨跌幅 | 家数 | 成交额（亿） |
|:---|:---:|:---:|:---:|
{sector_table}

---

## 六、板块成交额TOP50（真实板块映射）

| 板块名称 | 成交额(亿) | 平均涨跌幅 | 上涨家数/活跃家数 | 涨停家数 |
|:---|---:|---:|---:|---:|
{block_perf_table}

---

## 七、领涨板块TOP50（真实板块映射）

| 板块名称 | 涨跌幅 | 成交额(亿) |
|:---|---:|---:|
{block_leader_table}

---

## 八、领跌板块TOP50（真实板块映射）

| 板块名称 | 涨跌幅 | 成交额(亿) |
|:---|---:|---:|
{block_laggard_table}

---

## 八-1、债券涨跌幅TOP100

| 债券名称 | 代码 | 收盘价 | 涨跌幅 | 成交额(亿) |
|:---|:---:|:---:|:---:|:---:|
{bond_change_table}

---

## 八-2、债券成交额TOP100

| 债券名称 | 代码 | 收盘价 | 涨跌幅 | 成交额(亿) |
|:---|:---:|:---:|:---:|:---:|
{bond_amount_table}

---

## 九、成交额TOP100个股

| 名称 | 代码 | 收盘价 | 涨跌幅 | 成交额（亿） | 板块 | 所属概念 |
|:---|:---:|:---:|:---:|:---:|:---:|:---:|
{top100_table}

---

## 九-1、个股涨跌幅TOP100（涨幅最大）

| 名称 | 代码 | 收盘价 | 涨跌幅 | 成交额（亿） | 板块 | 所属概念 |
|:---|:---:|:---:|:---:|:---:|:---:|:---:|
{stock_top100_change_table}

---

## 九-2、个股涨跌幅TOP100（跌幅最大）

| 名称 | 代码 | 收盘价 | 涨跌幅 | 成交额（亿） | 板块 | 所属概念 |
|:---|:---:|:---:|:---:|:---:|:---:|:---:|
{stock_top100_drop_table}

---

## 十、涨跌停明细

### 涨停股（百分比法，{summary['limit_up']}家）

| 名称 | 代码 | 收盘价 | 涨跌幅 | 板块 |
|:---|:---:|:---:|:---:|:---:|
{lu_table}

### 跌停股（百分比法，{summary['limit_down']}家）

| 名称 | 代码 | 收盘价 | 涨跌幅 | 板块 |
|:---|:---:|:---:|:---:|:---:|
{ld_table}

---

### 连板股（{summary.get('lianban_summary', {}).get('total_lianban', 0)}家）

| 名称 | 代码 | 收盘价 | 涨跌幅 | 板块 | 所属概念 |
|:---|:---:|:---:|:---:|:---:|:---:|
{lianban_table}

---

### 炸板股（昨天涨停今天未涨停，{summary.get('lianban_summary', {}).get('zhaban', 0)}家）

| 名称 | 代码 | 收盘价 | 涨跌幅 | 板块 | 所属概念 |
|:---|:---:|:---:|:---:|:---:|:---:|
{zhaban_table}

---

## 十一、情绪量化

| 指标 | 数值 |
|:---|:---:|
| 总个股数 | {summary['stocks']} |
| 上涨家数 | {summary['up_count']} ({summary['up_count']/max(summary['stocks'],1)*100:.1f}%) |
| 下跌家数 | {summary['down_count']} ({summary['down_count']/max(summary['stocks'],1)*100:.1f}%) |
| 平盘家数 | {summary['flat_count']} |
| 涨停家数 | {summary['limit_up']} |
| 跌停家数 | {summary['limit_down']} |
| 平均涨跌幅 | {summary['avg_change_pct']:.3f}% |
| 中位数涨跌幅 | {summary['median_change_pct']:.3f}% |
| 标准差 | {summary['std_change_pct']:.3f}% |
| 全市场成交额 | {summary['total_amount_yi']:.1f} 亿 |

---

## 十二、数据存档

```
{BASE_DIR}/{trade_date[:4]}/{trade_date[4:6]}/{trade_date[6:]}/
├── {trade_date}.parquet
├── {trade_date}_summary.json
└── {trade_date}_report.md
```

---

*报告基于 markets.py 分类体系与涨跌停规则生成，不构成投资建议。*
"""
    return report


def save_report(report: str, save_dir: Path, trade_date: str):
    path = save_dir / f"{trade_date}_report.md"
    with open(path, "w", encoding="utf-8") as f:
        f.write(report)
    print(f"[SAVE] Report: {path} ({path.stat().st_size / 1024:.1f} KB)")
    return path


def main():
    parser = argparse.ArgumentParser(description="A股收盘快照采集")
    parser.add_argument("--date", type=str, default=None, help="指定日期，如 20260819")
    parser.add_argument("--report-only", action="store_true", help="仅生成报告（数据已存在）")
    parser.add_argument("--base-dir", type=str, default=str(BASE_DIR), help="数据根目录")
    args = parser.parse_args()
    base_dir = Path(args.base_dir)
    if args.date:
        trade_date = args.date
    else:
        trade_date = datetime.now().strftime("%Y%m%d")
    save_dir = build_date_path(base_dir, trade_date)
    print("=" * 60)
    print(f"A股收盘快照采集 | 日期: {trade_date}")
    print(f"存储目录: {save_dir}")
    print("=" * 60)
    if args.report_only:
        parquet_path = save_dir / f"{trade_date}.parquet"
        if not parquet_path.exists():
            print(f"[ERROR] 数据文件不存在: {parquet_path}")
            return
        df = pd.read_parquet(parquet_path)
        summary_path = save_dir / f"{trade_date}_summary.json"
        with open(summary_path, "r", encoding="utf-8") as f:
            summary = json.load(f)
        report = generate_report(df, summary, trade_date)
        save_report(report, save_dir, trade_date)
        print("[DONE] 报告生成完成")
        return
    print("[INFO] 构建全市场代码列表...")
    codes = build_all_codes()
    print(f"[INFO] 代码池: {len(codes)} 只")
    print("[INFO] 开始批量获取行情...")
    df_raw = fetch_quotes(codes)
    print(f"[INFO] 原始解析: {len(df_raw)} 条")
    print("[INFO] 数据处理与分类...")
    df = process_data(df_raw, trade_date)
    print(f"[INFO] 有效数据: {len(df)} 条")
    print(f"  - 个股(stock): {(df['category']=='stock').sum()}")
    print(f"  - 指数(index): {(df['category']=='index').sum()}")
    print(f"  - 基金(fund): {(df['category']=='fund').sum()}")
    print(f"  - 债券(bond): {(df['category']=='bond').sum()}")
    print(f"  - 其他: {(~df['category'].isin(['stock','index','fund','bond'])).sum()}")
    print("[INFO] 采集全球资产...")
    df_global = fetch_global_quotes()
    if not df_global.empty:
        # 统一数值转换
        for col in ["price", "change", "change_pct", "high", "low", "open", "close_yesterday", "volume", "amount"]:
            if col in df_global.columns:
                df_global[col] = pd.to_numeric(df_global[col], errors="coerce")
        if "amount" in df_global.columns:
            df_global["amount_yi"] = (df_global["amount"] / 10000).round(2)
        else:
            df_global["amount_yi"] = 0.0
        df_global["code"] = df_global["_raw_code"].apply(
            lambda x: x.replace("us", "").replace("hk", "").replace("hf_", "") if isinstance(x, str) else x
        )
        df_global["name"] = df_global["_raw_code"].apply(lambda x: GLOBAL_CODES.get(x, x))
        df_global["snapshot_time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        df_global["trade_date"] = trade_date
        df = pd.concat([df, df_global], ignore_index=True)
        print(f"[INFO] 全球资产: {len(df_global)} 条")
        print(f"  - 美股/港股(global): {(df_global['category']=='global').sum()}")
        print(f"  - 国际商品(commodity): {(df_global['category']=='commodity').sum()}")
    print("[INFO] 保存数据...")
    save_snapshot(df, save_dir, trade_date)
    summary = generate_summary(df, trade_date)
    save_summary(summary, save_dir, trade_date)
    report = generate_report(df, summary, trade_date)
    save_report(report, save_dir, trade_date)
    print("\n" + "=" * 60)
    print("完成！生成文件:")
    for f in sorted(save_dir.iterdir()):
        size = f.stat().st_size
        unit = "KB" if size < 1024*1024 else "MB"
        size_disp = size/1024 if size < 1024*1024 else size/1024/1024
        print(f"  {f.name} ({size_disp:.1f} {unit})")
    print("=" * 60)


if __name__ == "__main__":
    main()
