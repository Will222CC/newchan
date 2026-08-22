#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一键修复所有遗留问题"""
import os

modules_dir = "/mnt/agents/output/market_analyzer/modules"

# ========== 1. 修复 sector_rotation.py: agg() 多级列名扁平化 ==========
fpath = os.path.join(modules_dir, "sector_rotation.py")
with open(fpath, "r", encoding="utf-8") as f:
    content = f.read()

# 修复 cap_style 的 agg 多级列名
old = """        if '市值档' in stock_df.columns:
            cap_perf = stock_df.groupby('市值档').agg({
                '涨跌幅': ['mean', 'median', 'count'],
                '成交额(亿)': 'sum',
                '换手率': 'mean'
            }).round(2)
            data['cap_style'] = cap_perf.to_dict()"""
new = """        if '市值档' in stock_df.columns:
            cap_perf = stock_df.groupby('市值档', observed=False).agg({
                '涨跌幅': ['mean', 'median', 'count'],
                '成交额(亿)': 'sum',
                '换手率': 'mean'
            }).round(2)
            # 扁平化多级列名
            cap_perf.columns = ['_'.join(col).strip('_') if isinstance(col, tuple) else col for col in cap_perf.columns]
            data['cap_style'] = cap_perf.to_dict()"""
content = content.replace(old, new)

# 修复 board_perf 的 agg 多级列名
old = """        if '板块' in stock_df.columns:
            board_perf = stock_df.groupby('板块').agg({
                '涨跌幅': ['mean', 'median'],
                '成交额(亿)': 'sum',
                '换手率': 'mean'
            }).round(2)
            data['board_perf'] = board_perf.to_dict()"""
new = """        if '板块' in stock_df.columns:
            board_perf = stock_df.groupby('板块', observed=False).agg({
                '涨跌幅': ['mean', 'median'],
                '成交额(亿)': 'sum',
                '换手率': 'mean'
            }).round(2)
            # 扁平化多级列名
            board_perf.columns = ['_'.join(col).strip('_') if isinstance(col, tuple) else col for col in board_perf.columns]
            data['board_perf'] = board_perf.to_dict()"""
content = content.replace(old, new)

# 修复 board_perf 访问方式（tuple key → 扁平化后的字符串key）
old = """        if 'board_perf' in data:
            board_changes = {k: v for k, v in data['board_perf'].get(('涨跌幅', 'mean'), {}).items()}
            if board_changes.get('科创板', 0) < -5 and board_changes.get('主板', 0) > -3:
                signals.append("科创板大幅跑输主板，科技成长遭遇流动性危机")"""
new = """        if 'board_perf' in data:
            board_changes = {k: v for k, v in data['board_perf'].get('涨跌幅_mean', {}).items()}
            if board_changes.get('科创板', 0) < -5 and board_changes.get('主板', 0) > -3:
                signals.append("科创板大幅跑输主板，科技成长遭遇流动性危机")"""
content = content.replace(old, new)

# 修复 pe_perf groupby
content = content.replace(
    "pe_perf = stock_df.groupby('pe_tier')['涨跌幅'].mean().round(2).to_dict()",
    "pe_perf = stock_df.groupby('pe_tier', observed=False)['涨跌幅'].mean().round(2).to_dict()"
)

with open(fpath, "w", encoding="utf-8") as f:
    f.write(content)
print("✅ sector_rotation.py 修复完成")

# ========== 2. 修复 stock_index_analyzer.py: SinaKLineAPI参数 ==========
fpath = os.path.join(modules_dir, "stock_index_analyzer.py")
with open(fpath, "r", encoding="utf-8") as f:
    content = f.read()

# 查看SinaKLineAPI的实际参数名
content = content.replace(
    'kline_df = self.sina_api.get_daily_kline(code, period=self.config["kline_days"])',
    'kline_df = self.sina_api.get_daily_kline(code, days=self.config["kline_days"])'
)

with open(fpath, "w", encoding="utf-8") as f:
    f.write(content)
print("✅ stock_index_analyzer.py 修复完成")

# ========== 3. 批量修复所有模块的 groupby observed=False ==========
# 扫描所有 .groupby( 调用，如果缺少 observed= 参数则添加
import re

files_to_fix = [
    "capital_flow.py", "sector_rotation.py", "valuation.py",
    "chips_module.py", "volatility_module.py", "patterns_module.py",
    "relative_strength_module.py", "gaps_module.py", "scoring_module.py",
    "breadth_module.py", "limit_up_ladder.py", "order_book_module.py",
    "cost_deviation_module.py", "intraday_momentum_module.py",
    "cap_tier_module.py", "etf_analysis_module.py"
]

for fname in files_to_fix:
    fpath = os.path.join(modules_dir, fname)
    if not os.path.exists(fpath):
        continue
    with open(fpath, "r", encoding="utf-8") as f:
        content = f.read()
    
    original = content
    # 匹配 .groupby('xxx') 或 .groupby("xxx") 但没有 observed= 的
    # 使用正则：groupby( followed by quote, but not followed by observed
    def add_observed(match):
        inner = match.group(1)
        if "observed=" in inner:
            return match.group(0)  # 已有，不修改
        return f".groupby({inner}, observed=False)"
    
    content = re.sub(r"\.groupby\((\s*['\"][^'\"]+['\"]\s*)\)(?!\s*\,\s*observed)", add_observed, content)
    
    # 也匹配 .groupby(变量名) 的情况
    content = re.sub(r"\.groupby\((\s*[a-zA-Z_][a-zA-Z0-9_]*\s*)\)(?!\s*\,\s*observed)", add_observed, content)
    
    if content != original:
        with open(fpath, "w", encoding="utf-8") as f:
            f.write(content)
        print(f"  ✅ {fname} groupby observed=False 已添加")

print("\n全部修复完成！")
