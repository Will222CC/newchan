"""
IntradayAnalyzer v1.0 — 盘中实时分析系统
============================================
每15分钟自动执行，输出实时信号报告

核心设计:
- 三层漏斗: 宏观(0.1s) → 中观(1s) → 微观(5s)
- 增量分析: 对比上一快照，只处理变化数据
- 活跃池: TOP500成交额 + TOP200涨跌幅 ≈ 700只
- 技术指标: easy_tdx按需计算，只给活跃池
- 多源降级: 腾讯 → 东财 → 新浪 → 本地快照
- 时间分段: 早盘定调 → 盘中跟踪 → 尾盘决策

与现有系统集成:
- 复用 intraday_snapshot_scheduler.py (快照采集)
- 复用 intraday_wrapper.py (快照加载)
- 复用 fast_analyzer.py (向量化框架)
- 复用 alert_detector.py (异常信号)
- 新增 easy_tdx 技术指标层

执行时序:
  9:30 首次 → 早盘定调
  9:45 增量 → 趋势跟踪
  ...每15分钟
  14:30 增量 → 尾盘决策
  15:00 收盘 → 移交收盘分析
"""

import os
import sys
import time
import json
import pickle
import glob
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
# 配置
# ============================================================

@dataclass
class IntradayConfig:
    """盘中分析配置"""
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
    """解析快照文件名中的时间戳
    
    支持格式:
      - snapshot_YYYYMMDDHHMM.parquet (新格式, 12位)
      - snapshot_HHMM.parquet (旧格式, 4位)
    返回: 整数时间戳 (YYYYMMDDHHMM 或 HHMM)
    """
    stem = Path(filename).stem
    if stem.startswith("snapshot_"):
        try:
            ts = int(stem.replace("snapshot_", ""))
            # 12位 = YYYYMMDDHHMM, 4位 = HHMM
            return ts
        except ValueError:
            pass
    return None


def format_snapshot_time(ts: int) -> str:
    """将时间戳格式化为 HH:MM 显示字符串
    
    支持: 12位(YYYYMMDDHHMM) 或 4位(HHMM)
    """
    if ts <= 0:
        return "--:--"
    ts_str = str(ts)
    if len(ts_str) == 12:
        # YYYYMMDDHHMM -> 取后4位 HHMM
        hhmm = int(ts_str[-4:])
    elif len(ts_str) == 4:
        hhmm = ts
    else:
        return "--:--"
    return f"{hhmm//100:02d}:{hhmm%100:02d}"


def get_latest_snapshots(trade_date: str, n: int = 2) -> List[str]:
    date_path = f"{trade_date[:4]}/{trade_date[4:6]}/{trade_date[6:8]}"
    snap_dir = Path(f"{IntradayConfig.snapshot_dir}/{date_path}/snapshots")
    if not snap_dir.exists():
        return []
    files = sorted(glob.glob(str(snap_dir / "snapshot_*.parquet")))
    return files[-n:] if len(files) >= n else files


# ============================================================
# M1: 增量数据加载器
# ============================================================

class IntradayDataLoader:
    """增量数据加载器 - 只加载变化数据"""
    
    # 快照文件实际列名
    ESSENTIAL_COLS = [
        'name', '_raw_code', 'change_pct', 'price', 'amount',
        'turnover', 'volume_ratio', 'amplitude', 'bid1_price', 'ask1_price',
        'avg_price', 'mkt_cap_total', 'share_total', 'limit_up', 'limit_down'
    ]
    
    def __init__(self, config: IntradayConfig):
        self.config = config
        self.prev_snapshot: Optional[pd.DataFrame] = None
        self.prev_time: Optional[int] = None
        Path(config.cache_dir).mkdir(parents=True, exist_ok=True)
        
    def load_snapshot(self, path: str, essential_only: bool = True) -> pd.DataFrame:
        cols = self.ESSENTIAL_COLS if essential_only else None
        df = pd.read_parquet(path, columns=cols) if cols else pd.read_parquet(path)
        
        float_cols = ['change_pct', 'price', 'amount', 'turnover', 'volume_ratio',
                     'amplitude', 'bid1_price', 'ask1_price', 'avg_price', 
                     'mkt_cap_total', 'share_total']
        for col in float_cols:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors='coerce').astype('float32')
        
        # 标记类型（快照文件没有category列，从name推断）
        df['is_index'] = df['name'].str.contains('指数', na=False)
        df['is_stock'] = ~df['is_index']
        
        # 计算盘口力量
        if 'bid1_price' in df.columns and 'ask1_price' in df.columns:
            df['bid_ask_spread'] = (df['ask1_price'] - df['bid1_price']).astype('float32')
            df['bid_ask_spread_pct'] = (df['bid_ask_spread'] / df['price'] * 100).astype('float32')
        
        # 计算市值（亿元）
        if 'mkt_cap_total' in df.columns:
            df['calc_cap'] = (df['mkt_cap_total'] / 1e8).astype('float32')
        elif 'share_total' in df.columns:
            df['calc_cap'] = (df['price'] * df['share_total'] / 1e8).astype('float32')
        
        return df
    
    def compute_delta(self, current: pd.DataFrame, previous: pd.DataFrame) -> pd.DataFrame:
        merged = current[['_raw_code', 'name', 'change_pct', 'amount', 'turnover', 'price']].merge(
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
    
    def load_for_analysis(self, paths: List[str]) -> Dict[str, Any]:
        if not paths:
            return {}
        
        latest_path = paths[-1]
        latest_time = parse_snapshot_time(latest_path) or 0
        df_latest = self.load_snapshot(latest_path)
        
        result = {
            'latest_time': latest_time,
            'latest_path': latest_path,
            'df_all': df_latest,
            'df_stock': df_latest[df_latest['is_stock']].copy(),
            'df_index': df_latest[df_latest['is_index']].copy(),
            'active_pool': self.get_active_pool(df_latest),
            'has_previous': False
        }
        
        if len(paths) >= 2:
            prev_path = paths[-2]
            prev_time = parse_snapshot_time(prev_path) or 0
            cache_file = Path(self.config.cache_dir) / f"prev_{prev_time}.pkl"
            if cache_file.exists():
                df_prev = pd.read_pickle(cache_file)
            else:
                df_prev = self.load_snapshot(prev_path)
                df_prev.to_pickle(cache_file)
            
            result['df_prev'] = df_prev
            result['prev_time'] = prev_time
            result['delta'] = self.compute_delta(df_latest, df_prev)
            result['has_previous'] = True
        
        return result


# ============================================================
# M2: 宏观情绪引擎
# ============================================================

class MacroEngine:
    KEY_INDICES = ['sh000001', 'sz399001', 'sz399006', 'sh000688', 
                   'sh000016', 'sh000300', 'sh000905', 'sh000852']
    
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
                })
        
        s = df_stock['change_pct']
        total = len(s)
        sentiment = {
            'total': total,
            'up': int((s > 0).sum()),
            'down': int((s < 0).sum()),
            'limit_up': int((s >= 9.9).sum()),
            'limit_down': int((s <= -9.9).sum()),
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


# ============================================================
# M3: 板块雷达
# ============================================================

class SectorRadar:
    """板块雷达 - 基于收盘数据板块映射 + 实时涨跌幅"""
    
    def __init__(self):
        self.sector_cache: Dict[str, List[str]] = {}
        self._load_sector_cache()
    
    def _load_sector_cache(self):
        """从收盘数据加载板块映射缓存（只含个股）"""
        cache_file = Path("/mnt/agents/output/market_data/cache/sector_mapping.pkl")
        if cache_file.exists():
            try:
                df = pd.read_pickle(cache_file)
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
            except Exception as e:
                print(f"[SectorRadar] 缓存加载失败: {e}")
    
    def analyze(self, data: Dict, top_n: int = 15) -> Dict:
        df_stock = data.get('df_stock')
        if df_stock is None or len(df_stock) == 0:
            return {'top_sectors': [], 'bottom_sectors': [], 'alerts': []}
        
        # 使用缓存的板块映射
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


# ============================================================
# M4: 异动探测器
# ============================================================

class AbnormalDetector:
    def detect(self, data: Dict) -> Dict:
        df_stock = data.get('df_stock')
        delta = data.get('delta')
        
        signals = {'炸板': [], '跳水': [], '拉升': [], '放量': [], '地天板': [], '天地板': []}
        
        if df_stock is None:
            return signals
        
        # 炸板: 涨跌幅5-9.9% + 高换手
        zhaban = df_stock[(df_stock['change_pct'] >= 5) & (df_stock['change_pct'] < 9.9) &
                          (df_stock['turnover'] > 5)]
        for _, row in zhaban.head(10).iterrows():
            signals['炸板'].append({
                'name': row['name'], 'code': row['_raw_code'],
                'change': round(float(row['change_pct']), 2),
                'turnover': round(float(row['turnover']), 2)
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
        
        # 天地板/地天板 (振幅>18%)
        dtb = df_stock[df_stock['amplitude'] >= 18]
        for _, row in dtb.head(5).iterrows():
            signals['地天板'].append({
                'name': row['name'], 'code': row['_raw_code'],
                'change': round(float(row['change_pct']), 2),
                'amplitude': round(float(row['amplitude']), 2)
            })
        
        return signals


# ============================================================
# M5: 技术指标引擎
# ============================================================

class TechEngine:
    def __init__(self, config: IntradayConfig):
        self.config = config
        self.cache: Dict[str, Dict] = {}
        self.cache_time: Dict[str, float] = {}
    
    def _get_from_cache(self, code: str) -> Optional[Dict]:
        if code in self.cache:
            if time.time() - self.cache_time.get(code, 0) < self.config.tech_cache_ttl:
                return self.cache[code]
        return None
    
    def _save_to_cache(self, code: str, data: Dict):
        self.cache[code] = data
        self.cache_time[code] = time.time()
    
    def calculate(self, df_stock: pd.DataFrame, codes: Optional[List[str]] = None) -> Dict[str, Dict]:
        results = {}
        if codes is None:
            codes = df_stock['_raw_code'].tolist()[:100]
        
        try:
            from easy_tdx import get_k_data, MACD, KDJ, RSI, BOLL
            has_tdx = True
        except ImportError:
            has_tdx = False
        
        for code in codes:
            cached = self._get_from_cache(code)
            if cached:
                results[code] = cached
                continue
            
            tech = {'code': code, 'has_data': False}
            
            if has_tdx:
                try:
                    k_data = get_k_data(code, count=30)
                    if k_data is not None and len(k_data) >= 20:
                        close = k_data['close'].values
                        high = k_data['high'].values
                        low = k_data['low'].values
                        
                        dif, dea, macd_hist = MACD(close)
                        tech['macd'] = {
                            'dif': round(float(dif[-1]), 3),
                            'dea': round(float(dea[-1]), 3),
                            'hist': round(float(macd_hist[-1]), 3),
                            'signal': '金叉' if dif[-1] > dea[-1] and dif[-2] <= dea[-2] else 
                                     '死叉' if dif[-1] < dea[-1] and dif[-2] >= dea[-2] else '无'
                        }
                        
                        k, d, j = KDJ(high, low, close)
                        tech['kdj'] = {
                            'k': round(float(k[-1]), 2),
                            'd': round(float(d[-1]), 2),
                            'j': round(float(j[-1]), 2),
                            'signal': '超买' if j[-1] > 80 else '超卖' if j[-1] < 20 else '中性'
                        }
                        
                        rsi6 = RSI(close, N=6)
                        tech['rsi'] = {
                            'rsi6': round(float(rsi6[-1]), 2),
                            'signal': '超买' if rsi6[-1] > 80 else '超卖' if rsi6[-1] < 20 else '中性'
                        }
                        
                        upper, middle, lower = BOLL(close)
                        tech['boll'] = {
                            'upper': round(float(upper[-1]), 2),
                            'middle': round(float(middle[-1]), 2),
                            'lower': round(float(lower[-1]), 2),
                            'position': round((close[-1] - lower[-1]) / (upper[-1] - lower[-1]) * 100, 1) if upper[-1] != lower[-1] else 50
                        }
                        
                        tech['has_data'] = True
                except Exception as e:
                    tech['error'] = str(e)
            
            # 基础数据
            row = df_stock[df_stock['_raw_code'] == code]
            if len(row) > 0:
                r = row.iloc[0]
                tech['price'] = round(float(r['price']), 2) if pd.notna(r['price']) else 0
                tech['change_pct'] = round(float(r['change_pct']), 2) if pd.notna(r['change_pct']) else 0
                tech['turnover'] = round(float(r['turnover']), 2) if pd.notna(r['turnover']) else 0
                tech['volume_ratio'] = round(float(r['volume_ratio']), 2) if pd.notna(r['volume_ratio']) else 0
            
            self._save_to_cache(code, tech)
            results[code] = tech
        
        return results


# ============================================================
# M6: 趋势预判器
# ============================================================

class TrendPredictor:
    def predict(self, macro: Dict, sector: Dict, abnormal: Dict, phase: str) -> Dict:
        sentiment = macro.get('sentiment', {})
        indices = macro.get('indices', [])
        
        sh_change = next((i['change_pct'] for i in indices if i['code'] == 'sh000001'), 0)
        cy_change = next((i['change_pct'] for i in indices if i['code'] == 'sz399006'), 0)
        
        up_ratio = sentiment.get('up_ratio', 50)
        limit_up = sentiment.get('limit_up', 0)
        limit_down = sentiment.get('limit_down', 0)
        
        top_sectors = sector.get('top_sectors', [])
        alerts = sector.get('alerts', [])
        
        predictions = {
            'phase': phase,
            'market_tone': '',
            'style_bias': macro.get('style', '均衡'),
            'main_sector': top_sectors[0]['concept'] if top_sectors else '无明确主线',
            'risk_level': '低',
            'opportunity': [],
            'warning': []
        }
        
        if phase == 'morning_open':
            if sh_change > 0.5 and up_ratio > 60:
                predictions['market_tone'] = '强势开盘'
                predictions['opportunity'].append('关注主线板块龙头')
            elif sh_change < -0.5 and up_ratio < 40:
                predictions['market_tone'] = '弱势开盘'
                predictions['warning'].append('控制仓位，等待企稳')
            else:
                predictions['market_tone'] = '震荡开盘'
                predictions['opportunity'].append('观察板块轮动')
        
        elif phase == 'morning_track':
            if limit_up > 50:
                predictions['market_tone'] = '情绪过热'
                predictions['warning'].append('涨停过多，警惕分化')
            elif len(alerts) > 3:
                predictions['market_tone'] = '板块活跃'
                predictions['opportunity'].append(f"关注异动板块: {', '.join([a['concept'] for a in alerts[:3]])}")
            else:
                predictions['market_tone'] = '结构性行情'
        
        elif phase == 'afternoon_track':
            if sh_change > 0 and cy_change > sh_change:
                predictions['market_tone'] = '成长风格占优'
                predictions['opportunity'].append('关注创业板/科创板机会')
            elif sh_change > 0 and cy_change < 0:
                predictions['market_tone'] = '蓝筹护盘'
                predictions['warning'].append('中小盘承压')
            else:
                predictions['market_tone'] = '午后震荡'
        
        elif phase == 'afternoon_close':
            if limit_up > 80:
                predictions['market_tone'] = '情绪高潮'
                predictions['warning'].append('明日分化概率大，不追高')
            elif abnormal.get('拉升', []):
                predictions['market_tone'] = '尾盘偷袭'
                predictions['opportunity'].append('尾盘拉升标的可能有消息')
            elif abnormal.get('跳水', []):
                predictions['market_tone'] = '尾盘跳水'
                predictions['warning'].append('恐慌盘涌出，明日可能低开')
            else:
                predictions['market_tone'] = '平稳收盘'
        
        if limit_down > 20 or sh_change < -1:
            predictions['risk_level'] = '高'
        elif limit_down > 10 or sh_change < -0.5:
            predictions['risk_level'] = '中'
        else:
            predictions['risk_level'] = '低'
        
        return predictions


# ============================================================
# M7: 信号聚合器
# ============================================================

class SignalAggregator:
    def aggregate(self, macro: Dict, sector: Dict, abnormal: Dict, 
                  tech: Dict, trend: Dict) -> List[Dict]:
        signals = []
        sentiment = macro.get('sentiment', {})
        
        if sentiment.get('limit_down', 0) > 30:
            signals.append({
                'priority': '紧急', 'type': '风险',
                'content': f"跌停家数达{sentiment['limit_down']}只，恐慌情绪蔓延",
                'action': '减仓避险'
            })
        
        if sentiment.get('limit_up', 0) > 100:
            signals.append({
                'priority': '紧急', 'type': '机会',
                'content': f"涨停家数达{sentiment['limit_up']}只，情绪高潮",
                'action': '持股待涨，不追高'
            })
        
        for alert in sector.get('alerts', [])[:3]:
            signals.append({
                'priority': '重要', 'type': '板块',
                'content': f"【{alert['concept']}】板块异动，均涨{alert['avg_change']:+.2f}%，{alert['count']}只个股",
                'action': f"关注{alert['concept']}龙头"
            })
        
        for item in abnormal.get('炸板', [])[:3]:
            signals.append({
                'priority': '重要', 'type': '炸板',
                'content': f"【{item['name']}】炸板，涨幅{item['change']:+.2f}%，换手{item['turnover']:.1f}%",
                'action': '资金分歧，观望'
            })
        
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
        
        for opp in trend.get('opportunity', [])[:2]:
            signals.append({
                'priority': '关注', 'type': '预判',
                'content': opp,
                'action': '跟踪观察'
            })
        
        for warn in trend.get('warning', [])[:2]:
            signals.append({
                'priority': '关注', 'type': '预警',
                'content': warn,
                'action': '谨慎操作'
            })
        
        return signals


# ============================================================
# 主分析器
# ============================================================

class IntradayAnalyzer:
    def __init__(self, config: Optional[IntradayConfig] = None):
        self.config = config or IntradayConfig()
        self.loader = IntradayDataLoader(self.config)
        self.macro = MacroEngine()
        self.sector = SectorRadar()
        self.abnormal = AbnormalDetector()
        self.tech = TechEngine(self.config)
        self.trend = TrendPredictor()
        self.aggregator = SignalAggregator()
        Path(self.config.report_dir).mkdir(parents=True, exist_ok=True)
    
    def analyze(self, trade_date: Optional[str] = None) -> Dict:
        start_time = time.time()
        
        if trade_date is None:
            trade_date = get_trade_date()
        
        phase = get_current_phase()
        
        t0 = time.time()
        paths = get_latest_snapshots(trade_date, n=2)
        if not paths:
            return {'error': 'No snapshots found'}
        
        data = self.loader.load_for_analysis(paths)
        load_time = time.time() - t0
        
        t0 = time.time()
        macro_result = self.macro.analyze(data)
        macro_time = time.time() - t0
        
        t0 = time.time()
        sector_result = self.sector.analyze(data)
        sector_time = time.time() - t0
        
        t0 = time.time()
        abnormal_result = self.abnormal.detect(data)
        abnormal_time = time.time() - t0
        
        t0 = time.time()
        active_codes = data.get('active_pool', pd.DataFrame())['_raw_code'].tolist()[:50]
        tech_result = self.tech.calculate(data.get('df_stock', pd.DataFrame()), active_codes)
        tech_time = time.time() - t0
        
        t0 = time.time()
        trend_result = self.trend.predict(macro_result, sector_result, abnormal_result, phase)
        trend_time = time.time() - t0
        
        t0 = time.time()
        signals = self.aggregator.aggregate(macro_result, sector_result, abnormal_result, tech_result, trend_result)
        agg_time = time.time() - t0
        
        total_time = time.time() - start_time
        
        return {
            'trade_date': trade_date,
            'snapshot_time': data.get('latest_time', 0),
            'phase': phase,
            'macro': macro_result,
            'sector': sector_result,
            'abnormal': abnormal_result,
            'tech': tech_result,
            'trend': trend_result,
            'signals': signals,
            'performance': {
                'total_time': round(total_time, 3),
                'load_time': round(load_time, 3),
                'macro_time': round(macro_time, 3),
                'sector_time': round(sector_time, 3),
                'abnormal_time': round(abnormal_time, 3),
                'tech_time': round(tech_time, 3),
                'trend_time': round(trend_time, 3),
                'agg_time': round(agg_time, 3),
                'active_pool_size': len(data.get('active_pool', []))
            }
        }
    
    def generate_report(self, results: Dict) -> str:
        ts = results.get('snapshot_time', 0)
        ts_str = format_snapshot_time(ts)
        trade_date = results.get('trade_date', '')
        
        report_path = f"{self.config.report_dir}/intraday_report_{trade_date}_{ts}.md"
        
        perf = results.get('performance', {})
        macro = results.get('macro', {})
        sector = results.get('sector', {})
        abnormal = results.get('abnormal', {})
        trend = results.get('trend', {})
        signals = results.get('signals', [])
        
        lines = [
            f"# 盘中分析报告 {trade_date[:4]}-{trade_date[4:6]}-{trade_date[6:8]} {ts_str}",
            "",
            f"**交易时段**: {results.get('phase', 'unknown')} | **分析耗时**: {perf.get('total_time', 0)}s | **活跃池**: {perf.get('active_pool_size', 0)}只",
            "",
            "---",
            "",
            "## 实时信号",
            "",
        ]
        
        for sig in signals[:15]:
            emoji = {"紧急": "🔴", "重要": "🟠", "关注": "🟡"}.get(sig['priority'], "⚪")
            lines.append(f"{emoji} **[{sig['priority']}]** {sig['type']}: {sig['content']}")
            lines.append(f"   → 建议: {sig['action']}")
            lines.append("")
        
        lines.extend(["---", "", "## 宏观情绪", ""])
        
        sentiment = macro.get('sentiment', {})
        lines.append(f"- 涨跌比: {sentiment.get('up', 0)}:{sentiment.get('down', 0)} (上涨率{sentiment.get('up_ratio', 0)}%)")
        lines.append(f"- 涨停: {sentiment.get('limit_up', 0)}只 | 跌停: {sentiment.get('limit_down', 0)}只")
        lines.append(f"- 平均涨跌: {sentiment.get('avg_change', 0):+.2f}% | 中位数: {sentiment.get('median_change', 0):+.2f}%")
        lines.append(f"- 风格: {macro.get('style', 'N/A')}")
        lines.append("")
        
        lines.append("| 指数 | 涨跌 | 状态 |")
        lines.append("|:-----|-----:|:-----|")
        for idx in macro.get('indices', []):
            status = "🔴涨" if idx['change_pct'] > 0 else "🟢跌" if idx['change_pct'] < 0 else "⚪平"
            lines.append(f"| {idx['name']} | {idx['change_pct']:+.2f}% | {status} |")
        lines.append("")
        
        lines.extend(["---", "", "## 板块雷达", "", "### 强势板块TOP10", "",
                      "| 板块 | 平均涨跌 | 个股数 | 最强 |",
                      "|:-----|---------:|-------:|-----:|"])
        
        for item in sector.get('top_sectors', [])[:10]:
            lines.append(f"| {item['concept']} | {item['avg_change']:+.2f}% | {item['count']} | {item['max_change']:+.2f}% |")
        
        lines.extend(["", "### 异动板块", ""])
        for alert in sector.get('alerts', [])[:5]:
            lines.append(f"- 🚨 **{alert['concept']}**: 均涨{alert['avg_change']:+.2f}%，{alert['count']}只个股")
        lines.append("")
        
        lines.extend(["---", "", "## 异动个股", ""])
        
        for sig_type in ['炸板', '拉升', '跳水', '放量']:
            items = abnormal.get(sig_type, [])
            if items:
                lines.append(f"### {sig_type} ({len(items)}只)")
                lines.append("")
                for item in items[:5]:
                    if sig_type == '炸板':
                        lines.append(f"- {item['name']} ({item['code']}): {item['change']:+.2f}%, 换手{item['turnover']:.1f}%")
                    elif sig_type in ['拉升', '跳水']:
                        lines.append(f"- {item.get('name', item['code'])}: {item.get('change_delta', 0):+.2f}% (现{item.get('current', 0):+.2f}%)")
                    else:
                        lines.append(f"- {item['name']} ({item['code']}): 量比{item['volume_ratio']:.1f}, {item['change']:+.2f}%")
                lines.append("")
        
        lines.extend(["---", "", "## 趋势预判", "",
                      f"**市场定调**: {trend.get('market_tone', 'N/A')}",
                      f"**风险等级**: {trend.get('risk_level', 'N/A')}",
                      f"**主线板块**: {trend.get('main_sector', 'N/A')}", ""])
        
        if trend.get('opportunity'):
            lines.append("**机会**: ")
            for opp in trend['opportunity']:
                lines.append(f"- ✅ {opp}")
            lines.append("")
        
        if trend.get('warning'):
            lines.append("**风险**: ")
            for warn in trend['warning']:
                lines.append(f"- ⚠️ {warn}")
            lines.append("")
        
        lines.extend(["---", "", "## 性能指标", "",
                      f"- 总耗时: {perf.get('total_time', 0)}s",
                      f"- 数据加载: {perf.get('load_time', 0)}s",
                      f"- 宏观分析: {perf.get('macro_time', 0)}s",
                      f"- 板块雷达: {perf.get('sector_time', 0)}s",
                      f"- 异动探测: {perf.get('abnormal_time', 0)}s",
                      f"- 技术指标: {perf.get('tech_time', 0)}s",
                      f"- 趋势预判: {perf.get('trend_time', 0)}s",
                      f"- 信号聚合: {perf.get('agg_time', 0)}s",
                      "",
                      "---",
                      "",
                      "*IntradayAnalyzer v1.0 | 每15分钟自动分析*"])
        
        report_text = "\n".join(lines)
        Path(report_path).write_text(report_text, encoding='utf-8')
        return report_path
    
    def run(self, trade_date: Optional[str] = None) -> str:
        print(f"\n{'='*60}")
        print(f"IntradayAnalyzer v1.0")
        print(f"{'='*60}")
        
        results = self.analyze(trade_date)
        
        if 'error' in results:
            print(f"错误: {results['error']}")
            return ""
        
        report_path = self.generate_report(results)
        
        perf = results['performance']
        print(f"\n分析完成!")
        print(f"  交易日期: {results['trade_date']}")
        print(f"  快照时间: {results['snapshot_time']}")
        print(f"  交易时段: {results['phase']}")
        print(f"  总耗时:   {perf['total_time']}s")
        print(f"  活跃池:   {perf['active_pool_size']}只")
        print(f"  信号数:   {len(results['signals'])}")
        print(f"\n报告已保存: {report_path}")
        
        return report_path


if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description='IntradayAnalyzer - 盘中实时分析')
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
