# -*- coding: utf-8 -*-
"""盘中定时快照采集调度器 (Intraday Snapshot Scheduler)

版本：1.0.0
功能：
  1. 每15分钟自动采集全市场快照
  2. 保存路径: market_data/YYYY/MM/DD/snapshots/snapshot_HHMM.parquet
  3. 同时保存异常信号: alerts_HHMM.json
  4. 支持手动触发和定时触发
  5. 支持交易时间过滤（9:15-15:00，周一到周五）

使用方法：
    # 启动定时任务（后台运行）
    python intraday_snapshot_scheduler.py --daemon

    # 手动触发一次采集
    python intraday_snapshot_scheduler.py --once

    # 指定日期目录
    python intraday_snapshot_scheduler.py --date 20260820

    # 指定间隔（分钟）
    python intraday_snapshot_scheduler.py --interval 15
"""

import sys
import os
import argparse
import time
import json
import signal
from pathlib import Path
from datetime import datetime, time as dt_time, timedelta
from typing import Optional

import pandas as pd

sys.path.insert(0, '/mnt/agents/output')

from market_analyzer.data.a_stock_data_apis import TencentQuoteAPI
from market_analyzer.modules.alert_detector import AlertDetector, AlertResult


# =============================================================================
# 配置常量
# =============================================================================

BASE_DIR = Path("/mnt/agents/output/market_data")
DEFAULT_INTERVAL = 15  # 默认15分钟
TZ_OFFSET_HOURS = 8  # 北京时间 = UTC + 8
TRADE_START = dt_time(9, 15)   # 集合竞价开始（北京时间）
TRADE_END = dt_time(15, 0)     # 收盘（北京时间）

# 全市场扫描代码范围（与 sop_market_analysis.py 一致）
ALL_STOCK_CODES = []
ALL_STOCK_CODES += [f"sh{i:06d}" for i in range(600000, 604000)]  # 沪市主板
ALL_STOCK_CODES += [f"sh{i:06d}" for i in range(688000, 689000)]  # 科创板
ALL_STOCK_CODES += [f"sz{i:06d}" for i in range(1, 3000)]        # 深市主板
ALL_STOCK_CODES += [f"sz{i:06d}" for i in range(300000, 301000)] # 创业板

# 板块指数代码（动态扫描用）
SECTOR_INDEX_CODES = [
    "sh000001", "sz399001", "sz399006", "sh000688", "bj899050",
    "sh000016", "sh000300", "sh000905", "sh000852",
    "sh000978", "sh000933", "sz399413", "sh000814",
    "sh000998", "sz399610", "sh000942", "sh000943",
    "sh000941", "sh000948", "sh000819", "sh000820",
    "sh000807", "sh000808", "sh000809", "sh000810",
    "sh000811", "sh000812", "sh000813",
    "sz399440", "sz399441", "sz399974", "sh000816",
    "sh000818", "sh000817", "sh000942",
    "sh000825", "sh000922", "sh000015",
]


# =============================================================================
# 核心采集逻辑
# =============================================================================

class IntradaySnapshotCollector:
    """盘中快照采集器"""
    
    VERSION = "1.0.0"
    
    def __init__(self, interval_minutes: int = DEFAULT_INTERVAL, 
                 base_dir: Path = BASE_DIR, batch_size: int = 400):
        self.interval = interval_minutes
        self.base_dir = Path(base_dir)
        self.batch_size = batch_size
        self.api = TencentQuoteAPI(batch_size=batch_size)
        self.alert_detector = AlertDetector()
        self.last_snapshot_df: Optional[pd.DataFrame] = None
        self.last_snapshot_time: Optional[str] = None
        self.running = False
    
    def get_snapshot_dir(self, date_str: Optional[str] = None) -> Path:
        """获取当日快照目录: market_data/YYYY/MM/DD/snapshots/"""
        now = datetime.now()
        if date_str:
            year, month, day = date_str[:4], date_str[4:6], date_str[6:]
        else:
            year, month, day = now.strftime("%Y"), now.strftime("%m"), now.strftime("%d")
        
        snapshot_dir = self.base_dir / year / month / day / "snapshots"
        snapshot_dir.mkdir(parents=True, exist_ok=True)
        return snapshot_dir
    
    def is_trade_time(self) -> bool:
        """判断当前是否为交易时间（含集合竞价）
        
        使用 timezone(timedelta(hours=8)) 直接获取北京时间，
        不依赖系统时区设置（避免 UTC/北京时间混淆）。
        """
        from datetime import timezone as _timezone, timedelta as _timedelta
        beijing_tz = _timezone(_timedelta(hours=8))
        beijing_now = datetime.now(beijing_tz)
        
        # 周一到周五
        if beijing_now.weekday() >= 5:
            return False
        current_time = beijing_now.time()
        return TRADE_START <= current_time <= TRADE_END
    
    def collect_snapshot(self, date_str: Optional[str] = None) -> Optional[pd.DataFrame]:
        """
        采集一次全市场快照
        
        文件名使用数据实际时间（从API返回的time字段提取），
        而非脚本运行时间，确保文件名与数据时间一致。
        
        Returns:
            DataFrame 或 None（采集失败）
        """
        # 先获取系统时间作为fallback
        now = datetime.now()
        timestamp_fallback = now.strftime("%Y%m%d_%H%M")
        time_str_fallback = now.strftime("%H:%M")
        
        print(f"\n{'='*70}")
        print(f"[Snapshot] {timestamp_fallback} 开始采集全市场快照")
        print(f"{'='*70}")
        
        # 1. 采集核心指数
        print(f"[Snapshot] 采集核心指数...")
        df_index = self.api.get_index_quotes()
        print(f"  → 指数: {len(df_index)} 个")
        
        # 2. 采集重点ETF
        print(f"[Snapshot] 采集重点ETF...")
        df_etf = self.api.get_etf_quotes()
        print(f"  → ETF: {len(df_etf)} 只")
        
        # 3. 采集板块指数
        print(f"[Snapshot] 采集板块指数...")
        df_sectors = self.api.get_batch_quotes(SECTOR_INDEX_CODES)
        print(f"  → 板块: {len(df_sectors)} 个")
        
        # 4. 采集全市场个股
        print(f"[Snapshot] 扫描全市场个股 ({len(ALL_STOCK_CODES)} 只)...")
        df_stocks = self.api.get_batch_quotes(ALL_STOCK_CODES, as_dataframe=True)
        print(f"  → 个股: {len(df_stocks)} 只")
        
        # 5. 合并
        df_all = pd.concat([df_index, df_etf, df_sectors, df_stocks], ignore_index=True)
        
        # 6. 提取数据实际时间（从API返回的time字段）
        # 腾讯API返回格式: 20260820115000 (YYYYMMDDHHMMSS)
        actual_time_str = time_str_fallback
        actual_timestamp = timestamp_fallback
        if 'time' in df_all.columns and not df_all['time'].isna().all():
            try:
                # 取第一个非空time值
                raw_time = df_all['time'].dropna().iloc[0]
                if isinstance(raw_time, str) and len(raw_time) >= 12:
                    # 解析: 20260820115000 -> HH:MM
                    actual_time_str = f"{raw_time[8:10]}:{raw_time[10:12]}"
                    actual_timestamp = f"{raw_time[:8]}_{raw_time[8:12]}"
                    print(f"[Snapshot] 数据实际时间: {actual_time_str} (从API time字段提取)")
                elif isinstance(raw_time, (int, float)):
                    # 数值型时间戳
                    raw_time_str = str(int(raw_time))
                    if len(raw_time_str) >= 12:
                        actual_time_str = f"{raw_time_str[8:10]}:{raw_time_str[10:12]}"
                        actual_timestamp = f"{raw_time_str[:8]}_{raw_time_str[8:12]}"
                        print(f"[Snapshot] 数据实际时间: {actual_time_str} (从API time字段提取)")
            except Exception as e:
                print(f"[Snapshot] 提取数据时间失败，使用系统时间: {e}")
        
        # 7. 添加快照元数据（使用数据实际时间）
        df_all['snapshot_time'] = actual_timestamp
        df_all['snapshot_time_str'] = actual_time_str
        df_all['collection_time'] = timestamp_fallback  # 采集时间（用于记录延迟）
        
        # 8. 数据清洗
        numeric_cols = ['price', 'change_pct', 'volume', 'amount', 'turnover', 
                        'mkt_cap_total', 'high', 'low', 'open', 'close_yesterday']
        for col in numeric_cols:
            if col in df_all.columns:
                df_all[col] = pd.to_numeric(df_all[col], errors='coerce')
        
        print(f"\n[Snapshot] 采集完成: {len(df_all)} 条数据")
        
        # 9. 保存快照（parquet 格式，使用数据实际时间作为文件名）
        snapshot_dir = self.get_snapshot_dir(date_str)
        time_for_filename = actual_time_str.replace(':', '')
        # 文件名格式: snapshot_YYYYMMDDHHMM.parquet
        date_for_filename = date_str or datetime.now().strftime("%Y%m%d")
        filename_timestamp = f"{date_for_filename}{time_for_filename}"
        parquet_path = snapshot_dir / f"snapshot_{filename_timestamp}.parquet"
        
        # 使用 pyarrow 直接写入（避免 pandas to_parquet 兼容性问题）
        import pyarrow as pa
        import pyarrow.parquet as pq
        table = pa.Table.from_pandas(df_all)
        pq.write_table(table, parquet_path, compression="zstd")
        print(f"[Snapshot] Parquet已保存: {parquet_path}")
        
        # 10. 检测异常信号
        print(f"[Snapshot] 检测异常信号...")
        alerts = self.alert_detector.detect(
            df_all, 
            self.last_snapshot_df,
            current_time=actual_time_str,
            previous_time=self.last_snapshot_time
        )
        
        # 11. 保存异常信号（使用数据实际时间）
        alerts_path = snapshot_dir / f"alerts_{filename_timestamp}.json"
        self.alert_detector.save_alerts(alerts, str(alerts_path))
        
        # 12. 打印摘要
        if alerts.has_alerts:
            print(f"\n[Snapshot] ⚠️ 检测到 {len(alerts.all_alerts)} 个异常信号:")
            print(alerts.summary_text())
        else:
            print(f"\n[Snapshot] ✅ 无异常信号")
        
        # 13. 更新上一次快照
        self.last_snapshot_df = df_all
        self.last_snapshot_time = actual_time_str
        
        return df_all
    
    def run_once(self, date_str: Optional[str] = None) -> Optional[pd.DataFrame]:
        """手动触发一次采集"""
        return self.collect_snapshot(date_str)
    
    def run_daemon(self, date_str: Optional[str] = None):
        """后台定时运行"""
        self.running = True
        
        def signal_handler(signum, frame):
            print(f"\n[Scheduler] 收到信号 {signum}，停止调度...")
            self.running = False
        
        signal.signal(signal.SIGINT, signal_handler)
        signal.signal(signal.SIGTERM, signal_handler)
        
        print(f"\n{'='*70}")
        print(f"[Scheduler] 盘中快照调度器启动")
        print(f"[Scheduler] 采集间隔: {self.interval} 分钟")
        print(f"[Scheduler] 交易时间: {TRADE_START.strftime('%H:%M')} - {TRADE_END.strftime('%H:%M')}")
        print(f"[Scheduler] 按 Ctrl+C 停止")
        print(f"{'='*70}\n")
        
        while self.running:
            now = datetime.now()
            
            if self.is_trade_time():
                # 执行采集
                try:
                    self.collect_snapshot(date_str)
                except Exception as e:
                    print(f"[Scheduler] 采集失败: {e}")
                
                # 计算下次采集时间
                next_run = now + timedelta(minutes=self.interval)
                next_run = next_run.replace(second=0, microsecond=0)
                # 对齐到15分钟间隔
                minute = (next_run.minute // self.interval) * self.interval
                next_run = next_run.replace(minute=minute)
                
                wait_seconds = (next_run - datetime.now()).total_seconds()
                if wait_seconds > 0:
                    print(f"[Scheduler] 下次采集: {next_run.strftime('%H:%M')} (等待 {wait_seconds:.0f} 秒)")
                    time.sleep(wait_seconds)
            else:
                # 非交易时间，等待到下一个交易日开盘
                next_open = datetime.combine(now.date(), TRADE_START)
                if now.time() > TRADE_END:
                    next_open += timedelta(days=1)
                    # 跳过周末
                    while next_open.weekday() >= 5:
                        next_open += timedelta(days=1)
                
                wait_seconds = (next_open - now).total_seconds()
                print(f"[Scheduler] 非交易时间，等待到 {next_open.strftime('%Y-%m-%d %H:%M')} (等待 {wait_seconds/3600:.1f} 小时)")
                time.sleep(min(wait_seconds, 3600))  # 最多等1小时再检查


# =============================================================================
# CLI 入口
# =============================================================================

def list_snapshots(date_str: str, base_dir: Path) -> list:
    """列出指定日期的所有可用快照"""
    if date_str:
        year, month, day = date_str[:4], date_str[4:6], date_str[6:]
    else:
        now = datetime.now()
        year, month, day = now.strftime("%Y"), now.strftime("%m"), now.strftime("%d")
    
    snapshot_dir = base_dir / year / month / day / "snapshots"
    if not snapshot_dir.exists():
        print(f"[CLI] 快照目录不存在: {snapshot_dir}")
        return []
    
    snapshots = sorted([f.name for f in snapshot_dir.glob("snapshot_*.parquet")])
    print(f"[CLI] {date_str or '今日'} 可用快照 ({len(snapshots)} 个):")
    for s in snapshots:
        time_part = s.replace("snapshot_", "").replace(".parquet", "")
        print(f"  - {time_part[:2]}:{time_part[2:]}  ({s})")
    return snapshots


def analyze_snapshot(date_str: str, snapshot_time: str, base_dir: Path):
    """调用 sop_market_analysis.py 分析指定快照"""
    import subprocess
    
    cmd = [
        "python", "-m", "sop_market_analysis",
        "--date", date_str or datetime.now().strftime("%Y%m%d"),
        "--snapshot", snapshot_time,
        "--output", str(base_dir),
        "--intraday",
    ]
    
    print(f"[CLI] 执行分析: {' '.join(cmd)}")
    result = subprocess.run(cmd, capture_output=True, text=True, cwd="/mnt/agents/output")
    print(result.stdout)
    if result.stderr:
        print(f"[CLI] 错误: {result.stderr}")
    return result.returncode == 0


def main():
    parser = argparse.ArgumentParser(description="盘中定时快照采集调度器")
    parser.add_argument("--once", action="store_true", 
                        help="手动触发一次采集，不启动定时任务")
    parser.add_argument("--daemon", action="store_true",
                        help="启动后台定时任务")
    parser.add_argument("--date", type=str, default=None,
                        help="指定日期目录，如 20260820")
    parser.add_argument("--interval", type=int, default=DEFAULT_INTERVAL,
                        help=f"采集间隔（分钟），默认 {DEFAULT_INTERVAL}")
    parser.add_argument("--dir", type=str, default=str(BASE_DIR),
                        help=f"数据存储根目录，默认 {BASE_DIR}")
    parser.add_argument("--list", action="store_true",
                        help="列出指定日期的所有可用快照")
    parser.add_argument("--analyze", type=str, default=None,
                        help="分析指定快照，如 1043 (将调用 sop_market_analysis.py --snapshot 1043)")
    parser.add_argument("--analyze-latest", action="store_true",
                        help="分析最新的快照")
    args = parser.parse_args()
    
    collector = IntradaySnapshotCollector(
        interval_minutes=args.interval,
        base_dir=Path(args.dir)
    )
    
    if args.list:
        list_snapshots(args.date, Path(args.dir))
    elif args.analyze:
        date_str = args.date or datetime.now().strftime("%Y%m%d")
        analyze_snapshot(date_str, args.analyze, Path(args.dir))
    elif args.analyze_latest:
        date_str = args.date or datetime.now().strftime("%Y%m%d")
        snapshots = list_snapshots(date_str, Path(args.dir))
        if snapshots:
            latest = snapshots[-1].replace("snapshot_", "").replace(".parquet", "")
            print(f"[CLI] 分析最新快照: {latest[:2]}:{latest[2:]}")
            analyze_snapshot(date_str, latest, Path(args.dir))
        else:
            print("[CLI] 无可用快照，先执行 --once 采集")
    elif args.once:
        print("[CLI] 手动触发一次采集...")
        collector.run_once(args.date)
    elif args.daemon:
        collector.run_daemon(args.date)
    else:
        print("[CLI] 请指定操作:")
        print("  --once           手动触发一次采集")
        print("  --daemon         启动后台定时任务")
        print("  --list           列出可用快照")
        print("  --analyze 1043   分析指定快照")
        print("  --analyze-latest 分析最新快照")
        print("[CLI] 示例:")
        print("  python intraday_snapshot_scheduler.py --once")
        print("  python intraday_snapshot_scheduler.py --daemon --interval 15")
        print("  python intraday_snapshot_scheduler.py --list --date 20260820")
        print("  python intraday_snapshot_scheduler.py --analyze 1043 --date 20260820")


if __name__ == "__main__":
    main()
