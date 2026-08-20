#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
A股盘中快照定时采集包装器
交易时间（周一至周五）9:30-11:30, 13:00-15:00 每15分钟执行一次快照
由 cron 在每日 9:30 触发启动，收盘后自动退出
"""

import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
import logging

# 日志目录
LOG_DIR = Path("/mnt/agents/output/market_data/logs")
LOG_DIR.mkdir(parents=True, exist_ok=True)

# 配置日志（同时输出到控制台和文件）
log_file = LOG_DIR / f"snapshot_wrapper_{datetime.now().strftime('%Y%m%d')}.log"
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(log_file, encoding='utf-8')
    ]
)
logger = logging.getLogger(__name__)

SNAPSHOT_SCRIPT = "/mnt/agents/output/intraday_snapshot_scheduler.py"

# 交易时间快照点（北京时间，分钟从0点开始计算）
SNAPSHOT_MINUTES = [
    570, 585, 600, 615, 630, 645, 660, 675, 690,   # 上午 9:30-11:30
    780, 795, 810, 825, 840, 855, 870, 885, 900     # 下午 13:00-15:00
]


def get_beijing_now():
    """获取北京时间"""
    return datetime.now(timezone(timedelta(hours=8)))


def get_beijing_minute(dt):
    """获取北京时间从0点开始的分钟数"""
    return dt.hour * 60 + dt.minute


def is_trading_day(dt):
    """判断是否为交易日（周一至周五）"""
    return dt.weekday() < 5


def run_snapshot():
    """执行快照采集脚本（单次模式）"""
    try:
        now_str = get_beijing_now().strftime('%H:%M:%S')
        logger.info(f">>> [{now_str}] 执行盘中快照采集")

        result = subprocess.run(
            [sys.executable, SNAPSHOT_SCRIPT, '--once'],
            capture_output=True, text=True, timeout=300
        )

        # 记录完整输出到日志文件
        if result.stdout:
            logger.info(f"[STDOUT]\n{result.stdout}")
        if result.stderr:
            logger.warning(f"[STDERR]\n{result.stderr}")

        if result.returncode == 0:
            logger.info(f"[{now_str}] 快照采集成功 (returncode=0)")
            return True
        else:
            logger.error(f"[{now_str}] 快照采集失败，返回码: {result.returncode}")
            return False

    except subprocess.TimeoutExpired:
        logger.error("快照采集超时（5分钟）")
        return False
    except Exception as e:
        logger.error(f"快照采集异常: {e}")
        return False


def main():
    now_bj = get_beijing_now()

    if not is_trading_day(now_bj):
        logger.info("今日非交易日，跳过")
        return

    logger.info("=" * 60)
    logger.info("A股盘中快照采集器启动")
    logger.info(f"北京时间: {now_bj.strftime('%Y-%m-%d %H:%M:%S')}")
    logger.info(f"日志文件: {log_file}")
    logger.info("=" * 60)

    today_minute = get_beijing_minute(now_bj)

    # 找到下一个需要执行的快照点
    next_idx = 0
    for i, m in enumerate(SNAPSHOT_MINUTES):
        if m >= today_minute:
            next_idx = i
            break
    else:
        logger.info("已过今日所有快照点，退出")
        return

    # 如果当前时间正好在某个快照点，先执行一次
    if today_minute in SNAPSHOT_MINUTES:
        run_snapshot()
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

        run_snapshot()
        next_idx += 1

    logger.info("=" * 60)
    logger.info("今日盘中快照采集全部完成，退出")
    logger.info("=" * 60)


if __name__ == "__main__":
    main()
