#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
便捷入口：个股/指数深度分析
==========================

用法：
    python analyze.py sh600000 --name 浦发银行
    python analyze.py sh000001 --name 上证指数
    python analyze.py sz000001 --name 平安银行

输出：
    - 技术面：趋势/RSI/MACD/布林带/支撑压力
    - 资金面：近期资金流向/换手率趋势
    - 量价关系：量能配合度/量价背离
"""
import sys
sys.path.insert(0, '/mnt/agents/output')

from market_analyzer.modules import analyze_stock


def print_result(result):
    """格式化输出分析结果"""
    print("\n" + "=" * 60)
    print(f"【{result.summary}】")
    print("=" * 60)

    tech = result.data.get("technical", {})
    print("\n▶ 技术面")
    print(f"  趋势判断: {tech.get('trend', 'N/A')}")
    print(f"  RSI(14):  {tech.get('rsi', 'N/A')}")
    macd = tech.get("macd", {})
    print(f"  MACD:     DIF={macd.get('DIF', 'N/A')} DEA={macd.get('DEA', 'N/A')} MACD={macd.get('MACD', 'N/A')}")
    if macd.get("golden_cross"):
        print("  ⚠️ MACD金叉")
    if macd.get("dead_cross"):
        print("  ⚠️ MACD死叉")
    bb = tech.get("bollinger", {})
    print(f"  布林带:   上轨={bb.get('上轨', 'N/A')} 中轨={bb.get('中轨', 'N/A')} 下轨={bb.get('下轨', 'N/A')}")
    print(f"  布林带位置: {bb.get('位置', 'N/A')}%")
    ma = tech.get("ma", {})
    ma_str = "  ".join([f"{k}={v}" for k, v in ma.items()])
    print(f"  均线:     {ma_str}")

    capital = result.data.get("capital", {})
    print("\n▶ 资金面")
    print(f"  20日流向: {capital.get('flow_direction', 'N/A')} (mf_5d={capital.get('mf_5d', 'N/A')} mf_20d={capital.get('mf_20d', 'N/A')})")
    print(f"  换手趋势: {capital.get('turnover_trend', 'N/A')} (近期均换={capital.get('turnover_recent_avg', 'N/A')})")

    vp = result.data.get("volume_price", {})
    print("\n▶ 量价关系")
    print(f"  量/20日均: {vp.get('volume_ratio_to_ma20', 'N/A')}倍")
    print(f"  涨时均量: {vp.get('up_days_avg_vol', 'N/A')} 跌时均量: {vp.get('down_days_avg_vol', 'N/A')}")

    sr = result.data.get("support_resistance", {})
    print("\n▶ 支撑压力")
    print(f"  压力: {sr.get('pressure_3', 'N/A')} → {sr.get('pressure_2', 'N/A')} → {sr.get('pressure_1', 'N/A')}")
    print(f"  现价 → 支撑: {sr.get('support_1', 'N/A')} → {sr.get('support_2', 'N/A')} → {sr.get('support_3', 'N/A')}")

    recent = result.data.get("recent_5d", {})
    print("\n▶ 近5日统计")
    print(f"  累计涨跌: {recent.get('涨跌幅', 'N/A')}%  平均振幅: {recent.get('平均振幅', 'N/A')}%")

    if result.signals:
        print("\n▶ 异常信号")
        for sig in result.signals:
            print(f"  ⚠️ {sig}")

    print("\n" + "=" * 60)


def main():
    import argparse
    parser = argparse.ArgumentParser(
        description="个股/指数深度分析",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="示例:\n  python analyze.py sh600000 --name 浦发银行\n  python analyze.py sh000001 --name 上证指数"
    )
    parser.add_argument("code", help="标的代码，如 sh600000, sz000001, sh000001")
    parser.add_argument("--name", default="", help="标的名称（可选）")
    parser.add_argument("--days", type=int, default=60, help="历史K线天数（默认60）")
    args = parser.parse_args()

    print(f"\n正在分析 {args.code} {args.name} ...")
    result = analyze_stock(args.code, args.name, config={"kline_days": args.days})
    print_result(result)


if __name__ == "__main__":
    main()
