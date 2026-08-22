# -*- coding: utf-8 -*-
"""涨停梯队与短线情绪分析模块 - 深挖数据维度"""
import pandas as pd
import numpy as np
from typing import Dict, Any, Optional, List
from ..core.base_module import BaseAnalysisModule, AnalysisResult


class LimitUpLadderModule(BaseAnalysisModule):
    """涨停梯队分析：连板高度、炸板率、封单强度、涨停板块分布、昨日涨停今日表现

    核心逻辑：
    - 连板高度 → 判断短线情绪周期位置
    - 炸板率 → 判断封板质量与资金分歧
    - 封单金额 → 判断涨停强度
    - 昨日涨停今日溢价 → 判断短线赚钱效应
    """
    MODULE_NAME = "limit_up_ladder"
    MODULE_DESC = "涨停梯队与短线情绪"
    VERSION = "1.0.0"

    DEFAULT_CONFIG = {
        "top_n": 50,
        "seal_ratio_threshold": 0.5,  # 封单/成交额比阈值
    }

    def analyze(self, df: pd.DataFrame, context: Optional[Dict[str, Any]] = None) -> AnalysisResult:
        stock_df = self.pre_process(df)
        data = {}
        signals = []

        if len(stock_df) == 0:
            return AnalysisResult(self.MODULE_NAME, {}, "无股票数据", [])

        s = stock_df.copy()
        cfg = self.config

        # 1. 涨停家数统计（精确+近似）
        if "精确涨停" in s.columns:
            limit_up = s[s["精确涨停"] == True]
            limit_down = s[s["精确跌停"] == True]
        else:
            limit_up = s[s['涨跌幅'] >= 9.5]
            limit_down = s[s['涨跌幅'] <= -9.5]

        data["limit_up_count"] = len(limit_up)
        data["limit_down_count"] = len(limit_down)
        data["limit_up_down_ratio"] = round(len(limit_up) / max(len(limit_down), 1), 2)

        # 2. 涨停板块分布
        if '板块' in s.columns:
            board_limit = limit_up.groupby("板块", observed=False).agg({
                "名称": "count",
                "成交额(亿)": "sum",
                "换手率": "mean"
            }).rename(columns={"名称": "count"})
            data["limit_up_by_board"] = board_limit.to_dict("index")

        # 3. 首板 vs 连板（基于换手率+振幅推断）
        # 首板特征：换手率相对适中，振幅较大
        # 连板特征：换手率较低（一字或缩量），振幅较小
        if len(limit_up) > 0:
            first_board = limit_up[
                (limit_up['换手率'] > 3) &
                (limit_up.get("amplitude_calc", limit_up['换手率']) > 5)
            ]
            continuous = limit_up[
                (limit_up['换手率'] <= 3) |
                (limit_up.get("amplitude_calc", 0) <= 2)
            ]
            data["first_board_count"] = len(first_board)
            data["continuous_board_count"] = len(continuous)

        # 4. 一字板统计
        yi_zi = limit_up[limit_up['最高价'] == limit_up['最低价']] if '最高价' in limit_up.columns else pd.DataFrame()
        data["yi_zi_count"] = len(yi_zi)
        data["yi_zi_ratio"] = round(len(yi_zi) / max(len(limit_up), 1) * 100, 1) if len(limit_up) > 0 else 0

        # 5. 炸板率估算（触及涨停但未封住）
        # 基于涨跌幅在7%~9.5%之间判断为炸板
        broken = s[(s['涨跌幅'] >= 7) & (s['涨跌幅'] < 9.5)]
        data["broken_board_count"] = len(broken)
        data["broken_board_rate"] = round(len(broken) / max(len(broken) + len(limit_up), 1) * 100, 1)

        # 6. 封单强度（基于买卖盘数据）
        if "ask1_volume" in s.columns and "bid1_volume" in s.columns:
            # 涨停股封单 = 买一量（涨停时买一通常堆积封单）
            seal_orders = limit_up.copy()
            seal_orders['封单量'] = seal_orders["bid1_volume"]
            seal_orders['封单金额'] = seal_orders["bid1_volume"] * seal_orders['现价'] / 10000  # 万手*元=万元
            data["total_seal_amount"] = round(seal_orders['封单金额'].sum(), 2)
            data["avg_seal_amount"] = round(seal_orders['封单金额'].mean(), 2)
            data["seal_top"] = seal_orders.nlargest(10, "seal_amount")[['名称', '代码', '封单金额', '换手率']].to_dict("records")

        # 7. 涨停股成交额分布
        if len(limit_up) > 0:
            lu_amount = limit_up['成交额(亿)']
            data["limit_up_amount_median"] = round(lu_amount.median(), 2)
            data["limit_up_amount_total"] = round(lu_amount.sum(), 2)
            data["limit_up_large"] = len(limit_up[limit_up['成交额(亿)'] > 10])  # 成交额>10亿的涨停

        # 8. 连板高度分析（基于历史数据context）
        data["ladder"] = []  # 连板梯队
        data["max_height"] = 0  # 最高连板高度
        data["ladder_distribution"] = {}  # 连板高度分布
        
        if context and "limit_up_history" in context:
            lu_history = context["limit_up_history"]  # Dict[date_str, List[code]]
            dates = sorted(lu_history.keys(), reverse=True)  # 降序：今天→昨天→前天...
            
            if len(dates) >= 2:
                today_date = dates[0]
                today_lu_codes = set(lu_history[today_date])
                
                # 计算每个今日涨停股的连板高度
                ladder_records = []
                for code in today_lu_codes:
                    height = 1  # 今天至少1板
                    # 向前回溯，检查是否连续涨停
                    for i in range(1, len(dates)):
                        prev_date = dates[i]
                        if code in lu_history.get(prev_date, []):
                            height += 1
                        else:
                            break
                    
                    # 获取股票信息
                    stock_info = s[s['代码'] == code]
                    if len(stock_info) > 0:
                        info = stock_info.iloc[0]
                        ladder_records.append({
                            "代码": code,
                            "名称": info.get('名称', ''),
                            "连板高度": height,
                            "涨跌幅": round(info.get('涨跌幅', 0), 2),
                            "成交额(亿)": round(info.get('成交额(亿)', 0), 2),
                            "换手率": round(info.get('换手率', 0), 2),
                            "板块": info.get('板块', ''),
                        })
                
                # 按连板高度降序排列
                ladder_records.sort(key=lambda x: x["连板高度"], reverse=True)
                data["ladder"] = ladder_records[:50]  # TOP50
                data["max_height"] = max([r["连板高度"] for r in ladder_records]) if ladder_records else 0
                
                # 连板高度分布
                from collections import Counter
                height_dist = Counter([r["连板高度"] for r in ladder_records])
                data["ladder_distribution"] = dict(sorted(height_dist.items(), reverse=True))
                
                # 昨日涨停今日表现（溢价率）
                if len(dates) >= 2:
                    yesterday = dates[1]
                    yesterday_lu = set(lu_history.get(yesterday, []))
                    today_codes = set(lu_history.get(today_date, []))
                    
                    # 昨日涨停且今日继续涨停的 = 连板
                    continuous_codes = yesterday_lu & today_codes
                    # 昨日涨停但今日未涨停的 = 断板
                    broken_codes = yesterday_lu - today_codes
                    
                    data["yesterday_lu_count"] = len(yesterday_lu)
                    data["continuous_2board"] = len(continuous_codes)
                    data["continuous_rate"] = round(len(continuous_codes) / max(len(yesterday_lu), 1) * 100, 1)
                    data["broken_yesterday"] = len(broken_codes)
                    
                    # 计算断板股的平均涨跌幅（溢价/亏损）
                    if broken_codes:
                        broken_stocks = s[s['代码'].isin(broken_codes)]
                        data["broken_avg_change"] = round(broken_stocks['涨跌幅'].mean(), 2) if len(broken_stocks) > 0 else 0
        
        # 9. 短线情绪周期判断
        if data.get("max_height", 0) >= 5:
            data["emotion_cycle"] = "高潮期"
        elif data.get("max_height", 0) >= 3:
            data["emotion_cycle"] = "发酵期"
        elif data.get("limit_up_count", 0) < 30:
            data["emotion_cycle"] = "退潮期"
        else:
            data["emotion_cycle"] = "混沌期"
        
        # 信号
        if data["limit_up_count"] < 20 and data["limit_down_count"] > 50:
            signals.append(f"涨停{data['limit_up_count']}家/跌停{data['limit_down_count']}家，短线情绪冰点")
        if data.get("broken_board_rate", 0) > 40:
            signals.append(f"炸板率高达{data['broken_board_rate']:.1f}%，封板质量差，资金分歧大")
        if data.get("yi_zi_ratio", 0) > 50:
            signals.append(f"一字板占比{data['yi_zi_ratio']:.1f}%，前排极度一致，后排风险大")
        if data.get("continuous_rate", 100) < 30 and data.get("continuous_2board", 0) > 0:
            signals.append(f"昨日涨停今日连板率仅{data['continuous_rate']:.1f}%，短线接力意愿弱")
        if data.get("max_height", 0) >= 6:
            signals.append(f"最高连板达{data['max_height']}板，情绪高潮，警惕退潮风险")
        if data.get("broken_avg_change", 0) < -5:
            signals.append(f"昨日涨停断板股平均亏损{data['broken_avg_change']:.1f}%，打板风险极高")
        
        # 构建带连板信息的summary
        ladder_summary = ""
        if data["ladder"]:
            top3 = [f"{r['名称']}({r['连板高度']}板)" for r in data["ladder"][:3]]
            ladder_summary = f"，梯队: {' > '.join(top3)}"
        
        summary = f"涨停{data['limit_up_count']}家(一字{data.get('yi_zi_count',0)}家)、跌停{data['limit_down_count']}家、最高{data.get('max_height',0)}板{ladder_summary}"
        
        tables = {
            "涨停股列表": limit_up[['名称', '代码', '涨跌幅', '成交额(亿)', '换手率']].head(15) if len(limit_up) > 0 else pd.DataFrame(),
            "连板梯队": pd.DataFrame(data["ladder"]).head(20) if data["ladder"] else pd.DataFrame(),
            "炸板股列表": broken[['名称', '代码', '涨跌幅', '成交额(亿)']].head(15) if len(broken) > 0 else pd.DataFrame()
        }

        return AnalysisResult(self.MODULE_NAME, data, summary, signals, tables)
