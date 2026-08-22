#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
A股盘中快照定时采集包装器 v3.0 [常驻守护模式]
================================================
启动一次，永久运行。自动跳过周末，每日交易时间自动采集+分析。

上午: 9:25, 9:40, 9:55, 10:10, 10:25, 10:40, 10:55, 11:10, 11:25, 11:31
下午: 13:05, 13:20, 13:35, 13:50, 14:05, 14:20, 14:35, 14:50, 15:01

每15分钟一个快照，11:31/15:01 为收盘快照确保数据完整覆盖
每次快照后自动执行 intraday_analyzer.py 分析
"""

import subprocess
import sys
import time
import importlib.util
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

# 常量
SNAPSHOT_SCRIPT = "/mnt/agents/output/intraday_snapshot_scheduler.py"
ANALYZER_SCRIPT = "/mnt/agents/output/market_analyzer/intraday_analyzer.py"
LOG_DIR = Path("/mnt/agents/output/market_data/logs")
LOG_DIR.mkdir(parents=True, exist_ok=True)

# 交易时间快照点（北京时间，分钟从0点开始计算）
SNAPSHOT_MINUTES = [
    565, 580, 595, 610, 625, 640, 655, 670, 685, 691,   # 上午 9:25-11:31
    785, 800, 815, 830, 845, 860, 875, 890, 901         # 下午 13:05-15:01
]

# Logger 占位，由 setup_logging 初始化
logger = logging.getLogger("snapshot_wrapper")
log_file = None


def setup_logging():
    """初始化/切换每日日志文件"""
    global logger, log_file
    log_file = LOG_DIR / f"snapshot_wrapper_{datetime.now().strftime('%Y%m%d')}.log"
    
    logger = logging.getLogger("snapshot_wrapper")
    logger.setLevel(logging.INFO)
    
    # 清除旧 handlers
    for handler in logger.handlers[:]:
        logger.removeHandler(handler)
        handler.close()
    
    formatter = logging.Formatter('%(asctime)s [%(levelname)s] %(message)s')
    
    # 控制台
    ch = logging.StreamHandler(sys.stdout)
    ch.setFormatter(formatter)
    logger.addHandler(ch)
    
    # 文件
    fh = logging.FileHandler(log_file, encoding='utf-8')
    fh.setFormatter(formatter)
    logger.addHandler(fh)


def get_beijing_now():
    """获取北京时间"""
    return datetime.now(timezone(timedelta(hours=8)))


def get_beijing_minute(dt):
    """获取北京时间从0点开始的分钟数"""
    return dt.hour * 60 + dt.minute


def is_trading_day(dt):
    """判断是否为交易日（周一至周五）"""
    return dt.weekday() < 5


def is_in_trading_hours(dt):
    """判断当前是否在交易时间窗口内"""
    minute = dt.hour * 60 + dt.minute
    in_morning = (565 <= minute <= 691)   # 9:25 - 11:31
    in_afternoon = (785 <= minute <= 901)  # 13:05 - 15:01
    return is_trading_day(dt) and (in_morning or in_afternoon)


def get_next_trading_start(from_dt):
    """获取下一个应该开始快照的时间点。
    
    如果当前在交易时间内 -> 返回 from_dt（立即开始）
    否则 -> 返回下一个交易日 9:25
    """
    if is_in_trading_hours(from_dt):
        return from_dt
    
    # 尝试今天 9:25
    candidate = from_dt.replace(hour=9, minute=25, second=0, microsecond=0)
    if from_dt < candidate and is_trading_day(from_dt):
        return candidate
    
    # 从明天开始找
    candidate = (from_dt + timedelta(days=1)).replace(hour=9, minute=25, second=0, microsecond=0)
    while not is_trading_day(candidate):
        candidate += timedelta(days=1)
    return candidate


def ensure_pyarrow():
    """检查并安装 pyarrow 依赖"""
    if importlib.util.find_spec("pyarrow") is None:
        logger.warning("[Deps] pyarrow 未安装，正在自动安装...")
        try:
            result = subprocess.run(
                [sys.executable, "-m", "pip", "install", "pyarrow", "-q"],
                capture_output=True, text=True, timeout=120
            )
            if result.returncode == 0:
                logger.info("[Deps] pyarrow 安装成功")
                # import importlib  # 使用模块级已导入的importlib
                importlib.invalidate_caches()
                return importlib.util.find_spec("pyarrow") is not None
            else:
                logger.error(f"[Deps] pyarrow 安装失败: {result.stderr.strip()}")
                return False
        except Exception as e:
            logger.error(f"[Deps] pyarrow 安装异常: {e}")
            return False
    return True


def run_command(cmd, label, timeout=300):
    """通用命令执行"""
    try:
        logger.info(f">>> [{label}] 开始执行")
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout,
            cwd="/mnt/agents/output"
        )
        if result.stdout:
            out = result.stdout.strip()
            logger.info(f"[{label} STDOUT]\n{out[-1500:] if len(out) > 1500 else out}")
        if result.stderr:
            err = result.stderr.strip()
            logger.warning(f"[{label} STDERR]\n{err[-500:] if len(err) > 500 else err}")
        if result.returncode == 0:
            logger.info(f"[{label}] 执行成功 (returncode=0)")
            return True
        else:
            logger.error(f"[{label}] 执行失败，返回码: {result.returncode}")
            return False
    except subprocess.TimeoutExpired:
        logger.error(f"[{label}] 执行超时（{timeout}秒）")
        return False
    except Exception as e:
        logger.error(f"[{label}] 执行异常: {e}")
        return False


def run_snapshot():
    """执行快照采集（含依赖检查）"""
    if not ensure_pyarrow():
        logger.error("[Snapshot] pyarrow 不可用，跳过本次采集")
        return False
    return run_command(
        [sys.executable, SNAPSHOT_SCRIPT, '--once'],
        label="Snapshot", timeout=300
    )


def run_analysis():
    """执行盘中分析"""
    return run_command(
        [sys.executable, ANALYZER_SCRIPT],
        label="Analyzer", timeout=120
    )


def run_daily_snapshots():
    """执行单日快照+分析循环"""
    now_bj = get_beijing_now()
    today_minute = get_beijing_minute(now_bj)
    
    # 找到下一个快照点
    next_idx = 0
    for i, m in enumerate(SNAPSHOT_MINUTES):
        if m >= today_minute:
            next_idx = i
            break
    else:
        logger.info("已过今日所有快照点")
        return
    
    # 如果当前时间正好在某个快照点
    if today_minute in SNAPSHOT_MINUTES:
        logger.info(f"当前时间 {now_bj.strftime('%H:%M')} 正好在快照点，立即执行")
        if run_snapshot():
            run_analysis()
        next_idx += 1
    
    # 主循环
    while next_idx < len(SNAPSHOT_MINUTES):
        target_minute = SNAPSHOT_MINUTES[next_idx]
        now_bj = get_beijing_now()
        target_time = now_bj.replace(
            hour=target_minute // 60,
            minute=target_minute % 60,
            second=0, microsecond=0
        )
        
        if target_time <= now_bj:
            next_idx += 1
            continue
        
        wait_seconds = (target_time - now_bj).total_seconds()
        if wait_seconds > 0:
            logger.info(f"等待下一次快照: {target_time.strftime('%H:%M')} (约 {wait_seconds/60:.1f} 分钟后)")
            time.sleep(wait_seconds)
        
        if run_snapshot():
            run_analysis()
        next_idx += 1
    
    logger.info("今日盘中快照采集与分析全部完成")


def main():
    setup_logging()
    logger.info("=" * 60)
    logger.info("A股盘中快照采集器 v3.0 [常驻守护模式] 启动")
    logger.info(f"北京时间: {get_beijing_now().strftime('%Y-%m-%d %H:%M:%S')}")
    logger.info("按 Ctrl+C 停止")
    logger.info("=" * 60)
    
    while True:
        try:
            # 每天开始时切换日志
            setup_logging()
            
            now_bj = get_beijing_now()
            next_start = get_next_trading_start(now_bj)
            wait_seconds = (next_start - now_bj).total_seconds()
            
            if wait_seconds > 0:
                target_str = next_start.strftime('%Y-%m-%d %H:%M')
                logger.info(f"等待到下一个交易开始: {target_str} (约 {wait_seconds/3600:.1f} 小时)")
                time.sleep(wait_seconds)
            
            # 到达交易时间
            now_bj = get_beijing_now()
            if not is_trading_day(now_bj):
                logger.warning("到达目标时间但非交易日，继续循环")
                continue
            
            logger.info("=" * 60)
            logger.info(f"交易日 {now_bj.strftime('%Y-%m-%d')} 开始执行")
            logger.info("=" * 60)
            
            run_daily_snapshots()
            
            logger.info("=" * 60)
            logger.info("交易日结束，进入等待...")
            logger.info("=" * 60)
            
        except KeyboardInterrupt:
            logger.info("收到中断信号，守护进程退出")
            break
        except Exception as e:
            logger.error(f"主循环异常: {e}")
            logger.info("5分钟后重试...")
            time.sleep(300)


if __name__ == "__main__":
    main()
