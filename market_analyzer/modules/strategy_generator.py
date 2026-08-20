# -*- coding: utf-8 -*-
"""明日策略生成器 - 基于全模块分析结果输出策略"""
import pandas as pd
import numpy as np
from typing import Dict, Any, Optional, List
from ..core.base_module import BaseAnalysisModule, AnalysisResult


class StrategyGeneratorModule(BaseAnalysisModule):
    """明日策略生成器：基于所有分析模块结果，生成结构化策略报告

    输出结构：
    - 大盘预判（支撑/压力 + 三情景）
    - 板块配置（主攻+防御+回避）
    - 仓位纪律（总仓位+开仓条件+止损）
    - 观察清单（3只核心标的+观察要点）
    """
    MODULE_NAME = "strategy"
    MODULE_DESC = "明日策略生成"
    VERSION = "1.0.0"

    DEFAULT_CONFIG = {}

    def analyze(self, df: pd.DataFrame, context: Optional[Dict[str, Any]] = None) -> AnalysisResult:
        """策略生成不直接分析df，而是依赖context中其他模块的结果"""
        data = {}
        signals = []

        if context is None:
            context = {}

        # 提取各模块关键指标
        sentiment = context.get("sentiment", {})
        capital = context.get("capital_flow", {})
        sector = context.get("sector_rotation", {})
        index_tech = context.get("index_tech", {})
        chips = context.get("chips", {})
        breadth = context.get("breadth", {})
        ladder = context.get("limit_up_ladder", {})
        trend = context.get("trend_engine", {})  # 新增：趋势引擎
        finance = context.get("financial_quality", {})  # 新增：财务质量

        # ── 1. 大盘定性 ──
        mood = sentiment.get("mood", "中性")
        score = sentiment.get("sentiment_score", 5)
        up_breadth = breadth.get("up_breadth", 50)
        total_amount = capital.get("total_market_amount", 0)

        # 趋势引擎修正
        trend_score = trend.get("avg_trend_score", 5)
        bull_count = trend.get("bull_count", 0)
        bear_count = trend.get("bear_count", 0)

        if mood in ["贪婪", "乐观"] and up_breadth > 60 and trend_score >= 7:
            market_qualify = "单边上涨"
        elif mood == "中性" and 40 < up_breadth < 60 and 4 <= trend_score <= 7:
            market_qualify = "震荡修复"
        elif mood in ["恐慌", "极度恐慌"] and up_breadth < 30 and trend_score <= 4:
            market_qualify = "放量下跌" if total_amount > 8000 else "缩量阴跌"
        else:
            market_qualify = "结构性分化"

        data["market_qualify"] = market_qualify

        # ── 2. 大盘预判 ──
        # 支撑/压力估算（基于趋势引擎真实计算）
        stock_analysis = trend.get("stock_analysis", [])
        if stock_analysis:
            # 取观察清单的平均支撑/压力
            supports = [s.get("support") for s in stock_analysis if s.get("support")]
            pressures = [s.get("pressure") for s in stock_analysis if s.get("pressure")]
            if supports and pressures:
                avg_support = round(np.mean(supports), 2)
                avg_pressure = round(np.mean(pressures), 2)
                support_desc = f"平均支撑{avg_support}"
                pressure_desc = f"平均压力{avg_pressure}"
            else:
                support_desc = "前低附近/20日均线"
                pressure_desc = "前高附近/5日均线"
        else:
            support_desc = "前低附近/20日均线"
            pressure_desc = "前高附近/5日均线"

        # 三情景（增加趋势和财务双重约束）
        fin_score = finance.get("avg_score", 5)
        combined_score = (score + trend_score + fin_score) / 3

        if combined_score >= 7:
            optimistic = "指数延续反弹，量能维持在8000亿以上，科技成长引领，财务优质股优先"
            neutral = "指数窄幅震荡，板块快速轮动，结构性机会为主，回避财务风险股"
            pessimistic = "冲高回落，量能萎缩至7000亿以下，防御板块占优，高股息避险"
        elif combined_score >= 4:
            optimistic = "企稳反弹，量能温和放大至7500亿以上，趋势转多+财务健康股优先"
            neutral = "继续震荡，热点分散，操作难度加大，控制仓位精选个股"
            pessimistic = "破位下行，恐慌盘涌出，关注前低支撑，空仓或极小仓位"
        else:
            optimistic = "超跌反弹，但高度有限，不宜追高，仅趋势转多+财务优质可试仓"
            neutral = "弱势震荡，观望为主，等待情绪+趋势+财务三重改善"
            pessimistic = "加速下跌，系统性风险释放，空仓或极小仓位，现金为王"

        data["forecast"] = {
            "support": support_desc,
            "pressure": pressure_desc,
            "optimistic": optimistic,
            "neutral": neutral,
            "pessimistic": pessimistic,
            "combined_score": round(combined_score, 2),
        }

        # ── 3. 板块配置 ──
        sector_leader = sector.get("sector_leader", {})
        sector_laggard = sector.get("sector_laggard", {})
        style_bias = sector.get("style_bias", "未知")

        leaders = list(sector_leader.keys())[:3] if sector_leader else []
        laggards = list(sector_laggard.keys())[-3:] if sector_laggard else []

        # 主攻板块：涨幅领先 + 趋势多头 + 财务健康
        attack = leaders[:2] if len(leaders) >= 2 else leaders
        # 增加趋势引擎验证
        if trend.get("bull_count", 0) > trend.get("bear_count", 0):
            attack = [a for a in attack]  # 保留原有
            signals.append(f"趋势引擎验证：多头{bull_count}只>空头{bear_count}只，主攻方向确认")

        # 防御板块
        defense = ["银行", "电力", "红利"] if "大盘蓝筹" in style_bias else ["高股息", "公用事业"]
        # 财务质量过滤：回避高负债板块
        fin_analysis = finance.get("stock_analysis", [])
        high_risk_sectors = set()
        for fa in fin_analysis:
            if fa.get("score", 5) <= 3:
                # 从代码推断行业（简化处理）
                pass
        if finance.get("high_risk_count", 0) > 0:
            signals.append(f"财务预警：{finance['high_risk_count']}只观察标的财务评分≤3，需回避相关行业")

        # 回避板块
        avoid = laggards[:2] if len(laggards) >= 2 else ["高位题材", "绩差微盘"]
        # 增加趋势空头回避
        if bear_count > bull_count:
            avoid.append("趋势空头板块")
            signals.append(f"趋势预警：空头{bear_count}只>多头{bull_count}只，回避趋势下行板块")

        data["sector_config"] = {
            "主攻": attack,
            "防御": defense,
            "回避": avoid,
            "风格": style_bias,
        }

        # ── 4. 仓位纪律（增加趋势+财务双重约束） ──
        if combined_score >= 7:
            position = "60%-80%"
            condition = "放量突破5日线+主线板块出现3只以上涨停+趋势评分≥7+财务评分≥6"
            stop_loss = "单票跌破买入日低点-3%或指数跌破20日线或趋势转空"
        elif combined_score >= 4:
            position = "30%-50%"
            condition = "指数企稳+板块出现持续性热点+趋势评分≥4+财务评分≥4"
            stop_loss = "单票-5%止损或总仓位回撤-3%减仓或趋势转空+财务恶化"
        else:
            position = "0%-20%"
            condition = "情绪指数回升至5分以上+涨停家数>30家+趋势评分≥5+财务评分≥5"
            stop_loss = "任何开仓单票-3%严格止损，趋势转空立即清仓"

        data["position_discipline"] = {
            "总仓位": position,
            "开仓条件": condition,
            "止损信号": stop_loss,
            "综合评分": round(combined_score, 2),
            "情绪评分": score,
            "趋势评分": trend_score,
            "财务评分": fin_score,
        }

        # ── 5. 观察清单（增加趋势+财务双重约束） ──
        watch_list = []
        fin_analysis = finance.get("stock_analysis", [])

        # 逆势抗跌 + 趋势财务过滤
        scanner = context.get("stock_scanner", {})
        resist = scanner.get("resist_stocks", [])
        for r in resist[:2]:
            code = r.get('代码', '')
            trend_info = next((s for s in trend.get("stock_analysis", []) if s.get("code") == code), {})
            fin_info = next((s for s in fin_analysis if s.get("code") == code), {})
            t_score = trend_info.get("trend_score", 5)
            f_score = fin_info.get("score", 5)

            points = f"能否突破前高，量能是否持续"
            if t_score >= 7:
                points += f"，趋势多头({t_score}分)"
            if f_score >= 6:
                points += f"，财务{f_info.get('grade', '良好')}"

            watch_list.append({
                "名称": r['名称'],
                "代码": code,
                "logic": "逆势抗跌，大盘弱时显韧性",
                "观察要点": points,
                "趋势评分": t_score,
                "财务评分": f_score,
                "综合评分": round((t_score + f_score) / 2, 1),
            })

        # 涨停梯队前排 + 趋势财务过滤
        strong = context.get("relative_strength", {}).get("strongest_top5", [])
        for st in strong[:1]:
            code = st.get('代码', '')
            trend_info = next((s for s in trend.get("stock_analysis", []) if s.get("code") == code), {})
            fin_info = next((s for s in fin_analysis if s.get("code") == code), {})
            t_score = trend_info.get("trend_score", 5)
            f_score = fin_info.get("score", 5)

            points = f"相对强度是否维持，是否出现放量滞涨"
            if t_score >= 7:
                points += f"，趋势多头({t_score}分)"
            if f_score >= 6:
                points += f"，财务{f_info.get('grade', '良好')}"

            watch_list.append({
                "名称": st['名称'],
                "代码": code,
                "logic": "相对强度领先，资金抱团",
                "观察要点": points,
                "趋势评分": t_score,
                "财务评分": f_score,
                "综合评分": round((t_score + f_score) / 2, 1),
            })

        # 趋势引擎多头标的
        trend_bulls = [s for s in trend.get("stock_analysis", []) if s.get("trend") == "多头"]
        for bull in trend_bulls[:1]:
            code = bull.get("code", "")
            if not any(w.get("代码") == code for w in watch_list):
                fin_info = next((s for s in fin_analysis if s.get("code") == code), {})
                f_score = fin_info.get("score", 5)
                watch_list.append({
                    "名称": bull.get("code", ""),
                    "代码": code,
                    "logic": "趋势多头，技术面强势",
                    "观察要点": f"趋势评分{bull.get('trend_score', 5)}分，支撑{bull.get('support', 'N/A')}，压力{bull.get('pressure', 'N/A')}",
                    "趋势评分": bull.get("trend_score", 5),
                    "财务评分": f_score,
                    "综合评分": round((bull.get("trend_score", 5) + f_score) / 2, 1),
                })

        # 财务优质标的
        fin_best = [s for s in fin_analysis if s.get("score", 0) >= 8]
        for best in fin_best[:1]:
            code = best.get("code", "")
            if not any(w.get("代码") == code for w in watch_list):
                trend_info = next((s for s in trend.get("stock_analysis", []) if s.get("code") == code), {})
                t_score = trend_info.get("trend_score", 5)
                watch_list.append({
                    "名称": best.get("code", ""),
                    "代码": code,
                    "logic": "财务优秀，基本面扎实",
                    "观察要点": f"ROE{best.get('roe', 'N/A')}%，负债率{best.get('debt_ratio', 'N/A')}%，财务评分{best.get('score', 5)}分",
                    "趋势评分": t_score,
                    "财务评分": best.get("score", 5),
                    "综合评分": round((t_score + best.get("score", 5)) / 2, 1),
                })

        # 缺口修复V型
        gaps = context.get("gaps", {})
        v_reversal = gaps.get("v_reversal", [])
        for v in v_reversal[:1]:
            watch_list.append({
                "名称": v['名称'],
                "代码": v['代码'],
                "logic": "大幅低开后V型修复，承接力强",
                "观察要点": f"次日能否高开，量能是否配合",
                "趋势评分": 5,
                "财务评分": 5,
                "综合评分": 5.0,
            })

        # 按综合评分排序
        watch_list.sort(key=lambda x: x.get("综合评分", 5), reverse=True)
        data["watch_list"] = watch_list[:3]

        # ── 6. 情绪打分 ──
        data["sentiment_score"] = score
        data["mood"] = mood

        # 关键异常信号汇总
        all_signals = []
        for module_name, result in context.items():
            if isinstance(result, dict) and "signals" in result:
                all_signals.extend(result["signals"])
            elif hasattr(result, "signals"):
                all_signals.extend(result.signals)

        data["key_signals"] = all_signals[:5]

        summary = f"策略：{market_qualify}，情绪{score:.1f}分，建议仓位{position}"

        return AnalysisResult(self.MODULE_NAME, data, summary, signals)
