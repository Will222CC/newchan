#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
apple_css.py - Apple Design System CSS模板
===========================================
基于WWDC设计哲学: 材质深度、弹簧动效、响应式排版、暗黑/浅色双模式
适配: iPhone 15 Pro Max (430x932 viewport)
"""

APPLE_CSS_TEMPLATE = """
:root {
    /* Apple iOS 深色模式调色板 */
    --bg: #000000;
    --bg-elevated: #1C1C1E;
    --bg-secondary: #2C2C2E;
    --bg-tertiary: #3A3A3C;
    --separator: #38383A;
    --separator-light: #48484A;
    --label: #FFFFFF;
    --label-secondary: rgba(235, 235, 245, 0.60);
    --label-tertiary: rgba(235, 235, 245, 0.30);
    --label-quaternary: rgba(235, 235, 245, 0.18);
    --system-blue: #0A84FF;
    --system-green: #30D158;
    --system-red: #FF453A;
    --system-orange: #FF9F0A;
    --system-yellow: #FFD60A;
    --system-teal: #64D2FF;
    --system-indigo: #5E5CE6;
    --system-purple: #BF5AF2;
    --system-pink: #FF375F;
    --system-gray: #8E8E93;
    --system-gray2: #636366;
    --system-gray3: #48484A;
    --system-gray4: #3A3A3C;
    --system-gray5: #2C2C2E;
    --system-gray6: #1C1C1E;
    --glass-bg: rgba(28, 28, 30, 0.72);
    --glass-border: rgba(255, 255, 255, 0.08);
    --shadow-sm: 0 1px 3px rgba(0,0,0,0.3);
    --shadow-md: 0 4px 12px rgba(0,0,0,0.4);
    --shadow-lg: 0 8px 24px rgba(0,0,0,0.5);
    --radius-sm: 8px;
    --radius-md: 12px;
    --radius-lg: 16px;
    --radius-xl: 20px;
    --radius-full: 9999px;
    --spring: cubic-bezier(0.32, 0.72, 0, 1);
    --ease-out: cubic-bezier(0.16, 1, 0.3, 1);
}

@media (prefers-color-scheme: light) {
    :root {
        --bg: #F2F2F7;
        --bg-elevated: #FFFFFF;
        --bg-secondary: #FFFFFF;
        --bg-tertiary: #F2F2F7;
        --separator: #E5E5EA;
        --separator-light: #D1D1D6;
        --label: #000000;
        --label-secondary: rgba(60, 60, 67, 0.60);
        --label-tertiary: rgba(60, 60, 67, 0.30);
        --label-quaternary: rgba(60, 60, 67, 0.18);
        --glass-bg: rgba(255, 255, 255, 0.72);
        --glass-border: rgba(0, 0, 0, 0.06);
        --shadow-sm: 0 1px 3px rgba(0,0,0,0.08);
        --shadow-md: 0 4px 12px rgba(0,0,0,0.1);
        --shadow-lg: 0 8px 24px rgba(0,0,0,0.12);
    }
}

* {
    margin: 0;
    padding: 0;
    box-sizing: border-box;
    -webkit-tap-highlight-color: transparent;
    -webkit-font-smoothing: antialiased;
    -moz-osx-font-smoothing: grayscale;
}

html {
    scroll-behavior: smooth;
}

body {
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "SF Pro Text", "Segoe UI", Roboto, sans-serif;
    background: var(--bg);
    color: var(--label);
    width: 100%;
    max-width: 430px;
    margin: 0 auto;
    min-height: 100vh;
    padding-bottom: env(safe-area-inset-bottom);
    letter-spacing: -0.01em;
    line-height: 1.5;
    overflow-x: hidden;
}

/* ===== 导航栏毛玻璃 ===== */
.nav-blur {
    position: sticky;
    top: 0;
    z-index: 100;
    background: var(--glass-bg);
    backdrop-filter: blur(20px) saturate(180%);
    -webkit-backdrop-filter: blur(20px) saturate(180%);
    border-bottom: 0.5px solid var(--glass-border);
    padding: 12px 20px;
    padding-top: max(12px, env(safe-area-inset-top));
    transition: all 0.3s var(--spring);
}

.nav-title {
    font-size: 17px;
    font-weight: 600;
    text-align: center;
    letter-spacing: -0.02em;
}

.nav-subtitle {
    font-size: 13px;
    color: var(--label-secondary);
    text-align: center;
    margin-top: 2px;
    font-weight: 400;
}

/* ===== 卡片系统 ===== */
.card {
    background: var(--bg-elevated);
    border-radius: var(--radius-lg);
    margin: 12px 16px;
    padding: 16px;
    border: 0.5px solid var(--separator);
    box-shadow: var(--shadow-sm);
    transition: transform 0.3s var(--spring), box-shadow 0.3s var(--spring);
    position: relative;
    overflow: hidden;
}

.card:active {
    transform: scale(0.98);
    box-shadow: var(--shadow-md);
}

.card::before {
    content: '';
    position: absolute;
    top: 0;
    left: 0;
    right: 0;
    height: 1px;
    background: linear-gradient(90deg, transparent, rgba(255,255,255,0.1), transparent);
}

.card-title {
    font-size: 20px;
    font-weight: 700;
    letter-spacing: -0.03em;
    margin-bottom: 12px;
    line-height: 1.2;
}

.card-subtitle {
    font-size: 13px;
    color: var(--label-secondary);
    margin-bottom: 12px;
    font-weight: 400;
}

/* ===== Hero 大数字区域 ===== */
.hero-section {
    padding: 8px 0 4px;
}

.hero-label {
    font-size: 13px;
    color: var(--label-secondary);
    font-weight: 500;
    margin-bottom: 4px;
    text-transform: uppercase;
    letter-spacing: 0.02em;
}

.hero-index {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    margin-bottom: 4px;
}

.hero-value {
    font-size: 34px;
    font-weight: 700;
    letter-spacing: -0.03em;
    font-variant-numeric: tabular-nums;
    line-height: 1.1;
}

.hero-change {
    font-size: 17px;
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    display: flex;
    align-items: center;
    gap: 4px;
}

.hero-desc {
    font-size: 15px;
    color: var(--label-secondary);
    font-weight: 400;
}

.change-negative { color: var(--system-red); }
.change-positive { color: var(--system-green); }
.change-neutral { color: var(--system-orange); }

/* ===== 数据表格 ===== */
.data-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 15px;
}

.data-table th {
    text-align: left;
    color: var(--label-secondary);
    font-weight: 400;
    padding: 8px 0;
    border-bottom: 0.5px solid var(--separator);
    font-size: 13px;
    letter-spacing: 0.02em;
}

.data-table td {
    padding: 10px 0;
    border-bottom: 0.5px solid var(--separator);
    font-variant-numeric: tabular-nums;
    font-weight: 400;
}

.data-table tr:last-child td { border-bottom: none; }

.data-table .cell-right { text-align: right; }
.data-table .cell-center { text-align: center; }

/* ===== 标签系统 ===== */
.tag {
    display: inline-flex;
    align-items: center;
    padding: 4px 10px;
    border-radius: var(--radius-full);
    font-size: 13px;
    font-weight: 500;
    line-height: 1;
    gap: 4px;
}

.tag-blue { background: rgba(10, 132, 255, 0.15); color: var(--system-blue); }
.tag-green { background: rgba(48, 209, 88, 0.15); color: var(--system-green); }
.tag-red { background: rgba(255, 69, 58, 0.15); color: var(--system-red); }
.tag-orange { background: rgba(255, 159, 10, 0.15); color: var(--system-orange); }
.tag-gray { background: var(--bg-tertiary); color: var(--label-secondary); }

/* ===== 策略列表 ===== */
.strategy-list { }

.strategy-item {
    display: flex;
    align-items: flex-start;
    gap: 12px;
    padding: 12px 0;
    border-bottom: 0.5px solid var(--separator);
    transition: background 0.2s ease;
}

.strategy-item:last-child { border-bottom: none; }

.strategy-dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    margin-top: 7px;
    flex-shrink: 0;
    box-shadow: 0 0 6px currentColor;
}

.strategy-text {
    font-size: 15px;
    line-height: 1.55;
    color: var(--label-secondary);
    flex: 1;
}

.strategy-text strong {
    color: var(--label);
    font-weight: 600;
}

/* ===== 情绪仪表盘 ===== */
.gauge-container {
    display: flex;
    justify-content: center;
    align-items: center;
    padding: 16px 0;
}

.gauge-value {
    font-size: 28px;
    font-weight: 700;
    font-variant-numeric: tabular-nums;
    letter-spacing: -0.02em;
}

.gauge-label {
    font-size: 13px;
    color: var(--label-secondary);
    text-align: center;
    margin-top: 4px;
}

/* ===== 热力图网格 ===== */
.heatmap-grid {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 8px;
    margin-top: 8px;
}

.heatmap-cell {
    border-radius: var(--radius-md);
    padding: 10px 6px;
    text-align: center;
    transition: transform 0.2s var(--spring);
    position: relative;
    overflow: hidden;
}

.heatmap-cell:active { transform: scale(0.95); }

.heatmap-name {
    font-size: 13px;
    font-weight: 600;
    margin-bottom: 4px;
}

.heatmap-pct {
    font-size: 15px;
    font-weight: 700;
    font-variant-numeric: tabular-nums;
}

/* ===== 进度条 ===== */
.progress-bar {
    height: 4px;
    border-radius: var(--radius-full);
    background: var(--bg-tertiary);
    overflow: hidden;
    margin: 8px 0;
}

.progress-fill {
    height: 100%;
    border-radius: var(--radius-full);
    transition: width 0.6s var(--ease-out);
}

/* ===== 分隔线 ===== */
.divider {
    height: 0.5px;
    background: var(--separator);
    margin: 8px 0;
}

/* ===== 底部安全区 ===== */
.safe-bottom {
    height: max(20px, env(safe-area-inset-bottom));
}

/* ===== 动画 ===== */
@keyframes fadeInUp {
    from { opacity: 0; transform: translateY(20px); }
    to { opacity: 1; transform: translateY(0); }
}

@keyframes pulse {
    0%, 100% { opacity: 1; }
    50% { opacity: 0.6; }
}

.animate-in {
    animation: fadeInUp 0.5s var(--ease-out) forwards;
}

.animate-delay-1 { animation-delay: 0.1s; }
.animate-delay-2 { animation-delay: 0.2s; }
.animate-delay-3 { animation-delay: 0.3s; }

/* ===== 响应式 ===== */
@media (max-width: 390px) {
    .card { margin: 10px 12px; padding: 14px; }
    .hero-value { font-size: 30px; }
    .heatmap-grid { grid-template-columns: repeat(2, 1fr); }
}
"""


def get_css() -> str:
    """返回Apple Design CSS模板"""
    return APPLE_CSS_TEMPLATE.strip()


def get_mini_css() -> str:
    """返回精简版CSS（用于嵌入）"""
    return APPLE_CSS_TEMPLATE.strip()


if __name__ == "__main__":
    print(f"CSS模板长度: {len(get_css())} 字符")
