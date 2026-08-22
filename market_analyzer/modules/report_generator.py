# -*- coding: utf-8 -*-
"""综合复盘报告生成器 - 整合所有分析模块输出

版本：1.0.0
"""
import pandas as pd
import numpy as np
from typing import Dict, Any, Optional, List
from datetime import datetime
from ..core.base_module import BaseAnalysisModule, AnalysisResult


class ReportGenerator(BaseAnalysisModule):
    """综合复盘报告生成器

    整合 sentiment, capital_flow, sector_rotation, trend_engine,
    financial_quality, fund_flow 等所有模块输出，生成统一格式的复盘报告。
    """
    MODULE_NAME = "report_generator"
    MODULE_DESC = "综合复盘报告生成"
    VERSION = "1.0.0"

    DEFAULT_CONFIG = {
        "report_template": "standard",
        "include_tables": True,
        "max_signals": 10,
    }

    def analyze(self, df: pd.DataFrame, context: Optional[Dict[str, Any]] = None) -> AnalysisResult:
        """生成综合复盘报告"""
        context = context or {}
        data = {}
        signals = []

        # 提取各模块结果
        sentiment = context.get("sentiment", {})
        capital = context.get("capital_flow", {})
        sector = context.get("sector_rotation", {})
        trend = context.get("trend_engine", {})
        finance = context.get("financial_quality", {})
        fund_flow = context.get("fund_flow", {})
        index_tech = context.get("index_tech", {})

        # ── 1. 大盘定性 ──
        mood = sentiment.get("mood", "中性")
        score = sentiment.get("sentiment_score", 5)
        trend_score = trend.get("avg_trend_score", 5)
        fin_score = finance.get("avg_score", 5)
        combined_score = round((score + trend_score + fin_score) / 3, 1)

        up_breadth = sentiment.get("up_breadth", 50)
        total_amount = capital.get("total_market_amount", 0)

        if mood in ["贪婪", "乐观"] and up_breadth > 60 and trend_score >= 7:
            market_qualify = "单边上涨"
        elif mood == "中性" and 40 < up_breadth < 60 and 4 <= trend_score <= 7:
            market_qualify = "震荡修复"
        elif mood in ["恐慌", "极度恐慌"] and up_breadth < 30 and trend_score <= 4:
            market_qualify = "放量下跌" if total_amount > 8000 else "缩量阴跌"
        else:
            market_qualify = "结构性分化"

        data["market_qualify"] = market_qualify

        # ── 2. 资金面解码 ──
        # 从sentiment获取实际市场统计数据
        total_amount = capital.get("total_market_amount", 0)
        # 如果capital_flow为空，从sentiment补充
        if not total_amount and sentiment:
            # 尝试从df原始数据计算总成交额
            pass
        
        data["capital"] = {
            "总成交额": f"{total_amount:.0f}亿" if total_amount else "数据待获取",
            "上涨家数": sentiment.get("up_count", 0),
            "下跌家数": sentiment.get("down_count", 0),
            "涨停家数": sentiment.get("limit_up_count", 0),
            "跌停家数": sentiment.get("limit_down_count", 0),
            "情绪评分": score,
            "趋势评分": trend_score,
            "财务评分": fin_score,
            "综合评分": combined_score,
        }

        # ── 3. 板块热力图 ──
        sector_leader = sector.get("sector_leader", {})
        sector_laggard = sector.get("sector_laggard", {})
        style_bias = sector.get("style_bias") or "未知"

        data["sector"] = {
            "领涨板块": list(sector_leader.keys())[:3],
            "领跌板块": list(sector_laggard.keys())[-3:],
            "风格偏好": style_bias,
        }

        # ── 4. 情绪量化 ──
        # 情绪评分主导判断，综合评分辅助
        if score <= 2:
            emotion = "极度恐慌"
        elif score <= 3:
            emotion = "恐慌"
        elif score <= 4:
            emotion = "谨慎"
        elif combined_score >= 8:
            emotion = "极度贪婪"
        elif combined_score >= 7:
            emotion = "贪婪"
        elif combined_score >= 5:
            emotion = "乐观"
        else:
            emotion = "中性"

        data["emotion"] = {
            "情绪状态": emotion,
            "综合评分": combined_score,
            "情绪评分": score,
            "趋势评分": trend_score,
            "财务评分": fin_score,
            "赚钱效应": f"{up_breadth:.0f}%",
        }

        # ── 5. 关键信号 ──
        all_signals = []

        # 情绪信号
        if score >= 8:
            all_signals.append("🔴 情绪过热，警惕回调风险")
        elif score <= 3:
            all_signals.append("🟢 情绪冰点，反弹概率增大")

        # 趋势信号
        bull_count = trend.get("bull_count", 0)
        bear_count = trend.get("bear_count", 0)
        if bull_count > bear_count * 2:
            all_signals.append(f"🟢 趋势强势，多头{bull_count}只 vs 空头{bear_count}只")
        elif bear_count > bull_count * 2:
            all_signals.append(f"🔴 趋势弱势，空头{bear_count}只 vs 多头{bull_count}只")

        # 量价背离
        div_up = trend.get("divergence_up", 0)
        div_down = trend.get("divergence_down", 0)
        if div_up > 0:
            all_signals.append(f"⚠️ {div_up}只股价涨量缩，警惕回调")
        if div_down > 0:
            all_signals.append(f"🟢 {div_down}只股价跌量增，恐慌盘涌出")

        # 财务风险
        high_risk = finance.get("high_risk_count", 0)
        if high_risk > 0:
            all_signals.append(f"🔴 {high_risk}只观察标的财务评分≤3，回避")

        # 资金流向
        inst_dominance = fund_flow.get("institution_dominance", 50)
        if inst_dominance > 60:
            all_signals.append(f"🟢 机构资金主导({inst_dominance:.0f}%)，跟随机构")
        elif inst_dominance < 40:
            all_signals.append(f"🔴 散户资金主导({100-inst_dominance:.0f}%)，谨慎追高")

        # 资金集中度
        concentration = fund_flow.get("concentration_top3", 0)
        if concentration > 50:
            all_signals.append(f"⚠️ 资金高度集中({concentration:.0f}%)，注意分化")

        data["key_signals"] = all_signals[:self.config["max_signals"]]

        # ── 6. 明日策略 ──
        if combined_score >= 7:
            position = "60%-80%"
            condition = "放量突破+主线涨停+趋势≥7+财务≥6"
            stop_loss = "单票-3%或指数破20日线或趋势转空"
        elif combined_score >= 4:
            position = "30%-50%"
            condition = "指数企稳+板块热点+趋势≥4+财务≥4"
            stop_loss = "单票-5%或总仓位-3%或趋势转空+财务恶化"
        else:
            position = "0%-20%"
            condition = "情绪回升至5分+涨停>30家+趋势≥5+财务≥5"
            stop_loss = "任何开仓-3%严格止损，趋势转空立即清仓"

        data["strategy"] = {
            "大盘预判": {
                "支撑": "前低附近/20日均线",
                "压力": "前高附近/5日均线",
                "乐观": "延续反弹，量能维持8000亿以上，科技成长引领" if combined_score >= 7 else "超跌反弹，高度有限",
                "中性": "窄幅震荡，板块轮动，结构性机会" if combined_score >= 4 else "弱势震荡，观望为主",
                "悲观": "冲高回落，量能萎缩，防御占优" if combined_score >= 7 else "加速下跌，系统性风险释放",
            },
            "板块配置": {
                "主攻": list(sector_leader.keys())[:2] if sector_leader else ["科技成长"],
                "防御": ["银行", "电力", "红利"] if "大盘蓝筹" in style_bias else ["高股息", "公用事业"],
                "回避": list(sector_laggard.keys())[-2:] if sector_laggard else ["高位题材", "绩差微盘"],
            },
            "仓位纪律": {
                "总仓位": position,
                "开仓条件": condition,
                "止损信号": stop_loss,
            },
        }

        # ── 7. 观察清单 ──
        watch_list = []
        used_codes = set()

        # 从趋势引擎提取多头标的
        trend_bulls = [s for s in trend.get("stock_analysis", []) if s.get("trend") == "多头"]
        for bull in trend_bulls[:2]:
            code = bull.get("code", "")
            if code and code not in used_codes:
                used_codes.add(code)
                watch_list.append({
                    "代码": code,
                    "逻辑": "趋势多头",
                    "观察要点": f"趋势评分{bull.get('trend_score', 5)}分，支撑{bull.get('support', 'N/A')}",
                })

        # 从财务优质提取
        fin_analysis = finance.get("stock_analysis", [])
        fin_best = [s for s in fin_analysis if s.get("score", 0) >= 6]
        for best in fin_best[:2]:
            code = best.get("code", "")
            if code and code not in used_codes:
                used_codes.add(code)
                watch_list.append({
                    "代码": code,
                    "逻辑": "财务优质",
                    "观察要点": f"ROE{best.get('roe', 'N/A')}%，财务评分{best.get('score', 5)}分，等级{best.get('grade', 'N/A')}",
                })

        # 从资金流向提取机构吸筹
        ff_analysis = fund_flow.get("stock_analysis", [])
        for s in ff_analysis[:2]:
            code = s.get("code", "")
            if code and code not in used_codes:
                used_codes.add(code)
                status = s.get("game_status", "未知")
                inst_net = s.get("institution_net", 0)
                watch_list.append({
                    "代码": code,
                    "逻辑": f"资金-{status}",
                    "观察要点": f"机构净流入{inst_net:.0f}万，主导度{s.get('institution_ratio', 0):.0f}%",
                })

        # 如果观察清单不足3只，从 watchlist 补充
        watchlist_input = context.get("watchlist", [])
        for code in watchlist_input:
            if len(watch_list) >= 3:
                break
            if code not in used_codes:
                used_codes.add(code)
                watch_list.append({
                    "代码": code,
                    "逻辑": "观察标的",
                    "观察要点": "关注趋势+财务+资金流向变化",
                })

        data["watch_list"] = watch_list[:3]

        # 生成报告文本
        report = self._generate_report_text(data)
        data["report_text"] = report

        summary = f"{market_qualify} | 情绪{emotion}({combined_score}分) | 趋势{trend_score}分 | 财务{fin_score}分 | 信号{len(all_signals)}条"

        return AnalysisResult(self.MODULE_NAME, data, summary, all_signals)

    def _generate_report_text(self, data: Dict[str, Any]) -> str:
        """生成格式化报告文本"""
        lines = []
        lines.append("=" * 60)
        lines.append("A股每日复盘报告")
        lines.append(f"生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M')}")
        lines.append("=" * 60)

        lines.append("\n【一、大盘定性】")
        lines.append(f"  定性: {data['market_qualify']}")

        lines.append("\n【二、资金面解码】")
        for k, v in data["capital"].items():
            lines.append(f"  {k}: {v}")

        lines.append("\n【三、板块热力图】")
        for k, v in data["sector"].items():
            lines.append(f"  {k}: {v}")

        lines.append("\n【四、情绪量化】")
        for k, v in data["emotion"].items():
            lines.append(f"  {k}: {v}")

        lines.append("\n【五、关键信号】")
        for sig in data.get("key_signals", []):
            lines.append(f"  {sig}")

        lines.append("\n【六、明日策略】")
        strategy = data.get("strategy", {})
        forecast = strategy.get("大盘预判", {})
        lines.append(f"  支撑: {forecast.get('支撑', 'N/A')}")
        lines.append(f"  压力: {forecast.get('压力', 'N/A')}")
        lines.append(f"  乐观: {forecast.get('乐观', 'N/A')}")
        lines.append(f"  中性: {forecast.get('中性', 'N/A')}")
        lines.append(f"  悲观: {forecast.get('悲观', 'N/A')}")

        sector_cfg = strategy.get("板块配置", {})
        lines.append(f"\n  主攻: {sector_cfg.get('主攻', [])}")
        lines.append(f"  防御: {sector_cfg.get('防御', [])}")
        lines.append(f"  回避: {sector_cfg.get('回避', [])}")

        pos = strategy.get("仓位纪律", {})
        lines.append(f"\n  总仓位: {pos.get('总仓位', 'N/A')}")
        lines.append(f"  开仓条件: {pos.get('开仓条件', 'N/A')}")
        lines.append(f"  止损信号: {pos.get('止损信号', 'N/A')}")

        lines.append("\n【七、观察清单】")
        for w in data.get("watch_list", []):
            lines.append(f"  {w['代码']} | {w['逻辑']} | {w['观察要点']}")

        lines.append("\n" + "=" * 60)
        return "\n".join(lines)
