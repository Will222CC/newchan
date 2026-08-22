"""
IntradayAnalyzer v2.0 — 盘中实时分析系统
==========================================
修复内容:
  1. 涨跌停阈值按市场类型动态计算（导入 markets.py 规则）
  2. 新增观察清单生成器（10只个股，含缠论结构/评分/支撑压力）
  3. 新增多时间点对比引擎（支持N个快照+昨日收盘对比）
  4. 新增情绪评分引擎（0-10分量化）
  5. 新增策略生成器（三情景推演+板块配置+仓位纪律）
  6. 升级报告格式（符合v2.0框架：专业术语+缠论术语+条件动作）

关联文件:
  - /mnt/agents/output/market_analyzer/data/markets.py — 涨跌停规则
  - /mnt/agents/output/market_data/cache/sector_mapping.pkl — 板块映射
"""

import os
import sys
import time
import json
import pickle
import glob
import importlib.util
from pathlib import Path
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple, Any
from dataclasses import dataclass, asdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import warnings
warnings.filterwarnings('ignore')

import pandas as pd
import numpy as np

# ============================================================
# 导入 markets.py 涨跌停规则（绕过 __init__.py 避免循环导入）
# ============================================================
_markets_spec = importlib.util.spec_from_file_location(
    "markets", "/mnt/agents/output/market_analyzer/data/markets.py"
)
_markets = importlib.util.module_from_spec(_markets_spec)
_markets_spec.loader.exec_module(_markets)

get_limit_pct = _markets.get_limit_pct
is_limit_up_exact = _markets.is_limit_up_exact
is_limit_down_exact = _markets.is_limit_down_exact
get_code_category = _markets.get_code_category

# ============================================================
# 配置
# ============================================================

@dataclass
class IntradayConfig:
    """盘中分析配置 v2.0"""
    snapshot_dir: str = "/mnt/agents/output/market_data"
    cache_dir: str = "/mnt/agents/output/market_data/cache/intraday"
    report_dir: str = "/mnt/agents/output/market_data/intraday_reports"
    
    active_pool_size: int = 700
    top_amount_n: int = 500
    top_change_n: int = 200
    
    abnormal_change_threshold: float = 3.0
    abnormal_volume_ratio: float = 3.0
    sector_alert_threshold: float = 2.0
    
    max_analysis_time: float = 30.0
    api_timeout: float = 3.0
    tech_cache_ttl: int = 900
    
    morning_start: str = "09:30"
    morning_end: str = "11:30"
    afternoon_start: str = "13:00"
    afternoon_end: str = "15:00"
    
    # v2.0 新增
    watchlist_size: int = 10
    max_snapshots: int = 5  # 最多对比N个快照
    enable_yesterday_compare: bool = True


# ============================================================
# 工具函数
# ============================================================

def get_trade_date() -> str:
    now = datetime.now()
    if now.hour < 9 or (now.hour == 9 and now.minute < 30):
        now = now - timedelta(days=1)
    while now.weekday() >= 5:
        now = now - timedelta(days=1)
    return now.strftime("%Y%m%d")


def get_current_phase() -> str:
    now = datetime.now()
    t = now.hour * 100 + now.minute
    if 930 <= t <= 1000:
        return "morning_open"
    elif 1000 < t <= 1130:
        return "morning_track"
    elif 1300 <= t <= 1430:
        return "afternoon_track"
    elif 1430 < t <= 1500:
        return "afternoon_close"
    else:
        return "closed"


def parse_snapshot_time(filename: str) -> Optional[int]:
    stem = Path(filename).stem
    if stem.startswith("snapshot_"):
        try:
            ts = int(stem.replace("snapshot_", ""))
            return ts
        except ValueError:
            pass
    return None


def format_snapshot_time(ts: int) -> str:
    if ts <= 0:
        return "--:--"
    ts_str = str(ts)
    if len(ts_str) == 12:
        hhmm = int(ts_str[-4:])
    elif len(ts_str) == 4:
        hhmm = ts
    else:
        return "--:--"
    return f"{hhmm//100:02d}:{hhmm%100:02d}"


def get_latest_snapshots(trade_date: str, n: int = 5) -> List[str]:
    """获取最近N个快照文件"""
    date_path = f"{trade_date[:4]}/{trade_date[4:6]}/{trade_date[6:8]}"
    snap_dir = Path(f"{IntradayConfig.snapshot_dir}/{date_path}/snapshots")
    if not snap_dir.exists():
        return []
    files = sorted(glob.glob(str(snap_dir / "snapshot_*.parquet")))
    return files[-n:] if len(files) >= n else files


def get_yesterday_snapshot(trade_date: str) -> Optional[str]:
    """获取昨日收盘快照"""
    td = datetime.strptime(trade_date, "%Y%m%d")
    yest = td - timedelta(days=1)
    while yest.weekday() >= 5:
        yest = yest - timedelta(days=1)
    yest_str = yest.strftime("%Y%m%d")
    yest_path = Path(f"{IntradayConfig.snapshot_dir}/{yest_str[:4]}/{yest_str[4:6]}/{yest_str[6:8]}/snapshots/snapshot_1500.parquet")
    if yest_path.exists():
        return str(yest_path)
    # 尝试其他文件名格式
    alt_files = sorted(glob.glob(str(yest_path.parent / "snapshot_*.parquet")))
    return alt_files[-1] if alt_files else None


# ============================================================
# M1: 增量数据加载器
# ============================================================

class IntradayDataLoader:
    """增量数据加载器 - 支持多快照加载"""
    
    ESSENTIAL_COLS = [
        'name', '_raw_code', 'change_pct', 'price', 'amount',
        'turnover', 'volume_ratio', 'amplitude', 'bid1_price', 'ask1_price',
        'avg_price', 'mkt_cap_total', 'share_total', 'limit_up', 'limit_down',
        'high', 'low', 'open', 'pe_ttm', 'pb'
    ]
    
    def __init__(self, config: IntradayConfig):
        self.config = config
        Path(config.cache_dir).mkdir(parents=True, exist_ok=True)
        
    def load_snapshot(self, path: str, essential_only: bool = True) -> pd.DataFrame:
        cols = self.ESSENTIAL_COLS if essential_only else None
        df = pd.read_parquet(path, columns=cols) if cols else pd.read_parquet(path)
        
        float_cols = ['change_pct', 'price', 'amount', 'turnover', 'volume_ratio',
                     'amplitude', 'bid1_price', 'ask1_price', 'avg_price', 
                     'mkt_cap_total', 'share_total', 'high', 'low', 'open', 'pe_ttm', 'pb']
        for col in float_cols:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors='coerce').astype('float32')
        
        # 标记类型
        df['is_index'] = df['name'].str.contains('指数', na=False)
        df['is_etf'] = df['name'].str.contains('ETF|基金|国债', na=False) | \
                       df['_raw_code'].str.contains(r'^sh5|^sz1[56]', na=False, regex=True)
        df['is_stock'] = ~(df['is_index'] | df['is_etf'])
        
        # 标记ST股
        df['is_st'] = df['name'].str.contains(r'ST|\*ST', na=False, regex=True)
        
        # 计算盘口力量
        if 'bid1_price' in df.columns and 'ask1_price' in df.columns:
            df['bid_ask_spread'] = (df['ask1_price'] - df['bid1_price']).astype('float32')
            df['bid_ask_spread_pct'] = (df['bid_ask_spread'] / df['price'] * 100).astype('float32')
        
        # 计算市值（亿元）
        if 'mkt_cap_total' in df.columns:
            df['calc_cap'] = (df['mkt_cap_total'] / 1e8).astype('float32')
        elif 'share_total' in df.columns:
            df['calc_cap'] = (df['price'] * df['share_total'] / 1e8).astype('float32')
        
        # v2.0: 按市场类型标注涨跌停状态
        df['limit_pct'] = df['_raw_code'].apply(get_limit_pct)
        df['is_limit_up'] = df.apply(
            lambda r: r['change_pct'] >= r['limit_pct'] - 0.5 if pd.notna(r['change_pct']) else False,
            axis=1
        )
        df['is_limit_down'] = df.apply(
            lambda r: r['change_pct'] <= -(r['limit_pct'] - 0.5) if pd.notna(r['change_pct']) else False,
            axis=1
        )
        
        return df
    
    def compute_delta(self, current: pd.DataFrame, previous: pd.DataFrame) -> pd.DataFrame:
        merged = current[['_raw_code', 'name', 'change_pct', 'amount', 'turnover', 'price', 'volume_ratio']].merge(
            previous[['_raw_code', 'change_pct', 'amount', 'turnover', 'price']],
            on='_raw_code', suffixes=('_cur', '_prev'), how='left'
        )
        merged['change_delta'] = merged['change_pct_cur'] - merged['change_pct_prev'].fillna(0)
        merged['amount_delta'] = merged['amount_cur'] - merged['amount_prev'].fillna(0)
        merged['price_delta'] = merged['price_cur'] - merged['price_prev'].fillna(merged['price_cur'])
        
        abnormal = merged[
            (merged['change_delta'].abs() >= self.config.abnormal_change_threshold) |
            (merged['change_pct_cur'].abs() >= 5)
        ].copy()
        return abnormal
    
    def get_active_pool(self, df: pd.DataFrame) -> pd.DataFrame:
        df_stock = df[df['is_stock']].copy()
        top_amount = df_stock.nlargest(self.config.top_amount_n, 'amount')
        top_change = df_stock.loc[df_stock['change_pct'].abs().nlargest(self.config.top_change_n).index]
        active = pd.concat([top_amount, top_change]).drop_duplicates(subset=['_raw_code'])
        if len(active) > self.config.active_pool_size:
            active = active.nlargest(self.config.active_pool_size, 'amount')
        return active
    
    def load_for_analysis(self, trade_date: str) -> Dict[str, Any]:
        """加载多个快照+昨日数据，返回完整分析数据"""
        paths = get_latest_snapshots(trade_date, n=self.config.max_snapshots)
        if not paths:
            return {'error': 'No snapshots found'}
        
        # 加载所有快照
        snapshots = {}
        for path in paths:
            ts = parse_snapshot_time(path) or 0
            snapshots[ts] = self.load_snapshot(path)
        
        latest_ts = max(snapshots.keys())
        df_latest = snapshots[latest_ts]
        
        result = {
            'latest_time': latest_ts,
            'latest_path': paths[-1],
            'snapshots': snapshots,
            'df_all': df_latest,
            'df_stock': df_latest[df_latest['is_stock']].copy(),
            'df_index': df_latest[df_latest['is_index']].copy(),
            'active_pool': self.get_active_pool(df_latest),
            'has_previous': len(paths) >= 2
        }
        
        # 计算增量（最近两个快照）
        if len(paths) >= 2:
            prev_ts = sorted(snapshots.keys())[-2]
            result['df_prev'] = snapshots[prev_ts]
            result['prev_time'] = prev_ts
            result['delta'] = self.compute_delta(df_latest, snapshots[prev_ts])
        
        # 加载昨日收盘数据
        if self.config.enable_yesterday_compare:
            yest_path = get_yesterday_snapshot(trade_date)
            if yest_path:
                result['df_yest'] = self.load_snapshot(yest_path)
                result['has_yesterday'] = True
                # 计算两日对比
                if 'df_yest' in result:
                    result['delta_2day'] = self.compute_delta(df_latest, result['df_yest'])
        
        return result


# ============================================================
# M1.5: FieldMapper — 字段映射层（解锁20+已有模块）
# ============================================================

class FieldMapper:
    """字段映射器 — 将快照英文字段映射为已有模块期望的中文字段"""
    
    FIELD_MAP = {
        'change_pct': '涨跌幅', 'price': '现价', 'amount': '成交额(亿)',
        'turnover': '换手率', 'volume_ratio': '量比', 'amplitude': '振幅',
        'high': '最高价', 'low': '最低价', 'open': '开盘价',
        'name': '名称', '_raw_code': '代码',
        'pe_ttm': 'PE(TTM)', 'pb': 'PB', 'avg_price': '均价',
    }
    
    TRANSFORMERS = {
        'amount': lambda x: x / 1e8,
        'mkt_cap_total': lambda x: x / 1e8,
    }
    
    @classmethod
    def map_df(cls, df: pd.DataFrame, sector_cache: Dict = None) -> pd.DataFrame:
        result = df.copy()
        for src, dst in cls.FIELD_MAP.items():
            if src in result.columns and dst not in result.columns:
                result[dst] = result[src]
                if src in cls.TRANSFORMERS:
                    result[dst] = result[dst].apply(cls.TRANSFORMERS[src])
        if '昨收' not in result.columns and 'price' in result.columns and 'change_pct' in result.columns:
            result['昨收'] = result['price'] / (1 + result['change_pct'] / 100)
        if 'price_position' not in result.columns:
            if all(c in result.columns for c in ['price', 'low', 'high']):
                result['price_position'] = (result['price'] - result['low']) / (result['high'] - result['low'])
                result['price_position'] = result['price_position'].clip(0, 1)
        if '板块' not in result.columns and sector_cache is not None:
            result['板块'] = result['_raw_code'].map(sector_cache)
            result['板块'] = result['板块'].fillna('其他')
        if '市值档' not in result.columns and 'mkt_cap_total' in result.columns:
            cap_yi = result['mkt_cap_total'] / 1e8
            result['市值档'] = pd.cut(cap_yi, bins=[0, 50, 200, 1000, 5000, float('inf')],
                                       labels=['微盘', '小盘', '中盘', '大盘', '超大盘'])
        # v2.1 fix: 所有Categorical类型转为字符串，避免模块内部报错
        for col in result.columns:
            if pd.api.types.is_categorical_dtype(result[col]):
                result[col] = result[col].astype(str)
        # v2.1 fix: 添加模块期望的'分类'列（base_module.pre_process需要）
        if '分类' not in result.columns:
            result['分类'] = 'stock'
        return result


# ============================================================
# M2: 宏观情绪引擎 (v2.0 修复阈值Bug + 向量化)
# ============================================================

class MacroEngine:
    KEY_INDICES = ['sh000001', 'sz399001', 'sz399006', 'sh000688', 
                   'sh000016', 'sh000300', 'sh000905', 'sh000852', 'bj899050']
    
    def analyze(self, data: Dict) -> Dict:
        df_index = data.get('df_index')
        df_stock = data.get('df_stock')
        if df_index is None or df_stock is None:
            return {}
        
        indices = []
        for code in self.KEY_INDICES:
            row = df_index[df_index['_raw_code'] == code]
            if len(row) > 0:
                r = row.iloc[0]
                indices.append({
                    'name': r['name'],
                    'code': code,
                    'change_pct': round(float(r['change_pct']), 2) if pd.notna(r['change_pct']) else 0,
                    'price': round(float(r['price']), 2) if pd.notna(r['price']) else 0,
                    'high': round(float(r['high']), 2) if pd.notna(r['high']) else 0,
                    'low': round(float(r['low']), 2) if pd.notna(r['low']) else 0,
                })
        
        s = df_stock['change_pct']
        total = len(s)
        
        # v2.0: 按市场类型统计涨停跌停（向量化优化）
        df_stock['limit_pct'] = df_stock['_raw_code'].apply(get_limit_pct)
        df_stock['market_type'] = df_stock.apply(
            lambda r: '主板' if r['limit_pct'] == 10.0 
            else '科创板' if r['limit_pct'] == 20.0 and r['_raw_code'].startswith('sh688')
            else '创业板' if r['limit_pct'] == 20.0 
            else '北交所' if r['limit_pct'] == 30.0 
            else '其他',
            axis=1
        )
        
        limit_up_mask = df_stock['change_pct'] >= (df_stock['limit_pct'] - 0.5)
        limit_down_mask = df_stock['change_pct'] <= -(df_stock['limit_pct'] - 0.5)
        
        limit_up_by_market = df_stock[limit_up_mask].groupby('market_type').size().to_dict()
        limit_down_by_market = df_stock[limit_down_mask].groupby('market_type').size().to_dict()
        
        sentiment = {
            'total': total,
            'up': int((s > 0).sum()),
            'down': int((s < 0).sum()),
            'flat': int((s == 0).sum()),
            'limit_up': sum(limit_up_by_market.values()),
            'limit_down': sum(limit_down_by_market.values()),
            'limit_up_by_market': limit_up_by_market,
            'limit_down_by_market': limit_down_by_market,
            'up_5pct': int((s >= 5).sum()),
            'down_5pct': int((s <= -5).sum()),
            'avg_change': round(float(s.mean()), 2),
            'median_change': round(float(s.median()), 2),
        }
        sentiment['up_ratio'] = round(sentiment['up'] / total * 100, 1) if total > 0 else 0
        
        # 风格判断
        sh_stock = df_stock[df_stock['_raw_code'].str.startswith('sh')]
        sz_stock = df_stock[df_stock['_raw_code'].str.startswith('sz')]
        sz_avg = sz_stock['change_pct'].mean() if len(sz_stock) > 0 else 0
        sh_avg = sh_stock['change_pct'].mean() if len(sh_stock) > 0 else 0
        style = '小强大弱' if sz_avg > sh_avg + 0.5 else '大强小弱' if sh_avg > sz_avg + 0.5 else '均衡'
        
        return {
            'indices': indices,
            'sentiment': sentiment,
            'style': style,
            'timestamp': data.get('latest_time', 0)
        }
    
    def compare_multi_timeframe(self, data: Dict) -> Dict:
        """v2.0: 多时间点指数对比"""
        snapshots = data.get('snapshots', {})
        if len(snapshots) < 2:
            return {}
        
        results = []
        for ts in sorted(snapshots.keys()):
            df = snapshots[ts]
            df_idx = df[df['is_index']]
            for code in self.KEY_INDICES:
                row = df_idx[df_idx['_raw_code'] == code]
                if len(row) > 0:
                    results.append({
                        'ts': ts,
                        'time': format_snapshot_time(ts),
                        'code': code,
                        'name': row.iloc[0]['name'],
                        'change_pct': round(float(row.iloc[0]['change_pct']), 2) if pd.notna(row.iloc[0]['change_pct']) else 0,
                        'price': round(float(row.iloc[0]['price']), 2) if pd.notna(row.iloc[0]['price']) else 0,
                    })
        
        return pd.DataFrame(results) if results else pd.DataFrame()


# ============================================================
# M3: 板块雷达
# ============================================================

class SectorRadar:
    def __init__(self):
        self.sector_cache: Dict[str, List[str]] = {}
        self._load_sector_cache()
    
    def _load_sector_cache(self):
        cache_file = Path("/mnt/agents/output/market_data/cache/sector_mapping.pkl")
        if cache_file.exists():
            try:
                # v2.1 fix: 使用自定义Unpickler处理numpy版本兼容问题
                class CustomUnpickler(pickle.Unpickler):
                    def find_class(self, module, name):
                        if 'numpy._core' in module:
                            module = module.replace('numpy._core', 'numpy.core')
                        return super().find_class(module, name)
                
                with open(cache_file, 'rb') as f:
                    unpickler = CustomUnpickler(f)
                    df = unpickler.load()
                
                if 'concepts_list' in df.columns and '_raw_code' in df.columns:
                    for _, row in df.iterrows():
                        code = row['_raw_code']
                        concept = row.get('concepts_list', '')
                        if not concept or pd.isna(concept):
                            continue
                        if code not in self.sector_cache:
                            self.sector_cache[code] = []
                        if concept not in self.sector_cache[code]:
                            self.sector_cache[code].append(concept)
                    print(f"[SectorRadar] 板块缓存加载成功: {len(self.sector_cache)}条")
            except Exception as e:
                print(f"[SectorRadar] 缓存加载失败: {e}")
    
    def analyze(self, data: Dict, top_n: int = 15) -> Dict:
        df_stock = data.get('df_stock')
        if df_stock is None or len(df_stock) == 0:
            return {'top_sectors': [], 'bottom_sectors': [], 'alerts': []}
        
        records = []
        matched = 0
        for _, row in df_stock.iterrows():
            code = row['_raw_code']
            concepts = self.sector_cache.get(code, [])
            if concepts:
                matched += 1
            for c in concepts:
                records.append({
                    '_raw_code': code,
                    'concept': c,
                    'change_pct': row['change_pct'],
                    'amount': row['amount']
                })
        
        if not records:
            return {'top_sectors': [], 'bottom_sectors': [], 'alerts': [], 'matched': matched}
        
        df_exp = pd.DataFrame(records)
        sector_perf = df_exp.groupby('concept').agg({
            'change_pct': ['count', 'mean', 'max', 'std'],
            'amount': 'sum'
        }).reset_index()
        sector_perf.columns = ['concept', 'count', 'avg_change', 'max_change', 'std_change', 'total_amount']
        sector_perf = sector_perf[sector_perf['count'] >= 3].sort_values('avg_change', ascending=False)
        
        alerts = sector_perf[sector_perf['avg_change'] >= 2.0].head(5)
        
        return {
            'top_sectors': sector_perf.head(top_n).to_dict('records'),
            'bottom_sectors': sector_perf.tail(top_n).to_dict('records'),
            'alerts': alerts.to_dict('records'),
            'sector_count': len(sector_perf),
            'matched_stocks': matched
        }
    
    def compare_sectors(self, data: Dict) -> Dict:
        """v2.0: 多时间点板块增量对比"""
        snapshots = data.get('snapshots', {})
        if len(snapshots) < 2:
            return {}
        
        ts_list = sorted(snapshots.keys())
        first_ts, last_ts = ts_list[0], ts_list[-1]
        
        def _get_sector_perf(df_stock):
            records = []
            for _, row in df_stock.iterrows():
                code = row['_raw_code']
                concepts = self.sector_cache.get(code, [])
                for c in concepts:
                    records.append({'concept': c, 'change_pct': row['change_pct']})
            if not records:
                return pd.DataFrame()
            df_exp = pd.DataFrame(records)
            return df_exp.groupby('concept').agg(
                count=('change_pct', 'count'),
                avg_change=('change_pct', 'mean')
            ).reset_index()
        
        perf_first = _get_sector_perf(snapshots[first_ts][snapshots[first_ts]['is_stock']])
        perf_last = _get_sector_perf(snapshots[last_ts][snapshots[last_ts]['is_stock']])
        
        if len(perf_first) == 0 or len(perf_last) == 0:
            return {}
        
        merged = perf_last.merge(perf_first[['concept', 'avg_change', 'count']], 
                                  on='concept', suffixes=('_last', '_first'), how='left')
        merged['delta'] = merged['avg_change_last'] - merged['avg_change_first']
        merged = merged.sort_values('delta', ascending=False)
        
        return {
            'top_delta': merged.head(10).to_dict('records'),
            'bottom_delta': merged.tail(10).to_dict('records'),
            'time_range': f"{format_snapshot_time(first_ts)} → {format_snapshot_time(last_ts)}"
        }


# ============================================================
# M4: 异动探测器 (v2.0 修复阈值Bug)
# ============================================================

class AbnormalDetector:
    def detect(self, data: Dict) -> Dict:
        df_stock = data.get('df_stock')
        delta = data.get('delta')
        
        signals = {'炸板': [], '跳水': [], '拉升': [], '放量': [], '地天板': [], '天地板': []}
        
        if df_stock is None:
            return signals
        
        # v2.0: 炸板按市场类型判断
        for _, row in df_stock.iterrows():
            code = row['_raw_code']
            name = row['name']
            cp = row['change_pct']
            to = row['turnover']
            limit = get_limit_pct(code)
            
            if pd.isna(cp) or pd.isna(to):
                continue
            
            # 炸板 = 涨幅在 (limit*0.5, limit-0.5) 区间 + 高换手
            if limit * 0.5 <= cp < limit - 0.5 and to > 5:
                signals['炸板'].append({
                    'name': name, 'code': code,
                    'change': round(float(cp), 2),
                    'turnover': round(float(to), 2),
                    'market': '主板' if limit == 10 else '科创板' if limit == 20 and code.startswith('sh688') else \
                              '创业板' if limit == 20 else '北交所'
                })
            
            # 天地板/地天板: 振幅 > limit * 1.8
            amp = row['amplitude']
            if pd.notna(amp) and amp >= limit * 1.8:
                signals['地天板'].append({
                    'name': name, 'code': code,
                    'change': round(float(cp), 2),
                    'amplitude': round(float(amp), 2)
                })
        
        # 跳水
        if delta is not None and len(delta) > 0:
            dive = delta[delta['change_delta'] <= -3].nsmallest(10, 'change_delta')
            for _, row in dive.iterrows():
                signals['跳水'].append({
                    'name': row.get('name', row['_raw_code']), 'code': row['_raw_code'],
                    'change_delta': round(float(row['change_delta']), 2),
                    'current': round(float(row['change_pct_cur']), 2)
                })
        
        # 拉升
        if delta is not None and len(delta) > 0:
            surge = delta[delta['change_delta'] >= 3].nlargest(10, 'change_delta')
            for _, row in surge.iterrows():
                signals['拉升'].append({
                    'name': row.get('name', row['_raw_code']), 'code': row['_raw_code'],
                    'change_delta': round(float(row['change_delta']), 2),
                    'current': round(float(row['change_pct_cur']), 2)
                })
        
        # 放量
        volume_surge = df_stock[(df_stock['volume_ratio'] >= 3) & 
                                (df_stock['change_pct'].abs() >= 2)]
        for _, row in volume_surge.head(10).iterrows():
            signals['放量'].append({
                'name': row['name'], 'code': row['_raw_code'],
                'volume_ratio': round(float(row['volume_ratio']), 2),
                'change': round(float(row['change_pct']), 2)
            })
        
        return signals


# ============================================================
# M5: 情绪评分引擎 (v2.0 新增)
# ============================================================

class SentimentScorer:
    """情绪评分引擎 — 0-10分量化市场情绪"""
    
    def calculate(self, macro: Dict, sector: Dict, abnormal: Dict) -> Dict:
        sentiment = macro.get('sentiment', {})
        
        base = 5.0
        score = base
        score += sentiment.get('avg_change', 0) * 2.0
        score += (sentiment.get('up_ratio', 50) - 50) * 0.1
        score += sentiment.get('limit_up', 0) * 0.05
        score -= sentiment.get('limit_down', 0) * 0.1
        score -= (sentiment.get('down_5pct', 0) - sentiment.get('up_5pct', 0)) * 0.02
        
        # 板块活跃度加分
        alerts = sector.get('alerts', [])
        score += len(alerts) * 0.1
        
        # 异动信号减分
        dtb_count = len(abnormal.get('地天板', []))
        score -= dtb_count * 0.2
        
        final_score = min(10, max(0, round(score, 1)))
        
        # 区间映射
        if final_score >= 8:
            label = '极度乐观'
        elif final_score >= 6:
            label = '偏强'
        elif final_score >= 4:
            label = '中性'
        elif final_score >= 2:
            label = '偏空'
        else:
            label = '极度恐慌'
        
        return {
            'score': final_score,
            'label': label,
            'components': {
                'base': base,
                'avg_change_impact': round(sentiment.get('avg_change', 0) * 2.0, 2),
                'up_ratio_impact': round((sentiment.get('up_ratio', 50) - 50) * 0.1, 2),
                'limit_up_impact': round(sentiment.get('limit_up', 0) * 0.05, 2),
                'limit_down_impact': round(-sentiment.get('limit_down', 0) * 0.1, 2),
            }
        }


# ============================================================
# M6: 观察清单生成器 (v2.0 新增)
# ============================================================

class WatchlistGenerator:
    """观察清单生成器 — 从多维度候选池筛选N只优质标的"""
    
    def __init__(self, sector_cache: Dict):
        self.sector_cache = sector_cache
    
    def _get_concepts(self, code: str) -> str:
        concepts = self.sector_cache.get(code, [])
        return '/'.join(concepts[:2]) if concepts else '未知'
    
    def _infer_chan(self, row: pd.Series) -> str:
        """基于快照数据推断缠论结构"""
        cp = row['change_pct'] if pd.notna(row['change_pct']) else 0
        amp = row['amplitude'] if pd.notna(row['amplitude']) else 0
        vr = row['volume_ratio'] if pd.notna(row['volume_ratio']) else 0
        limit = get_limit_pct(row['_raw_code'])
        
        if cp >= limit - 1 and vr > 5:
            return "5分钟向上离开段，量能充沛"
        elif cp >= limit * 0.5 and vr > 3:
            return "5分钟中枢上沿，突破确认中"
        elif cp > 3 and vr > 2:
            return "5分钟中枢震荡，关注方向选择"
        elif cp > 0 and vr > 1:
            return "5分钟中枢下沿，蓄势待发"
        elif cp < -3:
            return "5分钟向下离开段，回避"
        else:
            return "5分钟中枢震荡，结构待确认"
    
    def _trend_score(self, row: pd.Series) -> float:
        score = 5.0
        cp = row['change_pct'] if pd.notna(row['change_pct']) else 0
        vr = row['volume_ratio'] if pd.notna(row['volume_ratio']) else 0
        to = row['turnover'] if pd.notna(row['turnover']) else 0
        
        if cp > 8: score += 2.5
        elif cp > 5: score += 1.5
        elif cp > 3: score += 0.5
        elif cp < -5: score -= 2.5
        elif cp < -3: score -= 1.5
        elif cp < 0: score -= 0.5
        
        if vr > 15: score += 2
        elif vr > 8: score += 1.5
        elif vr > 5: score += 1
        elif vr > 2: score += 0.5
        elif vr < 0.8: score -= 0.5
        
        if to > 15: score += 1
        elif to > 8: score += 0.5
        
        return min(10, max(1, round(score, 1)))
    
    def _finance_score(self, row: pd.Series) -> float:
        pe = row.get('pe_ttm', 50)
        pb = row.get('pb', 3)
        score = 5.0
        
        if pd.notna(pe):
            if pe > 0 and pe < 15: score += 2.5
            elif pe > 0 and pe < 25: score += 1.5
            elif pe > 0 and pe < 40: score += 0.5
            elif pe > 100 or pe < 0: score -= 2
        
        if pd.notna(pb):
            if pb > 0 and pb < 1.5: score += 1.5
            elif pb > 0 and pb < 2.5: score += 0.5
            elif pb > 6: score -= 1
        
        return min(10, max(1, round(score, 1)))
    
    def _support_pressure(self, row: pd.Series) -> Tuple[float, float]:
        price = row['price'] if pd.notna(row['price']) else 0
        high = row['high'] if pd.notna(row['high']) else price * 1.05
        low = row['low'] if pd.notna(row['low']) else price * 0.95
        support = round(low * 0.98, 2)
        pressure = round(high * 1.02, 2)
        return support, pressure
    
    def generate(self, data: Dict, n: int = 10) -> List[Dict]:
        df_stock = data.get('df_stock')
        df_yest = data.get('df_yest')
        delta = data.get('delta')
        
        if df_stock is None or len(df_stock) == 0:
            return []
        
        # 排除ST/指数/ETF/已涨停
        df_clean = df_stock[
            (~df_stock['name'].str.contains(r'ST|\*ST', na=False, regex=True)) &
            (df_stock['is_stock']) &
            (~df_stock['is_limit_up'])
        ].copy()
        
        # v2.1 fix: 板块过滤——计算每个板块的平均涨跌幅和跌停数，标记崩盘板块
        sector_perf = {}
        sector_limit_down = {}
        for _, row in df_clean.iterrows():
            code = row['_raw_code']
            concepts = self.sector_cache.get(code, [])
            for c in concepts:
                if c not in sector_perf:
                    sector_perf[c] = []
                    sector_limit_down[c] = 0
                sector_perf[c].append(row['change_pct'])
                if row.get('is_limit_down', False):
                    sector_limit_down[c] += 1
        
        # 计算板块平均涨跌幅
        sector_avg = {c: sum(v)/len(v) for c, v in sector_perf.items() if len(v) >= 3}
        
        # 标记崩盘板块：平均跌幅<-2% 或 跌停数>3只
        crash_sectors = set()
        for c, avg in sector_avg.items():
            if avg < -2.0 or sector_limit_down.get(c, 0) > 3:
                crash_sectors.add(c)
        
        watchlist = []
        seen = set()
        
        def _is_in_crash_sector(code: str) -> bool:
            """检查个股是否属于崩盘板块"""
            concepts = self.sector_cache.get(code, [])
            return any(c in crash_sectors for c in concepts)
        
        # 候选池1: 快速拉升（增量最大）
        if delta is not None and len(delta) > 0:
            surge = delta[delta['change_delta'] >= 2].nlargest(20, 'change_delta')
            for _, r in surge.iterrows():
                code = r['_raw_code']
                if code in seen:
                    continue
                # v2.1 fix: 过滤崩盘板块个股
                if _is_in_crash_sector(code):
                    continue
                seen.add(code)
                row_data = df_clean[df_clean['_raw_code'] == code]
                if len(row_data) == 0:
                    continue
                row = row_data.iloc[0]
                sup, pres = self._support_pressure(row)
                concepts = self._get_concepts(code)
                # 检查所属板块状态
                sector_status = '崩盘回避' if any(c in crash_sectors for c in concepts) else '正常'
                watchlist.append({
                    'name': row['name'], 'code': code,
                    'change_pct': round(float(row['change_pct']), 2),
                    'price': round(float(row['price']), 2),
                    'turnover': round(float(row['turnover']), 1),
                    'volume_ratio': round(float(row['volume_ratio']), 1),
                    'chan_structure': self._infer_chan(row),
                    'trend_score': self._trend_score(row),
                    'finance_score': self._finance_score(row),
                    'support': sup, 'pressure': pres,
                    'concepts': concepts,
                    'sector_status': sector_status,
                    'pool_source': '快速拉升',
                    'trigger': f"若放量突破{pres}则介入",
                    'stop_loss': f"跌破{sup}止损",
                })
        
        # 候选池2: 放量突破
        vol_break = df_clean[
            (df_clean['volume_ratio'] >= 5) & 
            (df_clean['change_pct'] > 3) &
            (df_clean['turnover'] > 3)
        ].nlargest(20, 'volume_ratio')
        for _, row in vol_break.iterrows():
            code = row['_raw_code']
            if code in seen:
                continue
            # v2.1 fix: 过滤崩盘板块个股
            if _is_in_crash_sector(code):
                continue
            seen.add(code)
            sup, pres = self._support_pressure(row)
            concepts = self._get_concepts(code)
            sector_status = '崩盘回避' if any(c in crash_sectors for c in concepts) else '正常'
            watchlist.append({
                'name': row['name'], 'code': code,
                'change_pct': round(float(row['change_pct']), 2),
                'price': round(float(row['price']), 2),
                'turnover': round(float(row['turnover']), 1),
                'volume_ratio': round(float(row['volume_ratio']), 1),
                'chan_structure': self._infer_chan(row),
                'trend_score': self._trend_score(row),
                'finance_score': self._finance_score(row),
                'support': sup, 'pressure': pres,
                'concepts': concepts,
                'sector_status': sector_status,
                'pool_source': '放量突破',
                'trigger': f"若放量突破{pres}则介入",
                'stop_loss': f"跌破{sup}止损",
            })
        
        # 候选池3: 连续强势（昨日涨+今日涨）
        if df_yest is not None and len(df_yest) > 0:
            merged = df_clean[['_raw_code', 'name', 'change_pct', 'price', 'turnover', 'volume_ratio', 'amplitude', 'high', 'low']].merge(
                df_yest[['_raw_code', 'change_pct']], on='_raw_code', suffixes=('', '_yest'), how='left'
            )
            cont_up = merged[
                (merged['change_pct_yest'] > 0) & 
                (merged['change_pct'] > 0) &
                (~merged['is_limit_up'] if 'is_limit_up' in merged.columns else True)
            ].nlargest(20, 'change_pct')
            for _, row in cont_up.iterrows():
                code = row['_raw_code']
                if code in seen:
                    continue
                # v2.1 fix: 过滤崩盘板块个股
                if _is_in_crash_sector(code):
                    continue
                seen.add(code)
                sup, pres = self._support_pressure(row)
                concepts = self._get_concepts(code)
                sector_status = '崩盘回避' if any(c in crash_sectors for c in concepts) else '正常'
                watchlist.append({
                    'name': row['name'], 'code': code,
                    'change_pct': round(float(row['change_pct']), 2),
                    'price': round(float(row['price']), 2),
                    'turnover': round(float(row['turnover']), 1),
                    'volume_ratio': round(float(row['volume_ratio']), 1),
                    'chan_structure': self._infer_chan(row),
                    'trend_score': self._trend_score(row),
                    'finance_score': self._finance_score(row),
                    'support': sup, 'pressure': pres,
                    'concepts': concepts,
                    'sector_status': sector_status,
                    'pool_source': '连续强势',
                    'trigger': f"若放量突破{pres}则介入",
                    'stop_loss': f"跌破{sup}止损",
                })
        
        # 候选池4: 反转强势（昨日跌+今日大涨）
        if df_yest is not None and len(df_yest) > 0:
            rev_up = merged[
                (merged['change_pct_yest'] < 0) & 
                (merged['change_pct'] > 5) &
                (~merged['is_limit_up'] if 'is_limit_up' in merged.columns else True)
            ].nlargest(20, 'change_pct')
            for _, row in rev_up.iterrows():
                code = row['_raw_code']
                if code in seen:
                    continue
                # v2.1 fix: 过滤崩盘板块个股
                if _is_in_crash_sector(code):
                    continue
                seen.add(code)
                sup, pres = self._support_pressure(row)
                concepts = self._get_concepts(code)
                sector_status = '崩盘回避' if any(c in crash_sectors for c in concepts) else '正常'
                watchlist.append({
                    'name': row['name'], 'code': code,
                    'change_pct': round(float(row['change_pct']), 2),
                    'price': round(float(row['price']), 2),
                    'turnover': round(float(row['turnover']), 1),
                    'volume_ratio': round(float(row['volume_ratio']), 1),
                    'chan_structure': self._infer_chan(row),
                    'trend_score': self._trend_score(row),
                    'finance_score': self._finance_score(row),
                    'support': sup, 'pressure': pres,
                    'concepts': concepts,
                    'sector_status': sector_status,
                    'pool_source': '反转强势',
                    'trigger': f"若放量突破{pres}则介入",
                    'stop_loss': f"跌破{sup}止损",
                })
        
        # 按趋势评分排序取TOP N
        watchlist_sorted = sorted(watchlist, key=lambda x: x['trend_score'], reverse=True)
        return watchlist_sorted[:n]


# ============================================================
# M7: 策略生成器 (v2.0 新增)
# ============================================================

class StrategyGenerator:
    """策略生成器 — 生成明日投资策略"""
    
    def generate(self, macro: Dict, sector: Dict, sentiment: Dict, 
                 watchlist: List[Dict]) -> Dict:
        indices = macro.get('indices', [])
        sh_change = next((i['change_pct'] for i in indices if i['code'] == 'sh000001'), 0)
        cy_change = next((i['change_pct'] for i in indices if i['code'] == 'sz399006'), 0)
        score = sentiment.get('score', 5)
        
        # 关键点位
        sh_idx = next((i for i in indices if i['code'] == 'sh000001'), {})
        cy_idx = next((i for i in indices if i['code'] == 'sz399006'), {})
        
        support_sh = sh_idx.get('low', 3880) if sh_idx else 3880
        pressure_sh = sh_idx.get('high', 3920) if sh_idx else 3920
        support_cy = cy_idx.get('low', 3480) if cy_idx else 3480
        pressure_cy = cy_idx.get('high', 3570) if cy_idx else 3570
        
        # 三情景推演
        if score >= 6:
            scenarios = [
                {'name': '乐观', 'condition': '指数站稳压力位+涨停数回升+情绪回升至7分', 'probability': 0.35, 'position': '5-6成'},
                {'name': '中性', 'condition': '指数区间震荡', 'probability': 0.45, 'position': '3-4成'},
                {'name': '悲观', 'condition': '指数跌破支撑+跌停数增加', 'probability': 0.20, 'position': '2-3成'},
            ]
        elif score >= 4:
            scenarios = [
                {'name': '乐观', 'condition': '指数放量突破+情绪回升至6分', 'probability': 0.25, 'position': '4-5成'},
                {'name': '中性', 'condition': '指数维持震荡', 'probability': 0.50, 'position': '3-4成'},
                {'name': '悲观', 'condition': '指数跌破支撑+恐慌盘涌出', 'probability': 0.25, 'position': '2-3成'},
            ]
        else:
            scenarios = [
                {'name': '乐观', 'condition': '指数V型反转+情绪快速修复', 'probability': 0.15, 'position': '3-4成'},
                {'name': '中性', 'condition': '指数弱势震荡', 'probability': 0.45, 'position': '2-3成'},
                {'name': '悲观', 'condition': '指数继续下跌+恐慌加剧', 'probability': 0.40, 'position': '1-2成'},
            ]
        
        # 板块配置
        top_sectors = sector.get('top_sectors', [])
        bottom_sectors = sector.get('bottom_sectors', [])
        
        attack = []
        if top_sectors:
            attack.append({
                'name': top_sectors[0]['concept'],
                'logic': f"逆势领涨，均涨{top_sectors[0]['avg_change']:+.2f}%",
                'condition': f"若板块指数站稳5日线+龙头不跌破今日低点"
            })
        if len(top_sectors) > 1:
            attack.append({
                'name': top_sectors[1]['concept'],
                'logic': f"资金切换低位，均涨{top_sectors[1]['avg_change']:+.2f}%",
                'condition': f"若板块指数翻红+涨停数增加"
            })
        
        defense = [{'name': '高股息/红利ETF', 'logic': '市场偏空时防御配置', 'condition': '指数跌破关键支撑时加仓'}]
        
        avoid = []
        if bottom_sectors:
            avoid.append({
                'name': bottom_sectors[-1]['concept'],
                'logic': f"板块崩盘，均跌{bottom_sectors[-1]['avg_change']:+.2f}%",
                'reason': '资金出逃，日线卖点确认'
            })
        if len(bottom_sectors) > 1:
            avoid.append({
                'name': bottom_sectors[-2]['concept'],
                'logic': f"持续弱势，均跌{bottom_sectors[-2]['avg_change']:+.2f}%",
                'reason': '趋势转空，回避'
            })
        
        # 仓位纪律
        if score >= 6:
            total_range = '4-6成'
        elif score >= 4:
            total_range = '3-4成'
        else:
            total_range = '2-3成'
        
        return {
            'market_forecast': {
                'support': {'上证': support_sh, '创业板': support_cy},
                'pressure': {'上证': pressure_sh, '创业板': pressure_cy},
                'scenarios': scenarios
            },
            'sector_allocation': {
                'attack': attack,
                'defense': defense,
                'avoid': avoid
            },
            'position_discipline': {
                'total_range': total_range,
                'open_condition': '缠论三类买点+放量+板块共振',
                'stop_loss': '跌破买入日低点-3%/指数跌破20日线/缠论卖点确认/趋势转空'
            },
            'watchlist': watchlist
        }


# ============================================================
# M8: 报告生成器 (v2.0 升级格式)
# ============================================================

class ReportGenerator:
    """报告生成器 v2.0 — 符合v2.0框架的输出格式"""
    
    def __init__(self, config: IntradayConfig):
        self.config = config
    
    def generate(self, results: Dict) -> str:
        ts = results.get('snapshot_time', 0)
        ts_str = format_snapshot_time(ts)
        trade_date = results.get('trade_date', '')
        
        report_path = f"{self.config.report_dir}/intraday_report_v2_{trade_date}_{ts}.md"
        Path(report_path).parent.mkdir(parents=True, exist_ok=True)
        
        perf = results.get('performance', {})
        macro = results.get('macro', {})
        sector = results.get('sector', {})
        abnormal = results.get('abnormal', {})
        sentiment = results.get('sentiment', {})
        strategy = results.get('strategy', {})
        watchlist = results.get('watchlist', [])
        signals = results.get('signals', [])
        multi_tf = results.get('multi_timeframe', {})
        sector_delta = results.get('sector_delta', {})
        
        # v2.1: 已有模块结果（AnalysisResult对象转换为字典）
        def _to_dict(obj):
            """将 AnalysisResult 对象或字典转换为统一字典格式"""
            if obj is None:
                return {}
            if hasattr(obj, 'data'):
                # AnalysisResult 对象（有data属性但无error属性）
                return obj.data if obj.data else {}
            if isinstance(obj, dict):
                return obj
            return {}
        
        patterns = _to_dict(results.get('patterns'))
        gaps = _to_dict(results.get('gaps'))
        momentum = _to_dict(results.get('momentum'))
        breadth = _to_dict(results.get('breadth'))
        chips = _to_dict(results.get('chips'))
        cap_tier = _to_dict(results.get('cap_tier'))
        cost_dev = _to_dict(results.get('cost_deviation'))
        
        lines = []
        
        # 标题
        lines.extend([
            f"# A股盘中快照复盘分析报告 v2.0",
            f"",
            f"**报告时间**: {trade_date[:4]}-{trade_date[4:6]}-{trade_date[6:8]} {ts_str} | **交易时段**: {results.get('phase', 'unknown')} | **分析耗时**: {perf.get('total_time', 0)}s",
            f"**数据状态**: {len(results.get('snapshots', {}))}个时间点快照 | **活跃池**: {perf.get('active_pool_size', 0)}只",
            f"",
            f"---",
            f"",
        ])
        
        # 一、市场概览
        lines.extend([
            f"## 一、市场概览",
            f"",
            f"### 1.1 核心指数表现",
            f"",
        ])
        
        # 多时间点指数对比
        if isinstance(multi_tf, pd.DataFrame) and len(multi_tf) > 0:
            # 构建透视表
            pivot = multi_tf.pivot(index='name', columns='time', values='change_pct')
            times = [c for c in pivot.columns if c != 'name']
            header = "| 指数 | " + " | ".join(times) + " | 趋势 |"
            lines.append(header)
            lines.append("|" + "|".join([":---" for _ in range(len(times) + 2)]) + "|")
            for name, row in pivot.iterrows():
                vals = [f"{row.get(t, 0):+.2f}%" for t in times]
                first = row.get(times[0], 0) if times else 0
                last = row.get(times[-1], 0) if times else 0
                trend = "↑" if last > first + 0.05 else "↓" if last < first - 0.05 else "→"
                lines.append(f"| {name} | " + " | ".join(vals) + f" | {trend} |")
            lines.append("")
        else:
            lines.append("| 指数 | 涨跌 | 状态 |")
            lines.append("|:-----|-----:|:-----|")
            for idx in macro.get('indices', []):
                status = "🔴涨" if idx['change_pct'] > 0 else "🟢跌"
                lines.append(f"| {idx['name']} | {idx['change_pct']:+.2f}% | {status} |")
            lines.append("")
        
        # 情绪
        sentiment_data = macro.get('sentiment', {})
        score = sentiment.get('score', 0)
        label = sentiment.get('label', '')
        lines.extend([
            f"### 1.2 市场情绪",
            f"",
            f"| 指标 | 数值 | 占比 |",
            f"|:-----|-----:|-----:|",
            f"| 上涨家数 | {sentiment_data.get('up', 0)}只 | {sentiment_data.get('up_ratio', 0)}% |",
        ])
        lines.append(f"| 下跌家数 | {sentiment_data.get('down', 0)}只 | {round(sentiment_data.get('down', 0)/sentiment_data.get('total', 1)*100, 1)}% |")
        lines.append(f"| 涨停 | {sentiment_data.get('limit_up', 0)}只 | — |")
        lines.append(f"| 跌停 | {sentiment_data.get('limit_down', 0)}只 | — |")
        lines.append(f"| 平均涨跌 | {sentiment_data.get('avg_change', 0):+.2f}% | — |")
        lines.append(f"| **情绪评分** | **{score}/10** | **{label}** |")
        lines.append("")
        
        # 涨停按市场细分
        lu_market = sentiment_data.get('limit_up_by_market', {})
        ld_market = sentiment_data.get('limit_down_by_market', {})
        if lu_market or ld_market:
            lines.append("**涨停跌停按市场细分：**")
            lines.append("")
            lines.append("| 市场 | 涨停 | 跌停 |")
            lines.append("|:-----|-----:|-----:|")
            all_markets = set(list(lu_market.keys()) + list(ld_market.keys()))
            for m in sorted(all_markets):
                lines.append(f"| {m} | {lu_market.get(m, 0)}只 | {ld_market.get(m, 0)}只 |")
            lines.append("")
        
        # 二、板块分析
        lines.extend([
            f"## 二、板块分析",
            f"",
            f"### 2.1 板块表现",
            f"",
            f"| 排名 | 板块 | 平均涨跌 | 个股数 | 最强 |",
            f"|:----:|:-----|---------:|-------:|-----:|",
        ])
        for i, item in enumerate(sector.get('top_sectors', [])[:10], 1):
            lines.append(f"| {i} | {item['concept']} | {item['avg_change']:+.2f}% | {item['count']} | {item['max_change']:+.2f}% |")
        lines.append("")
        
        # 板块增量
        if sector_delta:
            lines.extend([
                f"### 2.2 板块增量对比 ({sector_delta.get('time_range', '')})",
                f"",
                f"**走强板块：**",
                f"",
            ])
            for item in sector_delta.get('top_delta', [])[:5]:
                lines.append(f"- {item['concept']}: {item['avg_change_last']:+.2f}% (Δ{item['delta']:+.2f}%, {item['count_last']}只)")
            lines.append("")
            lines.append("**走弱板块：**")
            lines.append("")
            for item in sector_delta.get('bottom_delta', [])[:5]:
                lines.append(f"- {item['concept']}: {item['avg_change_last']:+.2f}% (Δ{item['delta']:+.2f}%, {item['count_last']}只)")
            lines.append("")
        
        # 三、关键信号
        lines.extend([
            f"## 三、关键信号",
            f"",
        ])
        
        # 从signals中提取3个最关键的信号
        key_signals = [s for s in signals if s['priority'] in ['紧急', '重要']][:3]
        for i, sig in enumerate(key_signals, 1):
            lines.extend([
                f"### 信号{i}：{sig['type']}",
                f"",
                f"**{sig['content']}**",
                f"",
                f"> **动作**: {sig['action']}",
                f"",
            ])
        
        # 四、异动个股
        lines.extend([
            f"## 四、异动个股",
            f"",
        ])
        
        for sig_type in ['炸板', '拉升', '跳水', '放量']:
            items = abnormal.get(sig_type, [])
            if items:
                lines.append(f"### {sig_type} ({len(items)}只)")
                lines.append("")
                for item in items[:5]:
                    if sig_type == '炸板':
                        lines.append(f"- **{item['name']}** ({item['code']}): {item['change']:+.2f}%, 换手{item['turnover']:.1f}% [{item.get('market', '')}]")
                    elif sig_type in ['拉升', '跳水']:
                        lines.append(f"- **{item.get('name', item['code'])}**: Δ{item.get('change_delta', 0):+.2f}% (现{item.get('current', 0):+.2f}%)")
                    else:
                        lines.append(f"- **{item['name']}** ({item['code']}): 量比{item['volume_ratio']:.1f}, {item['change']:+.2f}%")
                lines.append("")
        
        # 四、深度分析模块（v2.1 新增）
        lines.extend([
            f"## 四、深度分析模块",
            f"",
        ])
        
        # PatternsModule - K线形态
        if patterns and not patterns.get('error'):
            lines.extend([
                f"### 4.1 K线形态分析",
                f"",
            ])
            for pattern_name, pattern_data in patterns.items():
                if isinstance(pattern_data, dict) and 'count' in pattern_data:
                    lines.append(f"- **{pattern_name}**: {pattern_data['count']}只")
                elif isinstance(pattern_data, list):
                    lines.append(f"- **{pattern_name}**: {len(pattern_data)}只")
            lines.append("")
        
        # GapsModule - 开盘缺口
        if gaps and not gaps.get('error'):
            lines.extend([
                f"### 4.2 开盘缺口分析",
                f"",
            ])
            gap_stats = gaps.get('缺口统计', {})
            if gap_stats:
                for gap_type, count in gap_stats.items():
                    if isinstance(count, (int, float)):
                        lines.append(f"- **{gap_type}**: {count}个")
            lines.append("")
        
        # IntradayMomentumModule - 日内动能
        if momentum and not momentum.get('error'):
            lines.extend([
                f"### 4.3 日内动能分析",
                f"",
            ])
            direction = momentum.get('开盘动能', {}).get('direction', 'unknown')
            strength = momentum.get('开盘动能', {}).get('strength', 0)
            lines.append(f"- **开盘方向**: {direction} (强度{strength:.2f})")
            lines.append("")
        
        # BreadthModule - 市场宽度
        if breadth and not breadth.get('error'):
            lines.extend([
                f"### 4.4 市场宽度分析",
                f"",
            ])
            up_ratio = breadth.get('市场宽度', {}).get('up_ratio', 0)
            lines.append(f"- **上涨宽度**: {up_ratio:.1f}%")
            lines.append("")
        
        # ChipsModule - 筹码结构
        if chips and not chips.get('error'):
            lines.extend([
                f"### 4.5 筹码结构分析",
                f"",
            ])
            chip_stats = chips.get('筹码结构', {})
            if chip_stats:
                for chip_type, count in chip_stats.items():
                    if isinstance(count, (int, float)):
                        lines.append(f"- **{chip_type}**: {count}只")
            lines.append("")
        
        # CapTierModule - 市值分层
        if cap_tier and not cap_tier.get('error'):
            lines.extend([
                f"### 4.6 市值分层分析",
                f"",
            ])
            tier_stats = cap_tier.get('市值分层', {})
            if tier_stats:
                for tier_name, tier_data in tier_stats.items():
                    if isinstance(tier_data, dict):
                        avg_change = tier_data.get('avg_change', 0)
                        lines.append(f"- **{tier_name}**: 均涨{avg_change:+.2f}%")
            lines.append("")
        
        # CostDeviationModule - 成本偏离
        if cost_dev and not cost_dev.get('error'):
            lines.extend([
                f"### 4.7 成本偏离分析",
                f"",
            ])
            cost_stats = cost_dev.get('成本偏离', {})
            if cost_stats:
                for cost_type, count in cost_stats.items():
                    if isinstance(count, (int, float)):
                        lines.append(f"- **{cost_type}**: {count}只")
            lines.append("")
        
        # 模块错误汇总
        module_errors = []
        for mname in ['patterns', 'gaps', 'momentum', 'breadth', 'chips', 'cap_tier', 'cost_deviation']:
            mresult = _to_dict(results.get(mname))
            if mresult and mresult.get('error'):
                module_errors.append(f"{mname}: {mresult['error'][:50]}")
        if module_errors:
            lines.extend([
                f"### 模块状态",
                f"",
                f"以下模块运行异常（不影响核心分析）：",
                f"",
            ])
            for err in module_errors:
                lines.append(f"- {err}")
            lines.append("")
        
        # 五、明日投资策略
        lines.extend([
            f"## 五、明日投资策略",
            f"",
        ])
        
        mf = strategy.get('market_forecast', {})
        lines.extend([
            f"### 5.1 大盘预判",
            f"",
            f"**关键点位：**",
            f"",
            f"| 指数 | 支撑位 | 压力位 |",
            f"|:-----|:-------|:-------|",
        ])
        for idx_name, sup in mf.get('support', {}).items():
            pres = mf.get('pressure', {}).get(idx_name, 0)
            lines.append(f"| {idx_name} | {sup} | {pres} |")
        lines.append("")
        
        lines.extend([
            f"**三情景推演：**",
            f"",
            f"| 情景 | 条件 | 概率 | 仓位建议 |",
            f"|:-----|:-----|:----:|:---------|",
        ])
        for sc in mf.get('scenarios', []):
            lines.append(f"| {sc['name']} | {sc['condition']} | {sc['probability']*100:.0f}% | {sc['position']} |")
        lines.append("")
        
        # 板块配置
        sa = strategy.get('sector_allocation', {})
        lines.extend([
            f"### 5.2 板块配置",
            f"",
            f"**主攻：**",
            f"",
        ])
        for item in sa.get('attack', []):
            lines.append(f"- **{item['name']}**: {item['logic']} | 介入条件: {item['condition']}")
        lines.append("")
        
        lines.append("**防御：**")
        lines.append("")
        for item in sa.get('defense', []):
            lines.append(f"- **{item['name']}**: {item['logic']} | 介入条件: {item['condition']}")
        lines.append("")
        
        lines.append("**回避：**")
        lines.append("")
        for item in sa.get('avoid', []):
            lines.append(f"- **{item['name']}**: {item['logic']} | 原因: {item['reason']}")
        lines.append("")
        
        # 仓位纪律
        pd_data = strategy.get('position_discipline', {})
        lines.extend([
            f"### 5.3 仓位纪律",
            f"",
            f"- **总仓位区间**: {pd_data.get('total_range', '3-5成')}",
            f"- **开仓条件**: {pd_data.get('open_condition', '缠论三类买点+放量+板块共振')}",
            f"- **止损纪律**: {pd_data.get('stop_loss', '跌破买入日低点-3%/指数跌破20日线/缠论卖点确认/趋势转空')}",
            f"",
        ])
        
        # 观察清单
        lines.extend([
            f"### 5.4 观察清单（{len(watchlist)}只）",
            f"",
            f"| # | 名称 | 代码 | 涨幅 | 缠论结构 | 趋势 | 财务 | 支撑 | 压力 | 概念 |",
            f"|:-:|:-----|:----:|:----:|:---------|:----:|:----:|:-----|:-----|:-----|",
        ])
        for i, item in enumerate(watchlist, 1):
            lines.append(
                f"| {i} | {item['name']} | {item['code']} | {item['change_pct']:+.2f}% | "
                f"{item['chan_structure']} | {item['trend_score']} | {item['finance_score']} | "
                f"{item['support']} | {item['pressure']} | {item['concepts']} |"
            )
        lines.append("")
        
        # 触发条件
        lines.append("**触发条件：**")
        lines.append("")
        for i, item in enumerate(watchlist, 1):
            lines.append(f"{i}. **{item['name']}**: {item['trigger']} | {item['stop_loss']}")
        lines.append("")
        
        # 六、异常信号汇总
        lines.extend([
            f"## 六、异常信号汇总",
            f"",
            f"| 优先级 | 类别 | 信号描述 | 动作 |",
            f"|:------:|:-----|:---------|:-----|",
        ])
        for sig in signals[:10]:
            emoji = {"紧急": "🔴", "重要": "🟠", "关注": "🟡"}.get(sig['priority'], "⚪")
            lines.append(f"| {emoji} {sig['priority']} | {sig['type']} | {sig['content']} | {sig['action']} |")
        lines.append("")
        
        # 执行摘要
        lines.extend([
            f"## 七、执行摘要",
            f"",
            f"```",
            f"【市场定调】{strategy.get('market_forecast', {}).get('scenarios', [{}])[0].get('condition', '震荡')}",
            f"【情绪评分】{score}/10 ({label})",
            f"【主线板块】{sa.get('attack', [{}])[0].get('name', '无') if sa.get('attack') else '无'}",
            f"【风险板块】{sa.get('avoid', [{}])[0].get('name', '无') if sa.get('avoid') else '无'}",
            f"【仓位建议】{pd_data.get('total_range', '3-5成')}",
            f"【关键观察】指数支撑有效性、板块持续性、炸板扩散",
            f"```",
            f"",
            f"---",
            f"",
            f"*IntradayAnalyzer v2.0 | 基于 markets.py 涨跌停规则 | 每15分钟自动分析*",
        ])
        
        report_text = "\n".join(lines)
        Path(report_path).write_text(report_text, encoding='utf-8')
        return report_path


# ============================================================
# 主分析器 v2.0
# ============================================================

class IntradayAnalyzer:
    def __init__(self, config: Optional[IntradayConfig] = None):
        self.config = config or IntradayConfig()
        self.loader = IntradayDataLoader(self.config)
        self.macro = MacroEngine()
        self.sector = SectorRadar()
        self.abnormal = AbnormalDetector()
        self.sentiment = SentimentScorer()
        self.watchlist_gen = WatchlistGenerator(self.sector.sector_cache)
        self.strategy_gen = StrategyGenerator()
        self.report_gen = ReportGenerator(self.config)
        Path(self.config.report_dir).mkdir(parents=True, exist_ok=True)
    
    def analyze(self, trade_date: Optional[str] = None) -> Dict:
        start_time = time.time()
        
        if trade_date is None:
            trade_date = get_trade_date()
        
        phase = get_current_phase()
        
        # 加载数据
        t0 = time.time()
        data = self.loader.load_for_analysis(trade_date)
        load_time = time.time() - t0
        
        if 'error' in data:
            return {'error': data['error']}
        
        # 宏观分析
        t0 = time.time()
        macro_result = self.macro.analyze(data)
        macro_time = time.time() - t0
        
        # 多时间点对比
        t0 = time.time()
        multi_tf = self.macro.compare_multi_timeframe(data)
        mtf_time = time.time() - t0
        
        # 板块分析
        t0 = time.time()
        sector_result = self.sector.analyze(data)
        sector_time = time.time() - t0
        
        # 板块增量
        t0 = time.time()
        sector_delta = self.sector.compare_sectors(data)
        sector_delta_time = time.time() - t0
        
        # v2.1: 接入已有模块（通过FieldMapper映射字段 + importlib处理相对导入）
        t0 = time.time()
        mapped_df = FieldMapper.map_df(data['df_stock'], self.sector.sector_cache)
        
        # 预加载 base_module（处理相对导入依赖）
        if 'market_analyzer.core.base_module' not in sys.modules:
            try:
                base_spec = importlib.util.spec_from_file_location(
                    "market_analyzer.core.base_module",
                    "/mnt/agents/output/market_analyzer/core/base_module.py"
                )
                base_mod = importlib.util.module_from_spec(base_spec)
                sys.modules["market_analyzer.core.base_module"] = base_mod
                base_spec.loader.exec_module(base_mod)
            except Exception:
                pass
        
        def _load_module(module_name: str, class_name: str):
            """动态加载模块，处理相对导入"""
            try:
                spec = importlib.util.spec_from_file_location(
                    f"market_analyzer.modules.{module_name}",
                    f"/mnt/agents/output/market_analyzer/modules/{module_name}.py"
                )
                mod = importlib.util.module_from_spec(spec)
                sys.modules[f"market_analyzer.modules.{module_name}"] = mod
                spec.loader.exec_module(mod)
                cls = getattr(mod, class_name)
                return cls().analyze(mapped_df)
            except Exception as e:
                return {'error': str(e)}
        
        patterns_result = _load_module('patterns_module', 'PatternsModule')
        gaps_result = _load_module('gaps_module', 'GapsModule')
        momentum_result = _load_module('intraday_momentum_module', 'IntradayMomentumModule')
        breadth_result = _load_module('breadth_module', 'BreadthModule')
        chips_result = _load_module('chips_module', 'ChipsModule')
        cap_tier_result = _load_module('cap_tier_module', 'CapTierModule')
        cost_dev_result = _load_module('cost_deviation_module', 'CostDeviationModule')
        
        modules_time = time.time() - t0
        
        # 异动探测
        t0 = time.time()
        abnormal_result = self.abnormal.detect(data)
        abnormal_time = time.time() - t0
        
        # 情绪评分
        t0 = time.time()
        sentiment_result = self.sentiment.calculate(macro_result, sector_result, abnormal_result)
        sentiment_time = time.time() - t0
        
        # 观察清单
        t0 = time.time()
        watchlist = self.watchlist_gen.generate(data, n=self.config.watchlist_size)
        watchlist_time = time.time() - t0
        
        # 策略生成
        t0 = time.time()
        strategy_result = self.strategy_gen.generate(macro_result, sector_result, sentiment_result, watchlist)
        strategy_time = time.time() - t0
        
        # 信号聚合
        t0 = time.time()
        signals = self._aggregate_signals(macro_result, sector_result, abnormal_result, sentiment_result, strategy_result)
        agg_time = time.time() - t0
        
        total_time = time.time() - start_time
        
        return {
            'trade_date': trade_date,
            'snapshot_time': data.get('latest_time', 0),
            'snapshots': data.get('snapshots', {}),
            'has_yesterday': 'df_yest' in data and data['df_yest'] is not None,
            'phase': phase,
            'macro': macro_result,
            'sector': sector_result,
            'sector_delta': sector_delta,
            'patterns': patterns_result,
            'gaps': gaps_result,
            'momentum': momentum_result,
            'breadth': breadth_result,
            'chips': chips_result,
            'cap_tier': cap_tier_result,
            'cost_deviation': cost_dev_result,
            'abnormal': abnormal_result,
            'sentiment': sentiment_result,
            'watchlist': watchlist,
            'strategy': strategy_result,
            'signals': signals,
            'multi_timeframe': multi_tf,
            'performance': {
                'total_time': round(total_time, 3),
                'load_time': round(load_time, 3),
                'macro_time': round(macro_time, 3),
                'mtf_time': round(mtf_time, 3),
                'sector_time': round(sector_time, 3),
                'sector_delta_time': round(sector_delta_time, 3),
                'modules_time': round(modules_time, 3),
                'abnormal_time': round(abnormal_time, 3),
                'sentiment_time': round(sentiment_time, 3),
                'watchlist_time': round(watchlist_time, 3),
                'strategy_time': round(strategy_time, 3),
                'agg_time': round(agg_time, 3),
                'active_pool_size': len(data.get('active_pool', [])),
                'snapshot_count': len(data.get('snapshots', {}))
            }
        }
    
    def _aggregate_signals(self, macro: Dict, sector: Dict, abnormal: Dict, 
                         sentiment: Dict, strategy: Dict) -> List[Dict]:
        """信号聚合"""
        signals = []
        s = macro.get('sentiment', {})
        score = sentiment.get('score', 5)
        
        # 紧急信号
        if s.get('limit_down', 0) > 30:
            signals.append({
                'priority': '紧急', 'type': '风险',
                'content': f"跌停家数达{s['limit_down']}只，恐慌情绪蔓延",
                'action': '减仓避险'
            })
        
        if s.get('limit_up', 0) > 100:
            signals.append({
                'priority': '紧急', 'type': '机会',
                'content': f"涨停家数达{s['limit_up']}只，情绪高潮",
                'action': '持股待涨，不追高'
            })
        
        # 指数分化
        indices = macro.get('indices', [])
        sh_change = next((i['change_pct'] for i in indices if i['code'] == 'sh000001'), 0)
        cy_change = next((i['change_pct'] for i in indices if i['code'] == 'sz399006'), 0)
        if abs(cy_change - sh_change) > 1.0:
            signals.append({
                'priority': '重要', 'type': '风格',
                'content': f"创业板({cy_change:+.2f}%)与上证({sh_change:+.2f}%)分化{abs(cy_change-sh_change):.2f}%，风格切换中",
                'action': '关注成长价值差持续性'
            })
        
        # 板块异动
        for alert in sector.get('alerts', [])[:3]:
            signals.append({
                'priority': '重要', 'type': '板块',
                'content': f"【{alert['concept']}】板块异动，均涨{alert['avg_change']:+.2f}%，{alert['count']}只个股",
                'action': f"关注{alert['concept']}龙头"
            })
        
        # 炸板
        for item in abnormal.get('炸板', [])[:3]:
            signals.append({
                'priority': '重要', 'type': '炸板',
                'content': f"【{item['name']}】炸板，涨幅{item['change']:+.2f}%，换手{item['turnover']:.1f}% [{item.get('market', '')}]",
                'action': '资金分歧，观望'
            })
        
        # 拉升/跳水
        for item in abnormal.get('拉升', [])[:3]:
            signals.append({
                'priority': '关注', 'type': '拉升',
                'content': f"【{item.get('name', item['code'])}】快速拉升{item['change_delta']:+.2f}%",
                'action': '观察量能持续性'
            })
        for item in abnormal.get('跳水', [])[:3]:
            signals.append({
                'priority': '关注', 'type': '跳水',
                'content': f"【{item.get('name', item['code'])}】快速跳水{item['change_delta']:+.2f}%",
                'action': '警惕破位'
            })
        
        # 情绪评分
        signals.append({
            'priority': '关注', 'type': '情绪',
            'content': f"情绪评分{score}/10 ({sentiment.get('label', '')})",
            'action': f"{'控制仓位' if score < 4 else '谨慎操作' if score < 6 else '积极操作'}"
        })
        
        return signals
    
    def run(self, trade_date: Optional[str] = None) -> str:
        print(f"\n{'='*60}")
        print(f"IntradayAnalyzer v2.0")
        print(f"{'='*60}")
        
        results = self.analyze(trade_date)
        
        if 'error' in results:
            print(f"错误: {results['error']}")
            return ""
        
        report_path = self.report_gen.generate(results)
        
        perf = results['performance']
        print(f"\n分析完成!")
        print(f"  交易日期: {results['trade_date']}")
        print(f"  快照时间: {format_snapshot_time(results['snapshot_time'])}")
        print(f"  交易时段: {results['phase']}")
        print(f"  快照数量: {perf['snapshot_count']}")
        print(f"  总耗时:   {perf['total_time']}s")
        print(f"  活跃池:   {perf['active_pool_size']}只")
        print(f"  信号数:   {len(results['signals'])}")
        print(f"  观察清单: {len(results['watchlist'])}只")
        print(f"\n报告已保存: {report_path}")
        
        return report_path


if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description='IntradayAnalyzer v2.0 - 盘中实时分析')
    parser.add_argument('--date', type=str, help='交易日期(YYYYMMDD)，默认今日')
    parser.add_argument('--watch', action='store_true', help='持续监控模式(每15分钟)')
    
    args = parser.parse_args()
    
    config = IntradayConfig()
    analyzer = IntradayAnalyzer(config)
    
    if args.watch:
        print("进入持续监控模式，按Ctrl+C退出...")
        import schedule
        import time as tm
        
        def job():
            try:
                analyzer.run()
            except Exception as e:
                print(f"分析异常: {e}")
        
        for t in ["09:30", "09:45", "10:00", "10:15", "10:30", "10:45", "11:00",
                  "13:00", "13:15", "13:30", "13:45", "14:00", "14:15", "14:30", "14:45"]:
            schedule.every().day.at(t).do(job)
        
        while True:
            schedule.run_pending()
            tm.sleep(60)
    else:
        analyzer.run(args.date)
