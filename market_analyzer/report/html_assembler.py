#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
html_assembler.py - HTML报表组装器
将各模块渲染结果组装为完整Apple Design风格HTML页面
"""

from typing import List, Dict, Any
from datetime import datetime
from .apple_css_base import get_css
from .html_components import render_all


MODULE_ORDER = [
    "index_tech",        # 1. 指数技术面
    "capital_flow",      # 2. 资金面
    "sector_rotation",   # 3. 板块轮动
    "sentiment",         # 4. 情绪量化
    "stock_scanner",     # 5. 个股扫描
    "valuation",         # 6. 估值分析
    "chips_module",      # 7. 筹码分布
    "volatility_module", # 8. 波动率
    "patterns_module",   # 9. 形态识别
    "relative_strength", # 10. 相对强弱
    "gaps_module",       # 11. 缺口分析
    "scoring_module",    # 12. 综合评分
    "breadth_module",    # 13. 市场广度
    "limit_up_ladder",   # 14. 涨停梯队
    "cap_tier_module",   # 15. 市值分层
    "etf_analysis_module",# 16. ETF分析
    "order_book_module", # 17. 盘口分析
    "cost_deviation_module", # 18. 成本偏离
    "intraday_momentum_module", # 19. 日内动量
    "stock_index_analyzer", # 20. 深度分析
    "strategy_generator",   # 21. 策略生成（放最后）
]


def assemble_html(
    results: List,
    title: str = "A股策略复盘",
    subtitle: str = None,
    hero_data: Dict[str, Any] = None,
    output_path: str = "/mnt/agents/output/market_analyzer_report.html"
) -> str:
    """
    组装完整HTML报表
    
    Args:
        results: 各模块AnalysisResult列表
        title: 页面标题
        subtitle: 副标题（默认使用日期）
        hero_data: 顶部Hero区域数据 {"index_name": "上证指数", "price": 2887.36, "change_pct": -0.43, "amount": 3125}
        output_path: 输出路径
    """
    
    css = get_css()
    today = datetime.now().strftime("%Y年%m月%d日")
    weekday = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"][datetime.now().weekday()]
    subtitle = subtitle or f"{today} {weekday}"
    
    # Hero区域
    hero_html = ""
    if hero_data:
        price = hero_data.get("price", 0)
        cp = hero_data.get("change_pct", 0)
        name = hero_data.get("index_name", "上证指数")
        amount = hero_data.get("amount", 0)
        is_up = cp >= 0
        arrow = "▲" if is_up else "▼"
        color_cls = "change-positive" if is_up else "change-negative"
        
        hero_html = f'''<div class="card animate-in">
            <div class="hero-section">
                <div class="hero-label">{name}</div>
                <div class="hero-index">
                    <div class="hero-value">{price:,.2f}</div>
                    <div class="hero-change {color_cls}">{arrow} {abs(cp):.2f}%</div>
                </div>
                <div class="hero-desc">{hero_data.get("qualify", "")} · 成交额 {amount:.0f}亿</div>
            </div>
        </div>'''
    
    # 模块内容
    modules_html = render_all(results, MODULE_ORDER)
    
    html = f'''<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover, user-scalable=no">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="theme-color" content="#000000">
<title>{title} · {today}</title>
<style>{css}</style>
</head>
<body>
<div class="nav-blur">
<div class="nav-title">{title}</div>
<div class="nav-subtitle">{subtitle}</div>
</div>
{hero_html}
{modules_html}
<div class="safe-bottom"></div>
</body>
</html>'''
    
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html)
    
    return output_path


if __name__ == "__main__":
    print("html_assembler.py - HTML报表组装器")
    print(f"默认模块顺序 ({len(MODULE_ORDER)} 个):")
    for i, name in enumerate(MODULE_ORDER, 1):
        print(f"  {i:2d}. {name}")
