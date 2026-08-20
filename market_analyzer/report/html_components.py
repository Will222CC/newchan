#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
html_components.py - 模块HTML组件渲染器
为每个分析模块提供对应的Apple Design风格HTML渲染
"""

import pandas as pd
from typing import Dict, Any, List


# ============================================================================
# 通用工具函数
# ============================================================================

def _color_class(val: float) -> str:
    if val > 0: return "change-positive"
    if val < 0: return "change-negative"
    return "change-neutral"


def _color_val(val: float) -> str:
    if val > 0: return "var(--green)"
    if val < 0: return "var(--red)"
    return "var(--orange)"


def _tag_class(text: str) -> str:
    if "乐观" in text or "主攻" in text: return "tag-green"
    if "谨慎" in text or "回避" in text or "恐慌" in text: return "tag-red"
    if "中性" in text or "防御" in text: return "tag-blue"
    return "tag-orange"


def _card(title: str, content: str, delay: int = 0) -> str:
    delay_cls = f" animate-delay-{delay}" if delay else ""
    return f'<div class="card animate-in{delay_cls}"><div class="card-title">{title}</div>{content}</div>'


def _table_from_records(records: List[Dict], columns: List[str], headers: List[str] = None) -> str:
    if not records:
        return '<div style="color:var(--label-secondary);padding:12px 0;">暂无数据</div>'
    hdr = headers or columns
    ths = "".join(f'<th>{h}</th>' for h in hdr)
    rows = ""
    for r in records[:15]:
        tds = ""
        for c in columns:
            v = r.get(c, "--")
            if isinstance(v, float):
                v = f"{v:+.2f}%" if c in ["涨跌幅","change_pct"] else f"{v:.2f}"
            tds += f'<td>{v}</td>'
        rows += f'<tr>{tds}</tr>'
    return f'<table class="data-table"><tr>{ths}</tr>{rows}</table>'


def _df_to_html(df: pd.DataFrame, max_rows: int = 15) -> str:
    if df is None or df.empty:
        return '<div style="color:var(--label-secondary);padding:12px 0;">暂无数据</div>'
    df = df.head(max_rows)
    html = '<table class="data-table"><tr>'
    for col in df.columns:
        html += f'<th>{col}</th>'
    html += '</tr>'
    for _, row in df.iterrows():
        html += '<tr>'
        for val in row:
            if isinstance(val, float):
                s = f"{val:+.2f}%" if abs(val) < 100 else f"{val:.2f}"
            else:
                s = str(val)
            html += f'<td>{s}</td>'
        html += '</tr>'
    html += '</table>'
    return html


def _signals_html(signals: List[str]) -> str:
    colors = ["var(--red)", "var(--orange)", "var(--blue)", "var(--teal)", "var(--purple)"]
    html = ""
    for i, sig in enumerate(signals[:5]):
        color = colors[i % len(colors)]
        html += f'<div class="strategy-item"><div class="strategy-dot" style="background:{color};"></div><div class="strategy-text">{sig}</div></div>'
    return html


def _metrics_html(metrics: List[tuple]) -> str:
    """metrics: [(label, value, color?), ...]"""
    html = ""
    for m in metrics:
        label, value = m[0], m[1]
        color = m[2] if len(m) > 2 else "var(--label)"
        html += f'<div class="metric-row"><span class="metric-label">{label}</span><span class="metric-value" style="color:{color}">{value}</span></div>'
    return html


def _heatmap_svg(sectors: List[Dict], width: int = 380, height: int = 200) -> str:
    if not sectors:
        return ''
    max_abs = max(abs(s.get("change_pct", 0)) for s in sectors) if sectors else 1
    cells = []
    cols, rows = 3, (len(sectors) + 2) // 3
    cell_w, cell_h = width / cols, height / rows
    for i, s in enumerate(sectors):
        col, row = i % cols, i // cols
        x, y = col * cell_w + 3, row * cell_h + 3
        w, h = cell_w - 6, cell_h - 6
        pct = s.get("change_pct", 0)
        intensity = abs(pct) / max_abs if max_abs > 0 else 0
        color = "#30D158" if pct > 0 else "#FF453A"
        bg_opacity = 0.08 + intensity * 0.17
        cells.append(
            f'<g><rect x="{x:.0f}" y="{y:.0f}" width="{w:.0f}" height="{h:.0f}" rx="8" fill="{color}" fill-opacity="{bg_opacity:.2f}"/>'
            f'<text x="{x+w/2:.0f}" y="{y+h/2-4:.0f}" text-anchor="middle" fill="{color}" font-size="13" font-weight="600">{s.get("name","")}</text>'
            f'<text x="{x+w/2:.0f}" y="{y+h/2+12:.0f}" text-anchor="middle" fill="{color}" font-size="12" font-weight="500">{pct:+.2f}%</text></g>'
        )
    return f'<svg viewBox="0 0 {width} {height}" style="width:100%;">{"".join(cells)}</svg>'


# ============================================================================
# 模块渲染器注册表
# ============================================================================

RENDERERS = {}


def register(name: str):
    def decorator(fn):
        RENDERERS[name] = fn
        return fn
    return decorator


# ============================================================================
# 1. index_tech - 指数技术分析
# ============================================================================

@register("index_tech")
def render_index_tech(result) -> str:
    data = result.data
    perf = data.get("core_performance", [])
    if not perf:
        return _card("指数技术面", "<p style='color:var(--label-secondary)'>暂无指数数据</p>")
    
    rows = ""
    for p in perf:
        cp = p.get("涨跌幅", 0)
        cls = _color_class(cp)
        rows += f'<tr><td>{p.get("名称","")}</td><td class="cell-right">{p.get("成交额(亿)",0):.0f}亿</td><td class="cell-right {cls}">{cp:+.2f}%</td></tr>'
    
    spread = data.get("large_small_spread")
    spread_html = f'<div class="card-subtitle">大盘-小盘价差: <span style="color:{_color_val(spread)}">{spread:+.2f}%</span></div>' if spread else ""
    
    content = spread_html + f'<table class="data-table"><tr><th>指数</th><th class="cell-right">成交额</th><th class="cell-right">涨跌</th></tr>{rows}</table>'
    return _card("指数技术面", content, delay=1)


# ============================================================================
# 2. capital_flow - 资金面分析
# ============================================================================

@register("capital_flow")
def render_capital_flow(result) -> str:
    data = result.data
    total = data.get("total_market_amount", 0)
    ex = data.get("exchange_amount", {})
    
    metrics = [
        ("全市场成交额", f"{total:.0f}亿", "var(--label)"),
        ("沪市", f"{ex.get('沪市',0):.0f}亿", "var(--blue)"),
        ("深市", f"{ex.get('深市',0):.0f}亿", "var(--teal)"),
        ("北交所", f"{ex.get('北交所',0):.0f}亿", "var(--purple)"),
    ]
    
    content = _metrics_html(metrics)
    if result.signals:
        content += '<div class="divider"></div>' + _signals_html(result.signals)
    return _card("资金面全景", content, delay=1)


# ============================================================================
# 3. sector_rotation - 板块轮动
# ============================================================================

@register("sector_rotation")
def render_sector_rotation(result) -> str:
    data = result.data
    sectors = data.get("sector_perf", [])
    if not sectors:
        sectors = [{"name": "银行", "change_pct": 1.25}, {"name": "半导体", "change_pct": -1.85}]
    
    content = _heatmap_svg(sectors)
    style = data.get("style_bias", "")
    if style:
        content = f'<div class="card-subtitle">风格偏向: <span class="tag {_tag_class(style)}">{style}</span></div>' + content
    return _card("板块轮动", content, delay=1)


# ============================================================================
# 4. sentiment - 情绪量化
# ============================================================================

@register("sentiment")
def render_sentiment(result) -> str:
    data = result.data
    up = data.get("up_count", 0)
    down = data.get("down_count", 0)
    flat = data.get("flat_count", 0)
    total = up + down + flat or 1
    
    profit_ratio = round(up / total * 100, 1)
    ud_ratio = f"{up}:{down}" if down > 0 else f"{up}:0"
    
    limit_up = data.get("limit_up", 0)
    limit_down = data.get("limit_down", 0)
    score = data.get("sentiment_score", 5.0)
    
    label_text = "贪婪" if score >= 7 else "中性" if score >= 4 else "恐慌"
    label_color = "var(--green)" if score >= 7 else "var(--orange)" if score >= 4 else "var(--red)"
    
    # 仪表盘SVG
    score_pct = (score - 1) / 9
    ptr_x = int(100 - 45 * (score_pct - 0.5) * 2)
    ptr_y = int(55 + 30 * abs(score_pct - 0.5))
    gauge = (
        f'<svg viewBox="0 0 200 110" style="width:180px;">'
        f'<path d="M 20 100 A 80 80 0 0 1 180 100" fill="none" stroke="#2C2C2E" stroke-width="12" stroke-linecap="round"/>'
        f'<path d="M 20 100 A 80 80 0 0 1 100 20" fill="none" stroke="#FF453A" stroke-width="12" stroke-linecap="round"/>'
        f'<path d="M 100 20 A 80 80 0 0 1 180 100" fill="none" stroke="#30D158" stroke-width="12" stroke-linecap="round"/>'
        f'<circle cx="100" cy="100" r="6" fill="#FFD60A"/>'
        f'<line x1="100" y1="100" x2="{ptr_x}" y2="{ptr_y}" stroke="#FFD60A" stroke-width="3" stroke-linecap="round"/>'
        f'<text x="100" y="125" text-anchor="middle" fill="#8E8E93" font-size="11">{label_text}</text></svg>'
    )
    
    content = (
        f'<div style="display:flex;justify-content:space-between;margin-bottom:12px;">'
        f'<div style="text-align:center;flex:1;"><div style="font-size:13px;color:var(--label-secondary);">赚钱效应</div>'
        f'<div style="font-size:24px;font-weight:700;color:var(--orange);">{profit_ratio}%</div></div>'
        f'<div style="text-align:center;flex:1;"><div style="font-size:13px;color:var(--label-secondary);">涨跌比</div>'
        f'<div style="font-size:24px;font-weight:700;color:var(--red);">{ud_ratio}</div></div>'
        f'<div style="text-align:center;flex:1;"><div style="font-size:13px;color:var(--label-secondary);">恐慌贪婪</div>'
        f'<div style="font-size:24px;font-weight:700;color:{label_color};">{score:.1f}</div></div></div>'
        f'<div class="gauge-container">{gauge}</div>'
    )
    
    if limit_up or limit_down:
        content += f'<div class="divider"></div>'
        content += f'<div style="display:flex;justify-content:space-around;font-size:14px;">'
        content += f'<span style="color:var(--red)">跌停 {limit_down}家</span>'
        content += f'<span style="color:var(--green)">涨停 {limit_up}家</span></div>'
    
    return _card("情绪量化", content, delay=2)


# ============================================================================
# 5. stock_scanner - 个股扫描
# ============================================================================

@register("stock_scanner")
def render_stock_scanner(result) -> str:
    tables = result.tables
    html = ""
    for name, df in tables.items():
        html += f'<div style="font-size:15px;font-weight:600;margin:12px 0 8px;color:var(--label-secondary)">{name}</div>'
        html += _df_to_html(df, max_rows=8)
    if not html:
        html = "<p style='color:var(--label-secondary)'>暂无扫描结果</p>"
    return _card("个股扫描", html, delay=2)


# ============================================================================
# 6. valuation - 估值分析
# ============================================================================

@register("valuation")
def render_valuation(result) -> str:
    data = result.data
    pe = data.get("market_pe_ttm")
    pb = data.get("market_pb")
    html = ""
    if pe: html += f'<div class="metric-row"><span class="metric-label">全市场PE(TTM)</span><span class="metric-value">{pe:.2f}</span></div>'
    if pb: html += f'<div class="metric-row"><span class="metric-label">全市场PB</span><span class="metric-value">{pb:.2f}</span></div>'
    if result.signals:
        html += '<div class="divider"></div>' + _signals_html(result.signals)
    if not html:
        html = "<p style='color:var(--label-secondary)'>暂无估值数据</p>"
    return _card("估值分析", html, delay=2)


# ============================================================================
# 7. chips_module - 筹码分析
# ============================================================================

@register("chips_module")
def render_chips(result) -> str:
    data = result.data
    html = ""
    for k, v in data.items():
        if isinstance(v, (int, float)):
            html += f'<div class="metric-row"><span class="metric-label">{k}</span><span class="metric-value">{v:.2f}</span></div>'
    if result.signals:
        html += '<div class="divider"></div>' + _signals_html(result.signals)
    return _card("筹码分布", html or "<p style='color:var(--label-secondary)'>暂无筹码数据</p>", delay=2)


# ============================================================================
# 8. volatility_module - 波动率
# ============================================================================

@register("volatility_module")
def render_volatility(result) -> str:
    data = result.data
    vix = data.get("vix", data.get("market_volatility", 0))
    html = f'<div class="metric-row"><span class="metric-label">市场波动率</span><span class="metric-value" style="color:{_color_val(vix-20)}">{vix:.2f}%</span></div>'
    if result.signals:
        html += '<div class="divider"></div>' + _signals_html(result.signals)
    return _card("波动率分析", html, delay=2)


# ============================================================================
# 9. patterns_module - 形态识别
# ============================================================================

@register("patterns_module")
def render_patterns(result) -> str:
    data = result.data
    patterns = data.get("patterns", [])
    if not patterns:
        return _card("形态识别", "<p style='color:var(--label-secondary)'>未识别显著形态</p>", delay=2)
    
    html = ""
    for p in patterns[:5]:
        html += f'<div class="strategy-item"><div class="strategy-dot" style="background:var(--blue);"></div><div class="strategy-text">{p}</div></div>'
    return _card("形态识别", html, delay=2)


# ============================================================================
# 10. relative_strength - 相对强弱
# ============================================================================

@register("relative_strength")
def render_relative_strength(result) -> str:
    data = result.data
    rs = data.get("rs_stocks", [])
    if not rs:
        return _card("相对强弱", "<p style='color:var(--label-secondary)'>暂无RS数据</p>", delay=2)
    
    rows = ""
    for r in rs[:8]:
        cp = r.get("change_pct", 0)
        cls = _color_class(cp)
        rows += f'<tr><td>{r.get("name","")}</td><td class="cell-right {cls}">{cp:+.2f}%</td><td class="cell-right">{r.get("rs_score",0):.1f}</td></tr>'
    
    content = f'<table class="data-table"><tr><th>标的</th><th class="cell-right">涨跌</th><th class="cell-right">RS评分</th></tr>{rows}</table>'
    return _card("相对强弱", content, delay=2)


# ============================================================================
# 11. gaps_module - 缺口分析
# ============================================================================

@register("gaps_module")
def render_gaps(result) -> str:
    data = result.data
    gaps = data.get("gaps", [])
    if not gaps:
        return _card("缺口分析", "<p style='color:var(--label-secondary)'>未检测到显著缺口</p>", delay=3)
    
    html = ""
    for g in gaps[:5]:
        html += f'<div class="strategy-item"><div class="strategy-dot" style="background:var(--orange);"></div><div class="strategy-text">{g}</div></div>'
    return _card("缺口分析", html, delay=3)


# ============================================================================
# 12. scoring_module - 综合评分
# ============================================================================

@register("scoring_module")
def render_scoring(result) -> str:
    data = result.data
    score = data.get("total_score", 0)
    grade = data.get("grade", "--")
    
    color = "var(--green)" if score >= 70 else "var(--orange)" if score >= 50 else "var(--red)"
    
    content = (
        f'<div style="text-align:center;padding:16px 0;">'
        f'<div style="font-size:48px;font-weight:700;color:{color};letter-spacing:-0.03em;">{score:.0f}</div>'
        f'<div style="font-size:17px;color:var(--label-secondary);margin-top:4px;">综合评分 · {grade}</div></div>'
    )
    
    breakdown = data.get("breakdown", {})
    if breakdown:
        content += '<div class="divider"></div>'
        for k, v in breakdown.items():
            content += f'<div class="metric-row"><span class="metric-label">{k}</span><span class="metric-value">{v:.0f}分</span></div>'
    
    return _card("综合评分", content, delay=3)


# ============================================================================
# 13. breadth_module - 市场广度
# ============================================================================

@register("breadth_module")
def render_breadth(result) -> str:
    data = result.data
    adv = data.get("advance_decline", {})
    html = ""
    for k, v in adv.items():
        html += f'<div class="metric-row"><span class="metric-label">{k}</span><span class="metric-value">{v}</span></div>'
    if result.signals:
        html += '<div class="divider"></div>' + _signals_html(result.signals)
    return _card("市场广度", html or "<p style='color:var(--label-secondary)'>暂无广度数据</p>", delay=3)


# ============================================================================
# 14. limit_up_ladder - 涨停梯队
# ============================================================================

@register("limit_up_ladder")
def render_limit_up_ladder(result) -> str:
    data = result.data
    ladder = data.get("ladder", [])
    if not ladder:
        return _card("涨停梯队", "<p style='color:var(--label-secondary)'>暂无涨停梯队数据</p>", delay=3)
    
    rows = ""
    for item in ladder[:10]:
        rows += f'<tr><td>{item.get("name","")}</td><td class="cell-right">{item.get("boards",0)}板</td><td class="cell-right" style="color:var(--red)">+{item.get("change_pct",0):.2f}%</td></tr>'
    
    content = f'<table class="data-table"><tr><th>标的</th><th class="cell-right">连板</th><th class="cell-right">涨幅</th></tr>{rows}</table>'
    return _card("涨停梯队", content, delay=3)


# ============================================================================
# 15. strategy_generator - 策略生成
# ============================================================================

@register("strategy_generator")
def render_strategy(result) -> str:
    data = result.data
    outlook = data.get("outlook", "中性")
    support = data.get("support", "--")
    resistance = data.get("resistance", "--")
    position = data.get("position", "50%")
    
    tag = _tag_class(outlook)
    
    content = f'<div style="margin-bottom:12px;"><span class="tag {tag}">{outlook}</span></div>'
    content += f'<div class="metric-row"><span class="metric-label">支撑</span><span class="metric-value">{support}</span></div>'
    content += f'<div class="metric-row"><span class="metric-label">压力</span><span class="metric-value">{resistance}</span></div>'
    content += f'<div class="metric-row"><span class="metric-label">建议仓位</span><span class="metric-value" style="color:var(--blue)">{position}</span></div>'
    
    strategies = data.get("strategies", [])
    if strategies:
        content += '<div style="font-size:15px;font-weight:600;margin:16px 0 8px;">板块配置</div>'
        strat_colors = {"主攻": "var(--green)", "防御": "var(--blue)", "回避": "var(--red)"}
        for s in strategies:
            color = strat_colors.get(s.get("type", ""), "var(--orange)")
            content += f'<div class="strategy-item"><div class="strategy-dot" style="background:{color};"></div><div class="strategy-text"><strong>{s.get("type","")}</strong>：{s.get("content","")}</div></div>'
    
    if result.signals:
        content += '<div class="divider"></div>' + _signals_html(result.signals)
    
    return _card("明日策略", content, delay=3)


# ============================================================================
# 16. order_book_module - 盘口分析
# ============================================================================

@register("order_book_module")
def render_order_book(result) -> str:
    data = result.data
    html = ""
    for k, v in data.items():
        if isinstance(v, (int, float)):
            html += f'<div class="metric-row"><span class="metric-label">{k}</span><span class="metric-value">{v:.2f}</span></div>'
    if result.signals:
        html += '<div class="divider"></div>' + _signals_html(result.signals)
    return _card("盘口分析", html or "<p style='color:var(--label-secondary)'>暂无盘口数据</p>", delay=3)


# ============================================================================
# 17. cost_deviation_module - 成本偏离
# ============================================================================

@register("cost_deviation_module")
def render_cost_deviation(result) -> str:
    data = result.data
    html = ""
    for k, v in data.items():
        if isinstance(v, (int, float)):
            html += f'<div class="metric-row"><span class="metric-label">{k}</span><span class="metric-value" style="color:{_color_val(v)}">{v:+.2f}%</span></div>'
    return _card("成本偏离", html or "<p style='color:var(--label-secondary)'>暂无偏离数据</p>", delay=3)


# ============================================================================
# 18. intraday_momentum_module - 日内动量
# ============================================================================

@register("intraday_momentum_module")
def render_intraday_momentum(result) -> str:
    data = result.data
    html = ""
    for k, v in data.items():
        if isinstance(v, (int, float)):
            html += f'<div class="metric-row"><span class="metric-label">{k}</span><span class="metric-value">{v:.2f}</span></div>'
    if result.signals:
        html += '<div class="divider"></div>' + _signals_html(result.signals)
    return _card("日内动量", html or "<p style='color:var(--label-secondary)'>暂无动量数据</p>", delay=3)


# ============================================================================
# 19. cap_tier_module - 市值分层
# ============================================================================

@register("cap_tier_module")
def render_cap_tier(result) -> str:
    data = result.data
    tiers = data.get("tier_perf", [])
    if not tiers:
        return _card("市值分层", "<p style='color:var(--label-secondary)'>暂无分层数据</p>", delay=3)
    
    rows = ""
    for t in tiers:
        cp = t.get("avg_change", 0)
        cls = _color_class(cp)
        rows += f'<tr><td>{t.get("tier","")}</td><td class="cell-right {cls}">{cp:+.2f}%</td><td class="cell-right">{t.get("count",0)}只</td></tr>'
    
    content = f'<table class="data-table"><tr><th>市值档</th><th class="cell-right">平均涨跌</th><th class="cell-right">家数</th></tr>{rows}</table>'
    return _card("市值分层", content, delay=3)


# ============================================================================
# 20. etf_analysis_module - ETF分析
# ============================================================================

@register("etf_analysis_module")
def render_etf_analysis(result) -> str:
    data = result.data
    etfs = data.get("etf_perf", [])
    if not etfs:
        return _card("ETF分析", "<p style='color:var(--label-secondary)'>暂无ETF数据</p>", delay=3)
    
    rows = ""
    for e in etfs[:10]:
        cp = e.get("change_pct", 0)
        cls = _color_class(cp)
        rows += f'<tr><td>{e.get("name","")}</td><td class="cell-right">{e.get("amount",0):.1f}亿</td><td class="cell-right {cls}">{cp:+.2f}%</td></tr>'
    
    content = f'<table class="data-table"><tr><th>ETF</th><th class="cell-right">成交额</th><th class="cell-right">涨跌</th></tr>{rows}</table>'
    return _card("ETF分析", content, delay=3)


# ============================================================================
# 21. stock_index_analyzer - 个股/指数深度分析
# ============================================================================

@register("stock_index_analyzer")
def render_stock_index_analyzer(result) -> str:
    data = result.data
    html = ""
    for k, v in data.items():
        if isinstance(v, (int, float)):
            html += f'<div class="metric-row"><span class="metric-label">{k}</span><span class="metric-value">{v:.2f}</span></div>'
        elif isinstance(v, str) and len(v) < 50:
            html += f'<div class="metric-row"><span class="metric-label">{k}</span><span class="metric-value">{v}</span></div>'
    
    if result.tables:
        for name, df in result.tables.items():
            html += f'<div style="font-size:15px;font-weight:600;margin:12px 0 8px;color:var(--label-secondary)">{name}</div>'
            html += _df_to_html(df, max_rows=6)
    
    if result.signals:
        html += '<div class="divider"></div>' + _signals_html(result.signals)
    
    return _card("深度分析", html or "<p style='color:var(--label-secondary)'>暂无深度数据</p>", delay=3)


# ============================================================================
# 渲染入口
# ============================================================================

def render_module(result) -> str:
    """根据模块名称自动路由到对应渲染器"""
    name = result.module_name if hasattr(result, "module_name") else "unknown"
    renderer = RENDERERS.get(name)
    if renderer:
        return renderer(result)
    # 兜底：通用渲染
    html = f'<div class="card animate-in"><div class="card-title">{name}</div>'
    html += f'<p style="color:var(--label-secondary)">{getattr(result, "summary", "")}</p>'
    if hasattr(result, "signals") and result.signals:
        html += _signals_html(result.signals)
    html += '</div>'
    return html


def render_all(results: List, module_order: List[str] = None) -> str:
    """渲染所有模块结果，按指定顺序组装"""
    if module_order:
        order_map = {name: i for i, name in enumerate(module_order)}
        results = sorted(results, key=lambda r: order_map.get(r.module_name, 999))
    
    return "\n".join(render_module(r) for r in results)


if __name__ == "__main__":
    print(f"已注册 {len(RENDERERS)} 个模块渲染器:")
    for name in sorted(RENDERERS.keys()):
        print(f"  - {name}")
