# -*- coding: utf-8 -*-
"""情绪量化分析模块 - 集成 markets.py 精确涨跌停规则"""
import pandas as pd
import numpy as np
from typing import Dict, Any, Optional
from ..core.base_module import BaseAnalysisModule, AnalysisResult


class SentimentModule(BaseAnalysisModule):
    """市场情绪量化：涨跌停、涨跌分布、恐慌贪婪指数、三交易所独立统计"""
    MODULE_NAME = "sentiment"
    MODULE_DESC = "市场情绪量化分析"
    VERSION = "2.1.0"

    DEFAULT_CONFIG = {
        "use_exact_limit": True,
        "use_pytdx_market_stat": True,  # 新增：优先使用 pytdx 官方市场统计
    }

    def _get_market_stats(self) -> Dict[str, int]:
        """通过 DataProvider 获取官方市场统计（L4 pytdx）"""
        if not self.config.get("use_pytdx_market_stat", True):
            return {}
        try:
            import sys
            sys.path.insert(0, '/mnt/agents/output')
            from market_analyzer.data.data_provider import DataProvider
            provider = DataProvider(enable_online=False, enable_pytdx=True)
            df = provider.get_market_stat()
            if not df.empty:
                result = {}
                for col in df.columns:
                    val = df[col].iloc[0]
                    if pd.notna(val):
                        result[col] = int(val) if isinstance(val, (int, float, np.integer)) else val
                return result
        except Exception as e:
            print(f"[Sentiment] 获取 pytdx 市场统计失败: {e}")
        return {}

    def analyze(self, df: pd.DataFrame, context: Optional[Dict[str, Any]] = None) -> AnalysisResult:
        stock_df = self.pre_process(df)
        data = {}
        signals = []

        n_total = len(stock_df)
        if n_total == 0:
            return AnalysisResult(self.MODULE_NAME, {}, "无股票数据", [])

        # ── 优先尝试 pytdx 官方市场统计 ──
        market_stats = self._get_market_stats()
        use_official = bool(market_stats) and 'up_count' in market_stats

        if use_official:
            up = market_stats.get('up_count', 0)
            down = market_stats.get('down_count', 0)
            flat = market_stats.get('flat_count', 0)
            limit_up_exact = market_stats.get('limit_up_count', 0)
            limit_down_exact = market_stats.get('limit_down_count', 0)
            limit_up_approx = limit_up_exact
            limit_down_approx = limit_down_exact
            board_limit = {}
            data['data_source'] = 'pytdx_market_stat'
        else:
            # ── 1. 全市场涨跌家数统计（自行计算） ──
            up = len(stock_df[stock_df['涨跌幅'] > 0])
            down = len(stock_df[stock_df['涨跌幅'] < 0])
            flat = n_total - up - down
            data['data_source'] = 'self_calculated'

            # ── 2. 精确涨跌停统计（使用 markets.py 规则） ──
            if self.config['use_exact_limit'] and '涨跌停幅度' in stock_df.columns:
                limit_up_exact = stock_df['精确涨停'].sum() if '精确涨停' in stock_df.columns else 0
                limit_down_exact = stock_df['精确跌停'].sum() if '精确跌停' in stock_df.columns else 0

                board_limit = {}
                for board in ['主板', '创业板', '科创板', '北交所']:
                    subset = stock_df[stock_df['板块'] == board] if '板块' in stock_df.columns else pd.DataFrame()
                    if len(subset) == 0:
                        continue
                    up_cnt = subset['精确涨停'].sum() if '精确涨停' in subset.columns else 0
                    down_cnt = subset['精确跌停'].sum() if '精确跌停' in subset.columns else 0
                    board_limit[board] = {'up': int(up_cnt), 'down': int(down_cnt), 'total': len(subset)}

                limit_up_approx = len(stock_df[stock_df['涨跌幅'] >= 9.0])
                limit_down_approx = len(stock_df[stock_df['涨跌幅'] <= -9.0])
            else:
                limit_up_exact = len(stock_df[stock_df['涨跌幅'] >= 9.5])
                limit_down_exact = len(stock_df[stock_df['涨跌幅'] <= -9.5])
                limit_up_approx = limit_up_exact
                limit_down_approx = limit_down_exact
                board_limit = {}

        # ── 3. 三交易所独立统计 ──
        exchange_stats = {}
        if '交易所' in stock_df.columns:
            for ex_name in ['沪市', '深市', '北交所']:
                subset = stock_df[stock_df['交易所'] == ex_name]
                if len(subset) == 0:
                    continue
                exchange_stats[ex_name] = {
                    'count': len(subset),
                    'up': len(subset[subset['涨跌幅'] > 0]),
                    'down': len(subset[subset['涨跌幅'] < 0]),
                    'avg_change': round(subset['涨跌幅'].mean(), 2),
                    'median_change': round(subset['涨跌幅'].median(), 2),
                    '成交额(亿)': round(subset['成交额(亿)'].sum(), 2),
                    '涨停价': int(subset['精确涨停'].sum()) if '精确涨停' in subset.columns else 0,
                    '跌停价': int(subset['精确跌停'].sum()) if '精确跌停' in subset.columns else 0,
                }

        # ── 4. 涨跌分布直方图 ──
        bins = [-float('inf'), -10, -7, -5, -3, 0, 3, 5, 7, 10, float('inf')]
        labels = ['<-10%', '-10~-7%', '-7~-5%', '-5~-3%', '-3~0%', '0~3%', '3~5%', '5~7%', '7~10%', '>10%']
        stock_df['涨跌区间'] = pd.cut(stock_df['涨跌幅'], bins=bins, labels=labels)
        dist = stock_df['涨跌区间'].value_counts().sort_index().to_dict()

        # ── 5. 情绪指数（1-10分，5为中性） ──
        up_ratio = up / n_total
        limit_ratio = limit_up_approx / max(limit_down_approx, 1)
        median_chg = stock_df['涨跌幅'].median()
        big_drop_ratio = len(stock_df[stock_df['涨跌幅'] < -5]) / n_total

        f1 = up_ratio
        f2 = min(limit_ratio / 3, 1.0) if limit_ratio < 3 else 1.0
        f3 = (median_chg + 10) / 20
        f3 = max(0, min(1, f3))
        f4 = 1 - big_drop_ratio

        sentiment_score = (f1 * 0.3 + f2 * 0.3 + f3 * 0.2 + f4 * 0.2) * 10
        sentiment_score = max(1, min(10, sentiment_score))

        if sentiment_score >= 8:
            mood = "贪婪"
        elif sentiment_score >= 6:
            mood = "乐观"
        elif sentiment_score >= 4:
            mood = "中性"
        elif sentiment_score >= 2:
            mood = "恐慌"
        else:
            mood = "极度恐慌"

        data = {
            'up_count': int(up),
            'down_count': int(down),
            'flat_count': int(flat),
            'limit_up_exact': int(limit_up_exact),
            'limit_down_exact': int(limit_down_exact),
            'limit_up_approx': int(limit_up_approx),
            'limit_down_approx': int(limit_down_approx),
            'up_down_ratio': round(up / max(down, 1), 2),
            'median_change': round(median_chg, 2),
            'mean_change': round(stock_df['涨跌幅'].mean(), 2),
            'distribution': dist,
            'sentiment_score': round(sentiment_score, 2),
            'mood': mood,
            'board_limit': board_limit,
            'exchange_stats': exchange_stats,
        }

        # ── 6. 信号生成 ──
        if limit_down_approx > limit_up_approx * 3:
            signals.append(f"跌停家数({limit_down_approx})远超涨停({limit_up_approx})，情绪冰点")
        if sentiment_score < 3:
            signals.append(f"恐慌贪婪指数{sentiment_score:.1f}分，进入极度恐慌区间")
        if big_drop_ratio > 0.3:
            signals.append(f"大跌(>5%)个股占比{big_drop_ratio*100:.1f}%，恐慌盘涌出")

        # 三交易所差异信号
        if exchange_stats:
            sz_avg = exchange_stats.get('深市', {}).get('avg_change', 0)
            sh_avg = exchange_stats.get('沪市', {}).get('avg_change', 0)
            if sz_avg < sh_avg - 2:
                signals.append(f"深市({sz_avg:.2f}%)显著弱于沪市({sh_avg:.2f}%)，创业板/科创板拖累")

        summary = f"情绪{data['mood']}({data['sentiment_score']:.1f}分)，涨{up}/跌{down}，精确涨停{limit_up_exact}/跌停{limit_down_exact}"

        # 表格
        dist_df = pd.DataFrame(list(dist.items()), columns=['区间', '家数'])
        dist_df['占比'] = (dist_df['家数'] / n_total * 100).round(1).astype(str) + '%'

        tables = {"涨跌分布": dist_df}

        # 三交易所对比表
        if exchange_stats:
            ex_df = pd.DataFrame([
                {
                    '交易所': k,
                    '个股数': v['count'],
                    '上涨': v['up'],
                    '下跌': v['down'],
                    '平均涨跌': f"{v['avg_change']:+.2f}%",
                    '中位数': f"{v['median_change']:+.2f}%",
                    '成交额(亿)': v['成交额(亿)'],
                    '涨停': v['涨停价'],
                    '跌停': v['跌停价'],
                }
                for k, v in exchange_stats.items()
            ])
            tables['三交易所对比'] = ex_df

        # 板块涨跌停表
        if board_limit:
            board_df = pd.DataFrame([
                {
                    '板块': k,
                    '个股数': v['total'],
                    '涨停': v['up'],
                    '跌停': v['down'],
                }
                for k, v in board_limit.items()
            ])
            tables['板块涨跌停'] = board_df

        return AnalysisResult(self.MODULE_NAME, data, summary, signals, tables)
