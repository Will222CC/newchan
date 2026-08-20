#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
A股盘中快照定时采集包装器 - 测试模式
"""

import subprocess
import sys
from datetime import datetime, timezone, timedelta
import logging

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)

SNAPSHOT_SCRIPT = "/mnt/agents/output/intraday_snapshot_scheduler.py"

SNAPSHOT_MINUTES = [
    570, 585, 600, 615, 630, 645, 660, 675, 690,
    780, 795, 810, 825, 840, 855, 870, 885, 900
]

def get_beijing_now():
    return datetime.now(timezone(timedelta(hours=8)))

def run_snapshot():
    try:
        logger.info(f">>> 执行盘中快照采集")
        result = subprocess.run(
            [sys.executable, SNAPSHOT_SCRIPT],
            capture_output=True, text=True, timeout=300
        )
        if result.returncode == 0:
            logger.info("快照采集成功")
            if result.stdout:
                out = result.stdout.strip()
                logger.info(out[-1000:] if len(out) > 1000 else out)
        else:
            logger.error(f"失败，返回码: {result.returncode}")
            if result.stderr:
                logger.error(result.stderr.strip()[-500:])
    except Exception as e:
        logger.error(f"异常: {e}")

now_bj = get_beijing_now()
today_minute = now_bj.hour * 60 + now_bj.minute
logger.info(f"北京时间: {now_bj.strftime('%Y-%m-%d %H:%M:%S')}")
logger.info(f"今日分钟数: {today_minute}")
logger.info(f"是交易日: {now_bj.weekday() < 5}")

# 找到当前应执行的快照点（已过但最接近的）
executed = False
for m in reversed(SNAPSHOT_MINUTES):
    if m <= today_minute:
        logger.info(f"测试执行快照点: {m//60:02d}:{m%60:02d}")
        run_snapshot()
        executed = True
        break

if not executed:
    logger.info("当前时间早于第一个快照点")
