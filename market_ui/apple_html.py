#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
apple_html.py - Apple Design风格HTML报表模板生成器
生成适配iPhone 15 Pro Max的响应式HTML报表，内嵌SVG图表
"""

from typing import List, Dict, Optional
from datetime import datetime
import pandas as pd


def _svg_index_chart(kline_data, width=380, height=140):
    if not kline_data or len(kline_data) < 2:
        return _svg_placeholder("暂无数据", width, height)
    closes = [d.get("close", d.get("price", 0)) for d in kline_data]
    min_val, max_val = min(closes), max(closes)
    range_val = max_val - min_val if max_val != min_val else 1
    points = []
    for i, val in enumerate(closes):
        x = (i / (len(closes) - 1)) * width
        y = height - ((val - min_val) / range_val) * (height - 20) - 10
        points.append(f"{x:.1f},{y:.1f}")
    area_path = f"M0,{height} L" + " L".join(points) + f" L{width},{height} Z"
    is_up = closes[-1] >= closes[0] if closes else False
    color = "#30D158" if is_up else "#FF453A"
    last_y = height - ((closes[-1] - min_val) / range_val) * (height - 20) - 10
    return f'<svg viewBox="0 0 {width} {height}" style="width:100%;" preserveAspectRatio="none">' +         f'<defs><linearGradient id="areaGrad" x1="0" y1="0" x2="0" y2="1">' +         f'<stop offset="0%" stop-color="{color}" stop-opacity="0.25"/>' +         f'<stop offset="100%" stop-color="{color}" stop-opacity="0"/></linearGradient></defs>' +         f'<path d="{area_path}" fill="url(#areaGrad)"/>' +         f'<polyline points="{" ".join(points)}" fill="none" stroke="{color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>' +         f'<circle cx="{width}" cy="{last_y:.1f}" r="3" fill="{color}"/></svg>'


def _svg_placeholder(text, width=380, height=140):
    return f'<svg viewBox="0 0 {width} {height}" style="width:100%;"><text x="{width/2}" y="{height/2}" text-anchor="middle" fill="#8E8E93" font-size="14">{text}</text></svg>'


def _svg_heatmap(sectors, width=380, height=200):
    if not sectors:
        return _svg_placeholder("暂无板块数据", width, height)
    max_abs = max(abs(s["change_pct"]) for s in sectors) if sectors else 1
    cells = []
    cols = 3
    rows = (len(sectors) + 2) // 3
    cell_w, cell_h = width / cols, height / rows
    for i, s in enumerate(sectors):
        col, row = i % cols, i // cols
        x, y = col * cell_w + 3, row * cell_h + 3
        w, h = cell_w - 6, cell_h - 6
        pct = s["change_pct"]
        intensity = abs(pct) / max_abs if max_abs > 0 else 0
        color = "#30D158" if pct > 0 else "#FF453A"
        bg_opacity = 0.08 + intensity * 0.17
        cells.append(
            f'<g><rect x="{x:.0f}" y="{y:.0f}" width="{w:.0f}" height="{h:.0f}" rx="8" fill="{color}" fill-opacity="{bg_opacity:.2f}"/>' +
            f'<text x="{x + w/2:.0f}" y="{y + h/2 - 4:.0f}" text-anchor="middle" fill="{color}" font-size="13" font-weight="600">{s["name"]}</text>' +
            f'<text x="{x + w/2:.0f}" y="{y + h/2 + 12:.0f}" text-anchor="middle" fill="{color}" font-size="12" font-weight="500">{pct:+.2f}%</text></g>'
        )
    return f'<svg viewBox="0 0 {width} {height}" style="width:100%;">' + "".join(cells) + "</svg>"


def _svg_gauge(score, width=200, height=110):
    score_pct = (score - 1) / 9
    ptr_x = int(100 - 45 * (score_pct - 0.5) * 2)
    ptr_y = int(55 + 30 * abs(score_pct - 0.5))
    label_text = "贪婪" if score >= 7 else "中性" if score >= 4 else "恐慌"
    return (
        f'<svg viewBox="0 0 {width} {height}" style="width:180px;">' +
        '<path d="M 20 100 A 80 80 0 0 1 180 100" fill="none" stroke="#2C2C2E" stroke-width="12" stroke-linecap="round"/>' +
        '<path d="M 20 100 A 80 80 0 0 1 100 20" fill="none" stroke="#FF453A" stroke-width="12" stroke-linecap="round" stroke-dasharray="126" stroke-dashoffset="0"/>' +
        '<path d="M 100 20 A 80 80 0 0 1 180 100" fill="none" stroke="#30D158" stroke-width="12" stroke-linecap="round" stroke-dasharray="126" stroke-dashoffset="0"/>' +
        '<circle cx="100" cy="100" r="6" fill="#FFD60A"/>' +
        f'<line x1="100" y1="100" x2="{ptr_x}" y2="{ptr_y}" stroke="#FFD60A" stroke-width="3" stroke-linecap="round"/>' +
        f'<text x="100" y="125" text-anchor="middle" fill="#8E8E93" font-size="11">{label_text}</text></svg>'
    )


def generate_report_html(index_df, etf_df, stock_df, sector_data, analysis,
                         kline_data=None, output_path="/mnt/agents/output/market_report.html"):
    from .apple_css import get_css
    css = get_css()
    today = datetime.now().strftime("%Y年%m月%d日")
    weekday = ["周一","周二","周三","周四","周五","周六","周日"][datetime.now().weekday()]

    sh_index = None
    if index_df is not None and not index_df.empty:
        sh_rows = index_df[index_df["name"] == "上证指数"]
        if len(sh_rows) > 0:
            sh_index = sh_rows.iloc[0]

    index_chart_svg = _svg_index_chart(kline_data or [], 380, 130)
    heatmap_svg = _svg_heatmap(sector_data, 380, 200)
    gauge_svg = _svg_gauge(analysis.get("sentiment_score", 5.0), 200, 110)

    if sh_index is not None:
        sh_price = f"{sh_index['price']:.2f}" if pd.notna(sh_index.get("price")) else "--"
        sh_change_pct = sh_index.get("change_pct", 0)
        sh_change_str = f"{sh_change_pct:+.2f}%"
        sh_is_up = sh_change_pct >= 0
        sh_arrow = "▲" if sh_is_up else "▼"
        sh_color_cls = "change-positive" if sh_is_up else "change-negative"
        sh_amount = f"{sh_index.get('amount', 0)/10000:.0f}"
    else:
        sh_price, sh_change_str, sh_arrow = "--", "--", ""
        sh_color_cls, sh_amount = "change-neutral", "--"

    index_rows = ""
    if index_df is not None and not index_df.empty:
        for _, row in index_df.iterrows():
            cp = row.get("change_pct", 0)
            change_cls = "change-positive" if cp >= 0 else "change-negative"
            amt = row.get("amount", 0) / 10000 if pd.notna(row.get("amount")) else 0
            index_rows += f'<tr><td>{row.get("name", "")}</td><td class="cell-right">{row.get("price", 0):,.2f}</td><td class="cell-right {change_cls}">{cp:+.2f}%</td><td class="cell-right" style="color:var(--label-secondary)">{amt:.0f}亿</td></tr>'

    etf_rows = ""
    if etf_df is not None and not etf_df.empty:
        for _, row in etf_df.iterrows():
            cp = row.get("change_pct", 0)
            change_cls = "change-positive" if cp >= 0 else "change-negative"
            amt = row.get("amount", 0) / 10000 if pd.notna(row.get("amount")) else 0
            etf_rows += f'<tr><td>{row.get("name", "")}</td><td class="cell-right">{row.get("price", 0):.3f}</td><td class="cell-right {change_cls}">{cp:+.2f}%</td><td class="cell-right" style="color:var(--label-secondary)">{amt:.1f}亿</td></tr>'

    signals = analysis.get("signals", [])
    signal_colors = ["var(--system-red)", "var(--system-orange)", "var(--system-blue)", "var(--system-teal)"]
    signals_html = ""
    for i, sig in enumerate(signals[:5]):
        color = signal_colors[i % len(signal_colors)]
        signals_html += f'<div class="strategy-item"><div class="strategy-dot" style="background:{color};"></div><div class="strategy-text"><strong>{sig.get("title", "")}</strong>：{sig.get("desc", "")}</div></div>'

    strategies = analysis.get("strategies", [])
    strat_colors = {"主攻": "var(--system-green)", "防御": "var(--system-blue)", "回避": "var(--system-red)"}
    strategies_html = ""
    for s in strategies:
        color = strat_colors.get(s.get("type", ""), "var(--system-orange)")
        strategies_html += f'<div class="strategy-item"><div class="strategy-dot" style="background:{color};"></div><div class="strategy-text"><strong>{s.get("type", "")}</strong>：{s.get("content", "")}</div></div>'

    watchlist = analysis.get("watchlist", [])
    watch_rows = ""
    for w in watchlist:
        watch_rows += f'<tr><td><strong>{w.get("name", "")}</strong></td><td class="cell-right" style="color:var(--system-blue)">{w.get("logic", "")}</td><td class="cell-right" style="color:var(--label-secondary)">{w.get("watch", "")}</td></tr>'

    sentiment = analysis.get("sentiment", {})
    profit_ratio = sentiment.get("profit_ratio", "--")
    ud_ratio = sentiment.get("ud_ratio", "--")
    sentiment_score_display = sentiment.get("score", "--")

    outlook = analysis.get("outlook", "中性")
    tag_cls = "tag-blue" if outlook == "中性" else ("tag-green" if "乐观" in outlook else "tag-red")

    html = f'''<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover, user-scalable=no">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="theme-color" content="#000000">
<title>A股策略复盘 · {today}</title>
<style>{css}</style>
</head>
<body>
<div class="nav-blur">
<div class="nav-title">A股策略复盘</div>
<div class="nav-subtitle">{today} {weekday}</div>
</div>

<div class="card animate-in">
<div class="hero-section">
<div class="hero-label">上证指数</div>
<div class="hero-index">
<div class="hero-value">{sh_price}</div>
<div class="hero-change {sh_color_cls}">{sh_arrow} {sh_change_str}</div>
</div>
<div class="hero-desc">{analysis.get("market_qualify", "--")} · 成交额 {sh_amount}亿</div>
</div>
{index_chart_svg}
</div>

<div class="card animate-in animate-delay-1">
<div class="card-title">核心指数</div>
<table class="data-table">
<tr><th>指数</th><th class="cell-right">点位</th><th class="cell-right">涨跌</th><th class="cell-right">成交额</th></tr>
{index_rows}
</table>
</div>

<div class="card animate-in animate-delay-1">
<div class="card-title">板块热力</div>
{heatmap_svg}
</div>

<div class="card animate-in animate-delay-2">
<div class="card-title">宽基ETF</div>
<table class="data-table">
<tr><th>ETF</th><th class="cell-right">净值</th><th class="cell-right">涨跌</th><th class="cell-right">成交额</th></tr>
{etf_rows}
</table>
</div>

<div class="card animate-in animate-delay-2">
<div class="card-title">情绪量化</div>
<div style="display:flex; justify-content:space-between; margin-bottom:12px;">
<div style="text-align:center; flex:1;">
<div style="font-size:13px; color:var(--label-secondary);">赚钱效应</div>
<div style="font-size:24px; font-weight:700; color:var(--system-orange);">{profit_ratio}%</div>
</div>
<div style="text-align:center; flex:1;">
<div style="font-size:13px; color:var(--label-secondary);">涨跌比</div>
<div style="font-size:24px; font-weight:700; color:var(--system-red);">{ud_ratio}</div>
</div>
<div style="text-align:center; flex:1;">
<div style="font-size:13px; color:var(--label-secondary);">恐慌贪婪</div>
<div style="font-size:24px; font-weight:700; color:var(--system-blue);">{sentiment_score_display}</div>
</div>
</div>
<div class="gauge-container">{gauge_svg}</div>
</div>

<div class="card animate-in animate-delay-2">
<div class="card-title">关键异常信号</div>
{signals_html}
</div>

<div class="card animate-in animate-delay-3">
<div class="card-title">明日策略</div>
<div style="margin-bottom:12px;"><span class="tag {tag_cls}">{outlook}</span></div>
<table class="data-table" style="font-size:14px; margin-bottom:12px;">
<tr><td style="color:var(--label-secondary); border:none; padding:6px 0;">支撑</td>
<td style="text-align:right; border:none; padding:6px 0; font-weight:600;">{analysis.get("support", "--")}</td></tr>
<tr><td style="color:var(--label-secondary); border:none; padding:6px 0;">压力</td>
<td style="text-align:right; border:none; padding:6px 0; font-weight:600;">{analysis.get("resistance", "--")}</td></tr>
</table>
<div style="font-size:15px; font-weight:600; margin:12px 0 8px;">板块配置</div>
{strategies_html}
<div style="font-size:15px; font-weight:600; margin:16px 0 8px;">仓位纪律</div>
<div class="strategy-text" style="margin-bottom:8px;">
总仓位控制在 <strong>{analysis.get("position", "30%-50%")}</strong>；{analysis.get("position_rule", "")}
</div>
</div>

<div class="card animate-in animate-delay-3">
<div class="card-title">观察清单</div>
<table class="data-table">
<tr><th>标的</th><th class="cell-right">逻辑</th><th class="cell-right">观察要点</th></tr>
{watch_rows}
</table>
</div>

<div class="safe-bottom"></div>
</body>
</html>'''

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html)
    return output_path


if __name__ == "__main__":
    print("apple_html.py - Apple Design HTML报表模板生成器")
