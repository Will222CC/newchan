# -*- coding: utf-8 -*-
"""ETF折溢价与资金流向分析模块"""
import pandas as pd
import numpy as np
from typing import Dict, Any, Optional
from ..core.base_module import BaseAnalysisModule, AnalysisResult


class ETFAnalysisModule(BaseAnalysisModule):
    """ETF分析：宽基ETF表现、成交额异动、与跟踪指数偏离

    可用字段：ETF的price, change_pct, amount_yi, turnover + 对应指数数据
    核心逻辑：
    - ETF涨跌幅 vs 跟踪指数涨跌幅 → 折溢价/情绪偏离
    - ETF成交额异动 → 机构配置/避险动向
    - 宽基ETF资金流向 → 市场整体资金态度
    """
    MODULE_NAME = "etf_analysis"
    MODULE_DESC = "ETF折溢价与资金流向"
    VERSION = "1.0.0"

    DEFAULT_CONFIG = {
        "amount_threshold": 30,  # 成交额阈值(亿)
        "top_n": 100,
    }

    # ETF → 跟踪指数映射
    ETF_INDEX_MAP = {
        "沪深300ETF": "沪深300",
        "上证50ETF": "上证50",
        "中证500ETF": "中证500",
        "中证1000ETF": "中证1000",
        "创业板ETF": "创业板指",
        "科创50ETF": "科创50",
        "半导体ETF": None,
        "券商ETF": None,
        "红利ETF": None,
        "黄金ETF": None,
    }

    def analyze(self, df: pd.DataFrame, context: Optional[Dict[str, Any]] = None) -> AnalysisResult:
        etf_df = df[df['分类'] == 'fund'].copy()
        idx_df = df[df['分类'] == 'index'].copy()
        data = {}
        signals = []

        if len(etf_df) == 0:
            return AnalysisResult(self.MODULE_NAME, {}, "无ETF数据", [])

        cfg = self.config

        # 1. 宽基ETF表现
        etf_df["is_etf"] = etf_df['名称'].str.contains("ETF", na=False)
        etf_only = etf_df[etf_df["is_etf"]].copy()

        if len(etf_only) > 0:
            data["etf_count"] = len(etf_only)
            data["etf_total_amount"] = round(etf_only['成交额(亿)'].sum(), 2)
            data["etf_avg_change"] = round(etf_only['涨跌幅'].mean(), 2)

            # 成交额TOP
            etf_active = etf_only.nlargest(cfg["top_n"], "成交额(亿)")
            data["etf_active"] = etf_active[['名称', '代码', '涨跌幅', '成交额(亿)', '换手率']].to_dict("records")

            # 涨幅TOP
            etf_up = etf_only.nlargest(cfg["top_n"], "涨跌幅")
            data["etf_up"] = etf_up[['名称', '代码', '涨跌幅', '成交额(亿)']].to_dict("records")

            # 跌幅TOP
            etf_down = etf_only.nsmallest(cfg["top_n"], "涨跌幅")
            data["etf_down"] = etf_down[['名称', '代码', '涨跌幅', '成交额(亿)']].to_dict("records")

        # 2. ETF vs 指数偏离（折溢价近似）
        if len(idx_df) > 0 and len(etf_only) > 0:
            idx_map = {row['名称']: row['涨跌幅'] for _, row in idx_df.iterrows()}
            deviations = []
            for _, etf in etf_only.iterrows():
                etf_name = etf['名称']
                # 模糊匹配指数
                idx_name = None
                for k, v in self.ETF_INDEX_MAP.items():
                    if k in etf_name:
                        idx_name = v
                        break
                if idx_name and idx_name in idx_map:
                    deviation = etf['涨跌幅'] - idx_map[idx_name]
                    deviations.append({
                        "名称": etf_name,
                        "代码": etf['代码'],
                        "etf_change": etf['涨跌幅'],
                        "idx_change": idx_map[idx_name],
                        "偏离度": round(deviation, 2),
                        "成交额(亿)": etf['成交额(亿)']
                    })

            if deviations:
                dev_df = pd.DataFrame(deviations)
                data["avg_deviation"] = round(dev_df['偏离度'].mean(), 2)
                data["max_premium"] = dev_df.nlargest(3, "偏离度").to_dict("records")
                data["max_discount"] = dev_df.nsmallest(3, "偏离度").to_dict("records")

                # 显著偏离
                extreme_dev = dev_df[abs(dev_df['偏离度']) > 1]
                data["extreme_deviation_count"] = len(extreme_dev)

        # 3. 宽基ETF资金流向推断
        # 成交额放大 + 上涨 → 资金流入
        # 成交额放大 + 下跌 → 资金流出
        if len(etf_only) > 0:
            etf_only['流向信号'] = np.where(
                (etf_only['成交额(亿)'] > cfg["amount_threshold"]) & (etf_only['涨跌幅'] > 0), "流入",
                np.where(
                    (etf_only['成交额(亿)'] > cfg["amount_threshold"]) & (etf_only['涨跌幅'] < 0), "流出", "中性"
                )
            )
            flow_dist = etf_only['流向信号'].value_counts().to_dict()
            data["flow_distribution"] = flow_dist

            # 大额流入TOP
            inflow = etf_only[etf_only['流向信号'] == "流入"].nlargest(10, "成交额(亿)")
            data["inflow_top"] = inflow[['名称', '代码', '涨跌幅', '成交额(亿)']].to_dict("records")

            # 大额流出TOP
            outflow = etf_only[etf_only['流向信号'] == "流出"].nlargest(10, "成交额(亿)")
            data["outflow_top"] = outflow[['名称', '代码', '涨跌幅', '成交额(亿)']].to_dict("records")

        # 4. 行业ETF热度
        sector_etfs = etf_only[etf_only['名称'].str.contains("半导体|芯片|券商|银行|医药|新能源|光伏|军工|传媒|游戏|地产|钢铁|煤炭|有色|消费|食品", na=False)]
        if len(sector_etfs) > 0:
            sector_etf_perf = sector_etfs.groupby(sector_etfs['名称'].str.extract(r'(半导体|芯片|券商|银行|医药|新能源|光伏|军工|传媒|游戏|地产|钢铁|煤炭|有色|消费|食品)')[0]).agg({
                "涨跌幅": "mean",
                "成交额(亿)": "sum"
            }).round(2)
            data["sector_etf_perf"] = sector_etf_perf.to_dict("index")

        # 信号
        if data.get("avg_deviation", 0) > 0.5:
            signals.append(f"ETF平均溢价{data['avg_deviation']:.2f}%，资金抢筹意愿强")
        elif data.get("avg_deviation", 0) < -0.5:
            signals.append(f"ETF平均折价{data['avg_deviation']:.2f}%，资金抛售意愿强")

        inflow_count = data.get("flow_distribution", {}).get("流入", 0)
        outflow_count = data.get("flow_distribution", {}).get("流出", 0)
        if inflow_count > outflow_count * 2:
            signals.append(f"宽基ETF流入{inflow_count}只/流出{outflow_count}只，机构资金净申购")
        elif outflow_count > inflow_count * 2:
            signals.append(f"宽基ETF流出{outflow_count}只/流入{inflow_count}只，机构资金净赎回")

        summary = f"ETF：平均{data.get('etf_avg_change','N/A'):+.2f}%，成交{data.get('etf_total_amount','N/A')}亿，偏离{data.get('avg_deviation','N/A')}%"

        tables = {
            "活跃ETF": etf_active[['名称', '涨跌幅', '成交额(亿)']].head(10) if "etf_active" in dir() else pd.DataFrame(),
            "ETF流入": inflow[['名称', '涨跌幅', '成交额(亿)']].head(10) if "inflow" in dir() else pd.DataFrame(),
            "ETF流出": outflow[['名称', '涨跌幅', '成交额(亿)']].head(10) if "outflow" in dir() else pd.DataFrame()
        }

        return AnalysisResult(self.MODULE_NAME, data, summary, signals, tables)
