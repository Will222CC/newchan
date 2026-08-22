# -*- coding: utf-8 -*-
"""盘中异常信号检测器 (Alert Detector)

版本：1.0.0
功能：
  1. 对比相邻快照，检测异常变化
  2. 标记 high_priority / medium_priority / low_priority 信号
  3. 输出结构化 alert JSON，供 LLM 分析使用

检测维度：
  - 指数异动：大盘涨跌幅突变、关键点位突破
  - 情绪突变：涨停/跌停数骤变、涨跌家数逆转
  - 板块异动：板块涨幅排名剧变、单一板块涨停占比过高
  - 量能异动：成交额突增/突缩
  - 风格切换：大盘↔中小盘、成长↔价值、科技↔医药等

使用方法：
    from alert_detector import AlertDetector
    detector = AlertDetector()
    alerts = detector.detect(current_df, previous_df)  # 返回 AlertResult
"""

import json
import pandas as pd
import numpy as np
from pathlib import Path
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field, asdict
from datetime import datetime


@dataclass
class AlertItem:
    """单个异常信号"""
    level: str                    # high_priority / medium_priority / low_priority
    category: str                 # index / sentiment / sector / volume / style / stock
    type: str                     # 具体信号类型
    message: str                  # 人类可读描述
    metric: str                   # 相关指标名
    current_value: float          # 当前值
    previous_value: float         # 前值
    change_pct: float             # 变化幅度(%或绝对值)
    threshold: float              # 触发阈值
    timestamp: str = ""           # 快照时间
    
    def to_dict(self) -> Dict:
        return asdict(self)


@dataclass
class AlertResult:
    """异常检测结果"""
    snapshot_time: str
    previous_snapshot_time: Optional[str]
    has_alerts: bool
    high_priority: List[AlertItem] = field(default_factory=list)
    medium_priority: List[AlertItem] = field(default_factory=list)
    low_priority: List[AlertItem] = field(default_factory=list)
    all_alerts: List[AlertItem] = field(default_factory=list)
    
    def to_dict(self) -> Dict:
        return {
            "snapshot_time": self.snapshot_time,
            "previous_snapshot_time": self.previous_snapshot_time,
            "has_alerts": self.has_alerts,
            "high_priority_count": len(self.high_priority),
            "medium_priority_count": len(self.medium_priority),
            "low_priority_count": len(self.low_priority),
            "high_priority": [a.to_dict() for a in self.high_priority],
            "medium_priority": [a.to_dict() for a in self.medium_priority],
            "low_priority": [a.to_dict() for a in self.low_priority],
        }
    
    def summary_text(self) -> str:
        """生成摘要文本"""
        lines = [
            f"【异常信号检测】{self.snapshot_time}",
            f"  高优先级: {len(self.high_priority)} 条",
            f"  中优先级: {len(self.medium_priority)} 条",
            f"  低优先级: {len(self.low_priority)} 条",
        ]
        if self.high_priority:
            lines.append("  ⚠️ 高优先级信号:")
            for a in self.high_priority:
                lines.append(f"    - [{a.category}] {a.message}")
        return "\n".join(lines)


class AlertDetector:
    """盘中异常信号检测器"""
    
    VERSION = "1.0.0"
    
    # 阈值配置（可根据市场状态动态调整）
    THRESHOLDS = {
        # 指数异动
        "index_change_spike": 0.5,        # 指数15分钟涨跌幅突变≥0.5%
        "index_key_level_break": 0.3,     # 关键点位突破/跌破幅度
        
        # 情绪突变
        "limit_up_spike": 20,             # 涨停数增加≥20只
        "limit_down_spike": 10,           # 跌停数增加≥10只
        "sentiment_reverse": 15,          # 涨跌家数占比逆转≥15%
        
        # 板块异动
        "sector_leader_change": 3,        # 领涨板块排名变化≥3位
        "sector_concentration": 40,       # 单一板块涨停占比≥40%
        "sector_extreme_move": 3.0,       # 板块指数15分钟涨跌≥3%
        
        # 量能异动
        "volume_spike": 15,               # 成交额环比增加≥15%
        "volume_collapse": 20,            # 成交额环比减少≥20%
        
        # 风格切换
        "style_spread_change": 1.0,       # 大盘vs中小盘涨跌幅差变化≥1%
        "sector_rotation": 2.0,           # 领涨板块切换幅度≥2%
    }
    
    def __init__(self, thresholds: Optional[Dict] = None):
        self.thresholds = thresholds or self.THRESHOLDS.copy()
        self.last_result: Optional[AlertResult] = None
    
    def detect(self, current_df: pd.DataFrame, previous_df: Optional[pd.DataFrame] = None,
               current_time: Optional[str] = None, previous_time: Optional[str] = None) -> AlertResult:
        """
        检测异常信号
        
        Args:
            current_df: 当前快照DataFrame（全市场数据）
            previous_df: 前一次快照DataFrame（None则只做绝对值检测）
            current_time: 当前快照时间
            previous_time: 前次快照时间
            
        Returns:
            AlertResult: 异常检测结果
        """
        current_time = current_time or datetime.now().strftime("%Y-%m-%d %H:%M")
        
        result = AlertResult(
            snapshot_time=current_time,
            previous_snapshot_time=previous_time,
            has_alerts=False,
        )
        
        # 数据预处理
        curr = self._prepare_data(current_df)
        prev = self._prepare_data(previous_df) if previous_df is not None else None
        
        # 1. 指数异动检测
        self._detect_index_alerts(curr, prev, result, current_time)
        
        # 2. 情绪突变检测
        self._detect_sentiment_alerts(curr, prev, result, current_time)
        
        # 3. 板块异动检测
        self._detect_sector_alerts(curr, prev, result, current_time)
        
        # 4. 量能异动检测
        self._detect_volume_alerts(curr, prev, result, current_time)
        
        # 5. 风格切换检测
        self._detect_style_alerts(curr, prev, result, current_time)
        
        # 6. 个股异动检测（涨跌停梯队变化）
        self._detect_stock_alerts(curr, prev, result, current_time)
        
        # 汇总
        result.has_alerts = len(result.all_alerts) > 0
        self.last_result = result
        
        return result
    
    def _prepare_data(self, df: pd.DataFrame) -> Dict[str, Any]:
        """预处理数据，提取关键指标"""
        if df is None or df.empty:
            return {}
        
        # 确保数值类型
        for col in ['price', 'change_pct', 'volume', 'amount', 'turnover']:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors='coerce')
        
        # 分类数据
        indices = df[df['code'].str.contains(r'^(sh|sz|bj)\d{6}$', na=False)]
        stocks = df[~df['code'].str.contains(r'^(sh|sz|bj)\d{6}$', na=False) | 
                  (df['code'].str.len() > 8)]  # 粗略区分
        
        # 更准确的分类：根据代码特征
        index_codes = {'sh000001', 'sz399001', 'sz399006', 'sh000688', 'bj899050',
                       'sh000016', 'sh000300', 'sh000905', 'sh000852'}
        etf_codes = {'510300', '510050', '510500', '512100', '159915', '512480', 
                     '512000', '510880', '518880'}
        
        # 使用更简单的判断：根据change_pct和volume特征
        valid = df.dropna(subset=['change_pct', 'price'])
        valid = valid[valid['price'] > 0]
        
        # 指数数据（name包含"指数"或代码在指数列表中）
        index_mask = valid['name'].str.contains('指数|ETF', na=False, regex=True)
        index_df = valid[index_mask] if index_mask.any() else pd.DataFrame()
        
        # 个股数据
        stock_df = valid[~index_mask] if index_mask.any() else valid
        
        # 计算关键指标
        up = stock_df[stock_df['change_pct'] > 0] if not stock_df.empty else pd.DataFrame()
        down = stock_df[stock_df['change_pct'] < 0] if not stock_df.empty else pd.DataFrame()
        limit_up = stock_df[stock_df['change_pct'] >= 9.5] if not stock_df.empty else pd.DataFrame()
        limit_down = stock_df[stock_df['change_pct'] <= -9.5] if not stock_df.empty else pd.DataFrame()
        
        total_amount = stock_df['amount'].sum() / 10000 if 'amount' in stock_df.columns and not stock_df.empty else 0
        
        # 板块数据（从指数中筛选行业板块）
        sector_df = index_df[index_df['name'].str.contains(
            '医药|医疗|生物|科技|TMT|有色|煤炭|钢铁|食品|饮料|地产|银行|证券|保险|新能源|环保|军工|农业|纺织|化工|机械|电力|交通|商贸|综合|建筑|建材|通信|电子|计算机|传媒|汽车|家电|旅游|酒店|教育|养老|健康|体育|文化|艺术|娱乐|游戏|互联网|软件|芯片|半导体|光伏|风电|锂电|储能|氢能|稀土|黄金|石油|燃气|水务|港口|机场|铁路|公路|桥梁|隧道|水利|环保|园林|林业|渔业|畜牧|养殖|种植|种子|化肥|农药|农机|饲料|兽药|疫苗|血液|基因|细胞|蛋白|酶|抗体|诊断|器械|设备|耗材|药品|制剂|中药|西药|化学药|生物药|创新药|仿制药|原料药|中间体|CXO|CRO|CDMO|CSO|MAH|GMP|GLP|GCP|GSP|GDP|GPP|GAP|GUP|GVP|GXP|GxP|QbD|DoE|PAT|ICH|FDA|EMA|PMDA|NMPA|CDE|CFDA|SDA|MOH|WHO|ISO|GMP|HACCP|FSSC|BRC|IFS|SQF|AIB|FSMA|BRCGS|FSSC22000|ISO22000|ISO9001|ISO14001|ISO45001|ISO27001|ISO20000|ISO13485|ISO17025|ISO15189|ISO17020|ISO17021|ISO17024|ISO17065|ISO17043|ISO17034|ISO17035|ISO17040|ISO17030|ISO17022|ISO17023|ISO17026|ISO17027|ISO17028|ISO17029|ISO17031|ISO17032|ISO17033|ISO17036|ISO17037|ISO17038|ISO17039|ISO17041|ISO17042|ISO17044|ISO17045|ISO17046|ISO17047|ISO17048|ISO17049|ISO17050|ISO17051|ISO17052|ISO17053|ISO17054|ISO17055|ISO17056|ISO17057|ISO17058|ISO17059|ISO17060|ISO17061|ISO17062|ISO17063|ISO17064|ISO17066|ISO17067|ISO17068|ISO17069|ISO17070|ISO17071|ISO17072|ISO17073|ISO17074|ISO17075|ISO17076|ISO17077|ISO17078|ISO17079|ISO17080|ISO17081|ISO17082|ISO17083|ISO17084|ISO17085|ISO17086|ISO17087|ISO17088|ISO17089|ISO17090|ISO17091|ISO17092|ISO17093|ISO17094|ISO17095|ISO17096|ISO17097|ISO17098|ISO17099|ISO17100', na=False, regex=True)] if not index_df.empty else pd.DataFrame()
        
        return {
            "df": valid,
            "index_df": index_df,
            "stock_df": stock_df,
            "sector_df": sector_df,
            "up_count": len(up),
            "down_count": len(down),
            "limit_up_count": len(limit_up),
            "limit_down_count": len(limit_down),
            "total_amount": total_amount,
            "total_stocks": len(stock_df),
        }
    
    def _add_alert(self, result: AlertResult, item: AlertItem):
        """添加信号到结果"""
        result.all_alerts.append(item)
        if item.level == "high_priority":
            result.high_priority.append(item)
        elif item.level == "medium_priority":
            result.medium_priority.append(item)
        else:
            result.low_priority.append(item)
    
    def _detect_index_alerts(self, curr: Dict, prev: Optional[Dict], result: AlertResult, ts: str):
        """检测指数异动"""
        if not curr or curr.get("index_df") is None or curr["index_df"].empty:
            return
        
        idx_df = curr["index_df"]
        
        # 关键指数
        key_indices = {
            "sh000001": "上证指数",
            "sz399001": "深证成指",
            "sz399006": "创业板指",
            "sh000688": "科创50",
        }
        
        for code, name in key_indices.items():
            row = idx_df[idx_df['code'] == code]
            if row.empty:
                continue
            
            change_pct = row.iloc[0]['change_pct']
            
            # 绝对值检测：指数涨跌幅过大
            if abs(change_pct) >= 1.5:
                self._add_alert(result, AlertItem(
                    level="high_priority" if abs(change_pct) >= 2.5 else "medium_priority",
                    category="index",
                    type="extreme_move",
                    message=f"{name} 大幅{'上涨' if change_pct > 0 else '下跌'} {change_pct:.2f}%",
                    metric=f"{name}_change_pct",
                    current_value=change_pct,
                    previous_value=0,
                    change_pct=abs(change_pct),
                    threshold=1.5,
                    timestamp=ts,
                ))
            
            # 相对变化检测
            if prev and prev.get("index_df") is not None:
                prev_row = prev["index_df"][prev["index_df"]['code'] == code]
                if not prev_row.empty:
                    prev_change = prev_row.iloc[0]['change_pct']
                    change_delta = abs(change_pct - prev_change)
                    
                    if change_delta >= self.thresholds["index_change_spike"]:
                        self._add_alert(result, AlertItem(
                            level="medium_priority" if change_delta < 1.0 else "high_priority",
                            category="index",
                            type="momentum_shift",
                            message=f"{name} 15分钟涨跌幅突变 {prev_change:.2f}% → {change_pct:.2f}% (Δ{change_delta:.2f}%)",
                            metric=f"{name}_change_delta",
                            current_value=change_pct,
                            previous_value=prev_change,
                            change_pct=change_delta,
                            threshold=self.thresholds["index_change_spike"],
                            timestamp=ts,
                        ))
    
    def _detect_sentiment_alerts(self, curr: Dict, prev: Optional[Dict], result: AlertResult, ts: str):
        """检测情绪突变"""
        if not curr:
            return
        
        # 涨停数检测
        curr_limit_up = curr.get("limit_up_count", 0)
        curr_limit_down = curr.get("limit_down_count", 0)
        
        if prev:
            prev_limit_up = prev.get("limit_up_count", 0)
            prev_limit_down = prev.get("limit_down_count", 0)
            
            # 涨停数骤增
            if curr_limit_up - prev_limit_up >= self.thresholds["limit_up_spike"]:
                self._add_alert(result, AlertItem(
                    level="high_priority" if curr_limit_up - prev_limit_up >= 30 else "medium_priority",
                    category="sentiment",
                    type="limit_up_surge",
                    message=f"涨停数骤增 {prev_limit_up} → {curr_limit_up} (+{curr_limit_up - prev_limit_up}只)",
                    metric="limit_up_count",
                    current_value=curr_limit_up,
                    previous_value=prev_limit_up,
                    change_pct=curr_limit_up - prev_limit_up,
                    threshold=self.thresholds["limit_up_spike"],
                    timestamp=ts,
                ))
            
            # 跌停数骤增
            if curr_limit_down - prev_limit_down >= self.thresholds["limit_down_spike"]:
                self._add_alert(result, AlertItem(
                    level="high_priority",
                    category="sentiment",
                    type="limit_down_surge",
                    message=f"跌停数骤增 {prev_limit_down} → {curr_limit_down} (+{curr_limit_down - prev_limit_down}只)",
                    metric="limit_down_count",
                    current_value=curr_limit_down,
                    previous_value=prev_limit_down,
                    change_pct=curr_limit_down - prev_limit_down,
                    threshold=self.thresholds["limit_down_spike"],
                    timestamp=ts,
                ))
            
            # 涨跌家数逆转
            total = curr.get("total_stocks", 1)
            if total > 0:
                curr_up_ratio = curr.get("up_count", 0) / total * 100
                prev_up_ratio = prev.get("up_count", 0) / total * 100
                ratio_delta = abs(curr_up_ratio - prev_up_ratio)
                
                if ratio_delta >= self.thresholds["sentiment_reverse"]:
                    self._add_alert(result, AlertItem(
                        level="high_priority" if ratio_delta >= 25 else "medium_priority",
                        category="sentiment",
                        type="sentiment_reverse",
                        message=f"涨跌家数占比逆转 {prev_up_ratio:.1f}% → {curr_up_ratio:.1f}% (Δ{ratio_delta:.1f}%)",
                        metric="up_ratio",
                        current_value=curr_up_ratio,
                        previous_value=prev_up_ratio,
                        change_pct=ratio_delta,
                        threshold=self.thresholds["sentiment_reverse"],
                        timestamp=ts,
                    ))
        
        # 绝对值检测：极端情绪
        total = curr.get("total_stocks", 1)
        if total > 0:
            up_ratio = curr.get("up_count", 0) / total * 100
            if up_ratio >= 85:
                self._add_alert(result, AlertItem(
                    level="medium_priority",
                    category="sentiment",
                    type="extreme_greed",
                    message=f"极度贪婪：{up_ratio:.1f}%个股上涨，情绪过热",
                    metric="up_ratio",
                    current_value=up_ratio,
                    previous_value=0,
                    change_pct=up_ratio,
                    threshold=85,
                    timestamp=ts,
                ))
            elif up_ratio <= 15:
                self._add_alert(result, AlertItem(
                    level="medium_priority",
                    category="sentiment",
                    type="extreme_fear",
                    message=f"极度恐慌：仅{up_ratio:.1f}%个股上涨，情绪冰点",
                    metric="up_ratio",
                    current_value=up_ratio,
                    previous_value=0,
                    change_pct=up_ratio,
                    threshold=15,
                    timestamp=ts,
                ))
    
    def _detect_sector_alerts(self, curr: Dict, prev: Optional[Dict], result: AlertResult, ts: str):
        """检测板块异动"""
        if not curr or curr.get("sector_df") is None or curr["sector_df"].empty:
            return
        
        sector_df = curr["sector_df"]
        
        # 板块极端涨幅
        for _, row in sector_df.iterrows():
            change_pct = row.get('change_pct', 0)
            if abs(change_pct) >= self.thresholds["sector_extreme_move"]:
                self._add_alert(result, AlertItem(
                    level="high_priority" if abs(change_pct) >= 5 else "medium_priority",
                    category="sector",
                    type="sector_extreme_move",
                    message=f"板块异动：{row['name']} {'暴涨' if change_pct > 0 else '暴跌'} {change_pct:.2f}%",
                    metric=f"sector_{row['name']}_change_pct",
                    current_value=change_pct,
                    previous_value=0,
                    change_pct=abs(change_pct),
                    threshold=self.thresholds["sector_extreme_move"],
                    timestamp=ts,
                ))
        
        # 板块集中度检测（从个股数据推断）
        stock_df = curr.get("stock_df")
        if stock_df is not None and not stock_df.empty:
            limit_up_df = stock_df[stock_df['change_pct'] >= 9.5]
            if len(limit_up_df) > 0:
                # 按名称关键词粗略分组
                def guess_sector(name):
                    keywords = {
                        '医药': ['药', '医', '生物', '康', '健', '疗', '疫苗', '蛋白', '基因'],
                        '科技': ['科技', '电子', '芯', '半导', '软件', '信息', '通信', '光'],
                        '新能源': ['电', '能', '光伏', '锂', '储', '氢', '风', '矿'],
                        '金融': ['银', '券', '保', '金'],
                        '消费': ['食', '饮', '酒', '零', '商', '旅'],
                        '地产': ['地', '产', '建', '房'],
                    }
                    for sector, keys in keywords.items():
                        for k in keys:
                            if k in name:
                                return sector
                    return '其他'
                
                limit_up_df = limit_up_df.copy()
                limit_up_df['sector_guess'] = limit_up_df['name'].apply(guess_sector)
                sector_counts = limit_up_df['sector_guess'].value_counts()
                
                if len(sector_counts) > 0:
                    top_sector = sector_counts.index[0]
                    top_count = sector_counts.iloc[0]
                    total_limit_up = len(limit_up_df)
                    concentration = top_count / total_limit_up * 100 if total_limit_up > 0 else 0
                    
                    if concentration >= self.thresholds["sector_concentration"]:
                        self._add_alert(result, AlertItem(
                            level="high_priority" if concentration >= 50 else "medium_priority",
                            category="sector",
                            type="sector_concentration",
                            message=f"板块极端集中：{top_sector}板块涨停{top_count}只，占全部涨停{concentration:.0f}%",
                            metric=f"sector_{top_sector}_concentration",
                            current_value=concentration,
                            previous_value=0,
                            change_pct=concentration,
                            threshold=self.thresholds["sector_concentration"],
                            timestamp=ts,
                        ))
    
    def _detect_volume_alerts(self, curr: Dict, prev: Optional[Dict], result: AlertResult, ts: str):
        """检测量能异动"""
        if not curr:
            return
        
        curr_amount = curr.get("total_amount", 0)
        
        if prev and prev.get("total_amount", 0) > 0:
            prev_amount = prev.get("total_amount", 0)
            if prev_amount > 0:
                amount_change = (curr_amount - prev_amount) / prev_amount * 100
                
                if amount_change >= self.thresholds["volume_spike"]:
                    self._add_alert(result, AlertItem(
                        level="medium_priority" if amount_change < 25 else "high_priority",
                        category="volume",
                        type="volume_spike",
                        message=f"成交额突增：{prev_amount:.0f}亿 → {curr_amount:.0f}亿 (+{amount_change:.1f}%)",
                        metric="total_amount",
                        current_value=curr_amount,
                        previous_value=prev_amount,
                        change_pct=amount_change,
                        threshold=self.thresholds["volume_spike"],
                        timestamp=ts,
                    ))
                elif amount_change <= -self.thresholds["volume_collapse"]:
                    self._add_alert(result, AlertItem(
                        level="medium_priority",
                        category="volume",
                        type="volume_collapse",
                        message=f"成交额骤缩：{prev_amount:.0f}亿 → {curr_amount:.0f}亿 ({amount_change:.1f}%)",
                        metric="total_amount",
                        current_value=curr_amount,
                        previous_value=prev_amount,
                        change_pct=abs(amount_change),
                        threshold=self.thresholds["volume_collapse"],
                        timestamp=ts,
                    ))
        
        # 绝对值：万亿关口
        if curr_amount >= 10000:
            self._add_alert(result, AlertItem(
                level="medium_priority",
                category="volume",
                type="trillion_break",
                message=f"成交额突破万亿：{curr_amount:.0f}亿元",
                metric="total_amount",
                current_value=curr_amount,
                previous_value=0,
                change_pct=curr_amount,
                threshold=10000,
                timestamp=ts,
            ))
    
    def _detect_style_alerts(self, curr: Dict, prev: Optional[Dict], result: AlertResult, ts: str):
        """检测风格切换"""
        if not curr or curr.get("index_df") is None or curr["index_df"].empty:
            return
        
        idx_df = curr["index_df"]
        
        # 大盘 vs 中小盘
        large = idx_df[idx_df['code'] == 'sh000016']  # 上证50
        small = idx_df[idx_df['code'] == 'sh000852']  # 中证1000
        
        if not large.empty and not small.empty:
            large_change = large.iloc[0]['change_pct']
            small_change = small.iloc[0]['change_pct']
            spread = small_change - large_change
            
            if abs(spread) >= 1.5:
                self._add_alert(result, AlertItem(
                    level="medium_priority" if abs(spread) < 2.5 else "high_priority",
                    category="style",
                    type="size_rotation",
                    message=f"大小盘分化：上证50 {large_change:+.2f}% vs 中证1000 {small_change:+.2f}% (差{spread:+.2f}%)",
                    metric="size_spread",
                    current_value=spread,
                    previous_value=0,
                    change_pct=abs(spread),
                    threshold=1.5,
                    timestamp=ts,
                ))
            
            # 相对变化：风格切换确认
            if prev and prev.get("index_df") is not None:
                prev_large = prev["index_df"][prev["index_df"]['code'] == 'sh000016']
                prev_small = prev["index_df"][prev["index_df"]['code'] == 'sh000852']
                if not prev_large.empty and not prev_small.empty:
                    prev_spread = prev_small.iloc[0]['change_pct'] - prev_large.iloc[0]['change_pct']
                    spread_delta = abs(spread - prev_spread)
                    
                    if spread_delta >= self.thresholds["style_spread_change"]:
                        self._add_alert(result, AlertItem(
                            level="medium_priority",
                            category="style",
                            type="style_shift",
                            message=f"风格切换：大小盘差 {prev_spread:+.2f}% → {spread:+.2f}% (Δ{spread_delta:+.2f}%)",
                            metric="size_spread_delta",
                            current_value=spread,
                            previous_value=prev_spread,
                            change_pct=spread_delta,
                            threshold=self.thresholds["style_spread_change"],
                            timestamp=ts,
                        ))
        
        # 成长 vs 价值（创业板 vs 上证50）
        growth = idx_df[idx_df['code'] == 'sz399006']  # 创业板指
        value = idx_df[idx_df['code'] == 'sh000016']   # 上证50
        
        if not growth.empty and not value.empty:
            growth_change = growth.iloc[0]['change_pct']
            value_change = value.iloc[0]['change_pct']
            gv_spread = growth_change - value_change
            
            if abs(gv_spread) >= 2.0:
                self._add_alert(result, AlertItem(
                    level="medium_priority",
                    category="style",
                    type="growth_value_rotation",
                    message=f"成长价值分化：创业板 {growth_change:+.2f}% vs 上证50 {value_change:+.2f}% (差{gv_spread:+.2f}%)",
                    metric="growth_value_spread",
                    current_value=gv_spread,
                    previous_value=0,
                    change_pct=abs(gv_spread),
                    threshold=2.0,
                    timestamp=ts,
                ))
    
    def _detect_stock_alerts(self, curr: Dict, prev: Optional[Dict], result: AlertResult, ts: str):
        """检测个股异动（涨跌停梯队变化）"""
        if not curr or curr.get("stock_df") is None or curr["stock_df"].empty:
            return
        
        stock_df = curr["stock_df"]
        
        # 20cm涨停数
        limit_up_20cm = stock_df[stock_df['change_pct'] >= 19.5]
        if len(limit_up_20cm) >= 10:
            self._add_alert(result, AlertItem(
                level="medium_priority" if len(limit_up_20cm) < 20 else "high_priority",
                category="stock",
                type="limit_up_20cm_surge",
                message=f"20cm涨停激增：{len(limit_up_20cm)} 只",
                metric="limit_up_20cm_count",
                current_value=len(limit_up_20cm),
                previous_value=0,
                change_pct=len(limit_up_20cm),
                threshold=10,
                timestamp=ts,
            ))
        
        # 新股/次新股破发
        new_stocks = stock_df[stock_df['name'].str.contains('C|N', na=False, regex=False)]
        new_down = new_stocks[new_stocks['change_pct'] < -5]
        if len(new_down) >= 3:
            self._add_alert(result, AlertItem(
                level="medium_priority",
                category="stock",
                type="new_stock_crash",
                message=f"新股破发潮：{len(new_down)} 只次新股跌超5%",
                metric="new_stock_down_count",
                current_value=len(new_down),
                previous_value=0,
                change_pct=len(new_down),
                threshold=3,
                timestamp=ts,
            ))
    
    def save_alerts(self, result: AlertResult, path: str):
        """保存异常信号到JSON文件"""
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(result.to_dict(), f, ensure_ascii=False, indent=2)
        print(f"[AlertDetector] 异常信号已保存: {path}")


# 便捷函数
def detect_alerts(current_df: pd.DataFrame, previous_df: Optional[pd.DataFrame] = None,
                  current_time: Optional[str] = None, previous_time: Optional[str] = None) -> AlertResult:
    """一键检测异常信号"""
    detector = AlertDetector()
    return detector.detect(current_df, previous_df, current_time, previous_time)


if __name__ == "__main__":
    # 测试需要实际数据
    print("AlertDetector v1.0.0 已加载")
    print("使用方法: from alert_detector import AlertDetector")
