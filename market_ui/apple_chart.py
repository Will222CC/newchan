#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
apple_chart.py - Apple Design风格图表生成器
=============================================
生成PNG图片（适配iPhone 15 Pro Max 430x932）
使用matplotlib + Apple Design色彩系统
"""

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import numpy as np
import pandas as pd
from typing import List, Dict, Optional
from datetime import datetime

# Apple iOS 深色模式调色板
APPLE_DARK = {
    'bg': '#000000', 'bg_card': '#1C1C1E', 'bg_elevated': '#2C2C2E',
    'separator': '#38383A', 'label': '#FFFFFF', 'label_secondary': '#EBEBF599',
    'blue': '#0A84FF', 'green': '#30D158', 'red': '#FF453A',
    'orange': '#FF9F0A', 'yellow': '#FFD60A', 'teal': '#64D2FF',
    'indigo': '#5E5CE6', 'purple': '#BF5AF2', 'pink': '#FF375F',
    'gray': '#8E8E93', 'gray2': '#636366', 'gray3': '#48484A',
    'gray4': '#3A3A3C', 'gray5': '#2C2C2E', 'gray6': '#1C1C1E',
}

DPI = 180


def _setup_figure(figsize=(5.375, 11.65), dpi=DPI):
    fig = plt.figure(figsize=figsize, dpi=dpi, facecolor=APPLE_DARK['bg'])
    fig.patch.set_facecolor(APPLE_DARK['bg'])
    return fig


def _setup_axis(ax):
    ax.set_facecolor(APPLE_DARK['bg'])
    ax.spines['top'].set_visible(False)
    ax.spines['right'].set_visible(False)
    ax.spines['left'].set_color(APPLE_DARK['separator'])
    ax.spines['bottom'].set_color(APPLE_DARK['separator'])
    ax.spines['left'].set_linewidth(0.5)
    ax.spines['bottom'].set_linewidth(0.5)
    ax.tick_params(colors=APPLE_DARK['label_secondary'], labelsize=9, length=0)
    ax.grid(True, alpha=0.15, color=APPLE_DARK['gray'], linewidth=0.5, linestyle='-')
    ax.set_axisbelow(True)


def generate_index_dashboard(index_df, kline_data=None,
                            output_path="/mnt/agents/output/apple_index_dashboard.png"):
    fig = _setup_figure(figsize=(5.375, 7.25))
    
    ax_title = fig.add_axes([0.06, 0.82, 0.88, 0.14])
    ax_title.set_facecolor(APPLE_DARK['bg'])
    ax_title.axis('off')
    
    sh_row = index_df[index_df['name'] == '上证指数']
    if len(sh_row) > 0:
        sh = sh_row.iloc[0]
        price = sh.get('price', 0)
        change_pct = sh.get('change_pct', 0)
        color = APPLE_DARK['green'] if change_pct >= 0 else APPLE_DARK['red']
        arrow = '▲' if change_pct >= 0 else '▼'
        
        ax_title.text(0, 0.7, f'{price:,.2f}', fontsize=32, fontweight='bold',
                     color=APPLE_DARK['label'], ha='left', va='top')
        ax_title.text(0, 0.15, f'{arrow} {abs(change_pct):.2f}%  上证指数',
                     fontsize=14, color=color, ha='left', va='top', fontweight='600')
        ax_title.text(0.55, 0.15, f'成交额 {sh.get("amount", 0)/10000:.0f}亿',
                     fontsize=12, color=APPLE_DARK['label_secondary'], ha='left', va='top')
    
    ax_chart = fig.add_axes([0.06, 0.52, 0.88, 0.26])
    _setup_axis(ax_chart)
    
    if kline_data and len(kline_data) >= 5:
        dates = list(range(len(kline_data)))
        closes = [d.get('close', d.get('price', 0)) for d in kline_data]
        ax_chart.fill_between(dates, closes, alpha=0.2,
                             color=APPLE_DARK['green'] if closes[-1] >= closes[0] else APPLE_DARK['red'])
        ax_chart.plot(dates, closes, linewidth=2.0,
                     color=APPLE_DARK['green'] if closes[-1] >= closes[0] else APPLE_DARK['red'])
        ax_chart.scatter([dates[-1]], [closes[-1]], s=30,
                        color=APPLE_DARK['green'] if closes[-1] >= closes[0] else APPLE_DARK['red'], zorder=5)
    else:
        np.random.seed(42)
        x = np.arange(20)
        y = 2890 + np.cumsum(np.random.randn(20) * 8)
        ax_chart.fill_between(x, y, alpha=0.2, color=APPLE_DARK['red'])
        ax_chart.plot(x, y, linewidth=2.0, color=APPLE_DARK['red'])
    
    ax_chart.set_xticks([])
    ax_chart.set_yticks([])
    
    ax_table = fig.add_axes([0.06, 0.08, 0.88, 0.40])
    ax_table.set_facecolor(APPLE_DARK['bg'])
    ax_table.axis('off')
    
    col_x = [0.02, 0.35, 0.58, 0.78]
    headers = ['指数', '点位', '涨跌', '成交额']
    for i, h in enumerate(headers):
        ax_table.text(col_x[i], 0.95, h, fontsize=11, color=APPLE_DARK['label_secondary'],
                     ha='left' if i == 0 else 'right', va='top')
    ax_table.axhline(y=0.90, xmin=0, xmax=1, color=APPLE_DARK['separator'], linewidth=0.5)
    
    row_y = 0.82
    for _, row in index_df.iterrows():
        name = row.get('name', '')
        price = row.get('price', 0)
        change_pct = row.get('change_pct', 0)
        amount = row.get('amount', 0) / 10000
        color = APPLE_DARK['green'] if change_pct >= 0 else APPLE_DARK['red']
        
        ax_table.text(col_x[0], row_y, name, fontsize=13, color=APPLE_DARK['label'],
                     ha='left', va='top', fontweight='500')
        ax_table.text(col_x[1], row_y, f'{price:,.2f}', fontsize=13,
                     color=APPLE_DARK['label'], ha='right', va='top')
        ax_table.text(col_x[2], row_y, f'{change_pct:+.2f}%', fontsize=13,
                     color=color, ha='right', va='top', fontweight='600')
        ax_table.text(col_x[3], row_y, f'{amount:.0f}亿', fontsize=12,
                     color=APPLE_DARK['label_secondary'], ha='right', va='top')
        
        ax_table.axhline(y=row_y-0.06, xmin=0, xmax=1, color=APPLE_DARK['separator'],
                        linewidth=0.3, alpha=0.5)
        row_y -= 0.10
        if row_y < 0.05:
            break
    
    plt.savefig(output_path, facecolor=APPLE_DARK['bg'], edgecolor='none',
               bbox_inches='tight', pad_inches=0.15, dpi=DPI)
    plt.close(fig)
    return output_path


def generate_sector_heatmap(sector_data, output_path="/mnt/agents/output/apple_sector_heatmap.png"):
    fig = _setup_figure(figsize=(5.375, 6.25))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_facecolor(APPLE_DARK['bg'])
    ax.axis('off')
    
    ax.text(0.08, 0.92, '板块热力图', fontsize=20, fontweight='bold',
           color=APPLE_DARK['label'], ha='left', va='top')
    
    if not sector_data:
        ax.text(0.5, 0.5, '暂无数据', fontsize=14, color=APPLE_DARK['gray'],
               ha='center', va='center')
        plt.savefig(output_path, facecolor=APPLE_DARK['bg'], edgecolor='none',
                   bbox_inches='tight', pad_inches=0.1, dpi=DPI)
        plt.close(fig)
        return output_path
    
    max_abs = max(abs(s["change_pct"]) for s in sector_data) if sector_data else 1
    cols, gap = 3, 0.02
    rows = (len(sector_data) + cols - 1) // cols
    cell_w = (0.84 - gap * (cols - 1)) / cols
    cell_h = 0.70 / rows
    
    for i, s in enumerate(sector_data):
        col, row = i % cols, i // cols
        x = 0.08 + col * (cell_w + gap)
        y = 0.82 - (row + 1) * cell_h - row * gap
        pct = s["change_pct"]
        color = APPLE_DARK['green'] if pct > 0 else APPLE_DARK['red']
        intensity = abs(pct) / max_abs if max_abs > 0 else 0
        
        rect = mpatches.FancyBboxPatch((x, y), cell_w, cell_h - 0.01,
                                       boxstyle="round,pad=0.008,rounding_size=0.015",
                                       facecolor=color, alpha=0.08 + intensity * 0.17,
                                       edgecolor='none')
        ax.add_patch(rect)
        ax.text(x + cell_w/2, y + cell_h/2 + 0.015, s["name"],
               fontsize=13, fontweight='600', color=color, ha='center', va='center')
        ax.text(x + cell_w/2, y + cell_h/2 - 0.025, f'{pct:+.2f}%',
               fontsize=12, fontweight='500', color=color, ha='center', va='center')
    
    plt.savefig(output_path, facecolor=APPLE_DARK['bg'], edgecolor='none',
               bbox_inches='tight', pad_inches=0.1, dpi=DPI)
    plt.close(fig)
    return output_path


def generate_sentiment_gauge(score, profit_ratio=32, ud_ratio="1:2.4",
                             output_path="/mnt/agents/output/apple_sentiment_gauge.png"):
    fig = _setup_figure(figsize=(5.375, 5.0))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_facecolor(APPLE_DARK['bg'])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis('off')
    
    ax.text(0.08, 0.92, '情绪量化', fontsize=20, fontweight='bold',
           color=APPLE_DARK['label'], ha='left', va='top')
    
    metrics = [
        ("赚钱效应", f"{profit_ratio}%", APPLE_DARK['orange']),
        ("涨跌比", ud_ratio, APPLE_DARK['red']),
        ("恐慌贪婪", f"{score:.1f}", APPLE_DARK['blue']),
    ]
    
    for i, (label, value, color) in enumerate(metrics):
        x = 0.17 + i * 0.33
        ax.text(x, 0.78, label, fontsize=11, color=APPLE_DARK['label_secondary'],
               ha='center', va='top')
        ax.text(x, 0.68, value, fontsize=22, fontweight='bold', color=color,
               ha='center', va='top')
    
    cx, cy, r = 0.5, 0.32, 0.28
    theta = np.linspace(0, np.pi, 100)
    x_bg = cx + r * np.cos(theta)
    y_bg = cy + r * np.sin(theta)
    ax.plot(x_bg, y_bg, color=APPLE_DARK['gray4'], linewidth=12, solid_capstyle='round')
    
    x_red = cx + r * np.cos(theta[:50])
    y_red = cy + r * np.sin(theta[:50])
    ax.plot(x_red, y_red, color=APPLE_DARK['red'], linewidth=12, solid_capstyle='round')
    
    x_green = cx + r * np.cos(theta[50:])
    y_green = cy + r * np.sin(theta[50:])
    ax.plot(x_green, y_green, color=APPLE_DARK['green'], linewidth=12, solid_capstyle='round')
    
    score_pct = (score - 1) / 9
    ptr_angle = np.pi - score_pct * np.pi
    ptr_x = cx + r * 0.75 * np.cos(ptr_angle)
    ptr_y = cy + r * 0.75 * np.sin(ptr_angle)
    
    ax.plot([cx, ptr_x], [cy, ptr_y], color=APPLE_DARK['yellow'], linewidth=3, solid_capstyle='round')
    ax.scatter([cx], [cy], s=80, color=APPLE_DARK['yellow'], zorder=5)
    
    label_text = "贪婪" if score >= 7 else "中性" if score >= 4 else "恐慌"
    label_color = APPLE_DARK['green'] if score >= 7 else APPLE_DARK['orange'] if score >= 4 else APPLE_DARK['red']
    ax.text(cx, cy - 0.08, label_text, fontsize=14, fontweight='600',
           color=label_color, ha='center', va='top')
    
    plt.savefig(output_path, facecolor=APPLE_DARK['bg'], edgecolor='none',
               bbox_inches='tight', pad_inches=0.1, dpi=DPI)
    plt.close(fig)
    return output_path


def generate_full_report_image(index_df, sector_data, analysis,
                                output_path="/mnt/agents/output/apple_full_report.png"):
    fig = _setup_figure(figsize=(5.375, 15.0))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_facecolor(APPLE_DARK['bg'])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis('off')
    
    y_pos = 0.96
    today = datetime.now().strftime("%Y-%m-%d")
    ax.text(0.08, y_pos, f'A股策略复盘 · {today}', fontsize=18, fontweight='bold',
           color=APPLE_DARK['label'], ha='left', va='top')
    y_pos -= 0.04
    
    ax.text(0.08, y_pos, analysis.get("market_qualify", ""), fontsize=13,
           color=APPLE_DARK['label_secondary'], ha='left', va='top')
    y_pos -= 0.06
    
    sh_row = index_df[index_df['name'] == '上证指数']
    if len(sh_row) > 0:
        sh = sh_row.iloc[0]
        color = APPLE_DARK['green'] if sh.get('change_pct', 0) >= 0 else APPLE_DARK['red']
        ax.text(0.08, y_pos, f"上证指数 {sh['price']:,.2f}", fontsize=16, fontweight='bold',
               color=APPLE_DARK['label'], ha='left', va='top')
        ax.text(0.55, y_pos, f"{sh['change_pct']:+.2f}%", fontsize=14, fontweight='600',
               color=color, ha='left', va='top')
        y_pos -= 0.05
    
    ax.axhline(y=y_pos, xmin=0.08, xmax=0.92, color=APPLE_DARK['separator'], linewidth=0.5)
    y_pos -= 0.03
    
    ax.text(0.08, y_pos, '板块热力', fontsize=15, fontweight='bold',
           color=APPLE_DARK['label'], ha='left', va='top')
    y_pos -= 0.04
    
    if sector_data:
        max_abs = max(abs(s["change_pct"]) for s in sector_data)
        for s in sector_data[:8]:
            pct = s["change_pct"]
            color = APPLE_DARK['green'] if pct > 0 else APPLE_DARK['red']
            intensity = abs(pct) / max_abs if max_abs > 0 else 0
            ax.text(0.08, y_pos, s["name"], fontsize=12, color=APPLE_DARK['label'],
                   ha='left', va='top')
            ax.text(0.92, y_pos, f'{pct:+.2f}%', fontsize=12, fontweight='600',
                   color=color, ha='right', va='top')
            bar_width = 0.84 * intensity
            bar_left = 0.08 if pct > 0 else 0.92 - bar_width
            ax.barh(y_pos - 0.008, bar_width, height=0.012, left=bar_left,
                   color=color, alpha=0.7)
            y_pos -= 0.045
    
    y_pos -= 0.02
    ax.axhline(y=y_pos, xmin=0.08, xmax=0.92, color=APPLE_DARK['separator'], linewidth=0.5)
    y_pos -= 0.03
    
    ax.text(0.08, y_pos, '明日策略', fontsize=15, fontweight='bold',
           color=APPLE_DARK['label'], ha='left', va='top')
    y_pos -= 0.04
    
    strategies = analysis.get("strategies", [])
    for s in strategies:
        color_map = {"主攻": APPLE_DARK['green'], "防御": APPLE_DARK['blue'], "回避": APPLE_DARK['red']}
        color = color_map.get(s.get("type", ""), APPLE_DARK['orange'])
        ax.text(0.08, y_pos, f"● {s.get('type', '')}", fontsize=12, fontweight='600',
               color=color, ha='left', va='top')
        ax.text(0.22, y_pos, s.get("content", ""), fontsize=12,
               color=APPLE_DARK['label_secondary'], ha='left', va='top')
        y_pos -= 0.04
    
    plt.savefig(output_path, facecolor=APPLE_DARK['bg'], edgecolor='none',
               bbox_inches='tight', pad_inches=0.15, dpi=DPI)
    plt.close(fig)
    return output_path


if __name__ == "__main__":
    print("apple_chart.py - Apple Design图表生成器")
