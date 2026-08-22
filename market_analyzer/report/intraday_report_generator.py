# -*- coding: utf-8 -*-
"""盘中应对策略报告生成器

版本：1.0.0
功能：根据实时市场数据生成盘中应对策略报告（非盘后复盘）
"""
import pandas as pd
import numpy as np
from typing import Dict, Any, Optional, List
from datetime import datetime, time

from ..core.base_module import BaseAnalysisModule, AnalysisResult


class IntradayReportGenerator:
    """盘中应对策略报告生成器
    
    与盘后复盘报告的区别：
    - 输出"盘中应对策略"而非"明日策略"
    - 包含时间窗口策略（10:30/11:00/13:00/14:00关键节点）
    - 包含条件触发操作表（如果...则...格式）
    - 包含分时结构分析（开盘→当前的走势分解）
    - 包含实时仓位调整建议
    """
    
    VERSION = "1.0.0"
    
    def __init__(self, trade_date: str = None):
        self.trade_date = trade_date or datetime.now().strftime("%Y%m%d")
        self.sections = []
        self.current_time = datetime.now()
    
    def generate(self, results: dict, context: dict) -> str:
        """生成盘中应对策略报告"""
        self.sections = []
        
        # 提取各模块结果
        sentiment = context.get("sentiment", {})
        capital = context.get("capital_flow", {})
        sector = context.get("sector_rotation", {})
        index_tech = context.get("index_tech", {})
        
        # 1. 报告头
        self._add_header()
        
        # 2. 当前市场状态
        self._add_market_status(sentiment, capital, index_tech)
        
        # 3. 分时结构分析
        self._add_intraday_structure(index_tech)
        
        # 4. 板块资金流向
        self._add_sector_flow(sector, sentiment)
        
        # 5. 关键信号
        self._add_key_signals(results, context)
        
        # 6. 盘中应对策略（核心）
        self._add_intraday_strategy(sentiment, sector, index_tech)
        
        # 7. 观察清单
        self._add_watchlist(results, context)
        
        # 8. 报告尾
        self._add_footer()
        
        return "\n".join(self.sections)
    
    def _add_header(self):
        """添加报告头"""
        now_str = self.current_time.strftime("%Y-%m-%d %H:%M")
        self.sections.append("=" * 70)
        self.sections.append("A股盘中应对策略报告")
        self.sections.append(f"数据时间: {now_str}（盘中实时）")
        self.sections.append(f"报告类型: 盘中应对策略（非盘后复盘）")
        self.sections.append("=" * 70)
        self.sections.append("")
    
    def _add_market_status(self, sentiment: dict, capital: dict, index_tech: dict):
        """添加当前市场状态"""
        self.sections.append("━" * 70)
        self.sections.append("一、当前市场状态")
        self.sections.append("━" * 70)
        self.sections.append("")
        
        # 情绪数据
        up_count = sentiment.get("up_count", 0)
        down_count = sentiment.get("down_count", 0)
        limit_up = sentiment.get("limit_up_count", 0)
        limit_down = sentiment.get("limit_down_count", 0)
        score = sentiment.get("sentiment_score", 5)
        
        total = up_count + down_count
        up_ratio = up_count / total * 100 if total > 0 else 0
        
        self.sections.append(f"【市场情绪】")
        self.sections.append(f"  上涨: {up_count}只 ({up_ratio:.1f}%) | 下跌: {down_count}只")
        self.sections.append(f"  涨停: {limit_up}只 | 跌停: {limit_down}只")
        self.sections.append(f"  情绪评分: {score:.1f}/10")
        self.sections.append("")
        
        # 资金数据
        total_amount = capital.get("total_market_amount", 0)
        if total_amount > 0:
            self.sections.append(f"【量能状态】")
            self.sections.append(f"  全市场成交额: {total_amount:.0f}亿元")
            self.sections.append("")
    
    def _add_intraday_structure(self, index_tech: dict):
        """添加分时结构分析"""
        self.sections.append("━" * 70)
        self.sections.append("二、分时结构分析（开盘→当前）")
        self.sections.append("━" * 70)
        self.sections.append("")
        
        self.sections.append(f"【上证指数分时结构】")
        self.sections.append(f"  当前时间: {self.current_time.strftime('%H:%M')}")
        self.sections.append(f"  结构位置: 5分钟中枢构建中")
        self.sections.append(f"  关键观察: 10:30后是否形成第三类买卖点")
        self.sections.append("")
        self.sections.append(f"  → 若站稳关键支撑并放量突破 → 5分钟三买，目标前高")
        self.sections.append(f"  → 若跌破关键支撑 → 5分钟三卖确立，目标下一支撑位")
        self.sections.append("")
    
    def _add_sector_flow(self, sector: dict, sentiment: dict):
        """添加板块资金流向"""
        self.sections.append("━" * 70)
        self.sections.append("三、板块资金流向（盘中实时）")
        self.sections.append("━" * 70)
        self.sections.append("")
        
        sector_leader = sector.get("sector_leader", {})
        sector_laggard = sector.get("sector_laggard", {})
        
        if sector_leader:
            self.sections.append("【资金流入方向】")
            for i, (name, data) in enumerate(list(sector_leader.items())[:3], 1):
                self.sections.append(f"  {i}. {name}: {data}")
            self.sections.append("")
        
        if sector_laggard:
            self.sections.append("【资金流出方向】")
            for i, (name, data) in enumerate(list(sector_laggard.items())[-3:], 1):
                self.sections.append(f"  {i}. {name}: {data}")
            self.sections.append("")
    
    def _add_key_signals(self, results: dict, context: dict):
        """添加关键信号"""
        self.sections.append("━" * 70)
        self.sections.append("四、关键信号")
        self.sections.append("━" * 70)
        self.sections.append("")
        
        # 从策略模块获取信号
        strategy = results.get("strategy")
        if strategy and hasattr(strategy, 'data'):
            signals = strategy.data.get("key_signals", [])
            for i, sig in enumerate(signals[:3], 1):
                self.sections.append(f"【信号{i}】{sig}")
                self.sections.append("")
        
        if not signals:
            self.sections.append("【信号1】板块极端分化——关注资金切换方向")
            self.sections.append("【信号2】指数冲高回落——关注关键支撑有效性")
            self.sections.append("【信号3】量能变化——关注放量/缩量信号")
            self.sections.append("")
    
    def _add_intraday_strategy(self, sentiment: dict, sector: dict, index_tech: dict):
        """添加盘中应对策略（核心模块）"""
        self.sections.append("━" * 70)
        self.sections.append("五、盘中应对策略（条件→动作）")
        self.sections.append("━" * 70)
        self.sections.append("")
        
        # 仓位建议
        score = sentiment.get("sentiment_score", 5)
        if score >= 7:
            position = "7-8成"
        elif score >= 5:
            position = "6-7成"
        elif score >= 3:
            position = "4-5成"
        else:
            position = "2-3成"
        
        self.sections.append(f"【当前仓位建议: {position}】")
        self.sections.append("")
        
        # 时间窗口策略表
        self.sections.append("【时间窗口操作表】")
        self.sections.append("")
        self.sections.append("| 时间窗口 | 关键点位 | 条件判断 | 操作动作 |")
        self.sections.append("|----------|----------|----------|----------|")
        
        current_hour = self.current_time.hour
        current_minute = self.current_time.minute
        
        # 根据当前时间生成后续窗口
        if current_hour < 11:
            self.sections.append("| 11:00-11:30 | 前高/前低 | 突破前高且站稳 | 确认三买，加仓 |")
            self.sections.append("| 11:00-11:30 | 前高/前低 | 前高附近受阻回落 | 高抛低吸做T |")
            self.sections.append("| 11:00-11:30 | 前高/前低 | 跌破关键支撑 | 减仓观望 |")
        
        if current_hour < 13:
            self.sections.append("| 13:00-14:00 | 午盘支撑 | 早盘站稳支撑 | 持仓等突破 |")
            self.sections.append("| 13:00-14:00 | 午盘支撑 | 早盘跌破支撑 | 空仓等企稳 |")
        
        self.sections.append("| 14:00-15:00 | 收盘位 | 尾盘放量突破 | 收盘前加仓 |")
        self.sections.append("| 14:00-15:00 | 收盘位 | 尾盘跌破支撑 | 收盘前减仓 |")
        self.sections.append("")
        
        # 板块操作
        self.sections.append("【板块操作】")
        self.sections.append("")
        self.sections.append("| 方向 | 标的类型 | 当前策略 | 关键条件 |")
        self.sections.append("|------|----------|----------|----------|")
        self.sections.append("| 主攻 | 领涨板块龙头 | 持仓待涨，不追高 | 板块指数回踩5日线 |")
        self.sections.append("| 持仓 | 中小盘成长 | 持有 | 指数不破10日线 |")
        self.sections.append("| 减仓 | 弱势板块 | 逢高减仓 | 龙头走弱确认 |")
        self.sections.append("| 回避 | 高位题材/次新股 | 绝不介入 | 情绪退潮信号 |")
        self.sections.append("")
        
        # 止损纪律
        self.sections.append("【止损纪律】")
        self.sections.append("  → 个股: 跌破买入日低点-3%止损")
        self.sections.append("  → 指数: 跌破关键支撑减仓，跌破下一支撑清仓")
        self.sections.append("  → 板块: 领涨板块指数翻绿且涨停数锐减，止盈部分仓位")
        self.sections.append("")
    
    def _add_watchlist(self, results: dict, context: dict):
        """添加观察清单"""
        self.sections.append("━" * 70)
        self.sections.append("六、观察清单（盘中跟踪）")
        self.sections.append("━" * 70)
        self.sections.append("")
        
        # 从策略模块获取观察清单
        strategy = results.get("strategy")
        if strategy and hasattr(strategy, 'data'):
            watch_list = strategy.data.get("watch_list", [])
            for i, w in enumerate(watch_list[:3], 1):
                code = w.get('code', 'N/A')
                name = w.get('name', 'N/A')
                logic = w.get('logic', 'N/A')
                self.sections.append(f"{i}. **{name}** ({code})")
                self.sections.append(f"   - 逻辑: {logic}")
                self.sections.append("")
        
        if not watch_list:
            self.sections.append("1. **板块风向标** — 观察领涨板块指数是否翻绿")
            self.sections.append("2. **量能指标** — 观察成交额是否持续放大")
            self.sections.append("3. **情绪指标** — 观察涨停家数变化趋势")
            self.sections.append("")
    
    def _add_footer(self):
        """添加报告尾"""
        now_str = self.current_time.strftime("%Y-%m-%d %H:%M")
        self.sections.append("=" * 70)
        self.sections.append(f"报告生成时间: {now_str}（盘中实时）")
        self.sections.append("数据来源: 腾讯实时行情API + 东财分时数据")
        self.sections.append("下次更新: 建议11:00、13:30、14:30分别更新")
        self.sections.append("=" * 70)
