import asyncio
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

from loguru import logger

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from core.cloudflare_sdk import HTTP_TIMEOUT
from core.ping_tool import PING_TIMEOUT
from core.wol_tool import WOL_INTERVAL, WOL_PACKETS
from managements.wol_managements.device import DEVICE_TIMEOUT, PING_INTERVAL
from managements.wol_managements.wol import MAX_CONCURRENCY, POLL_INTERVAL, Wol

TASK_NAME = "局域网唤醒"


def validate_environment() -> None:
    """
    校验 Compose 注入的 Worker 地址、密钥和轮询参数
    """
    origin = urlsplit(os.getenv("WORKER_URL", "").rstrip("/"))
    if (
        origin.scheme != "https"
        or not origin.hostname
        or origin.path
        or origin.query
        or origin.fragment
        or origin.username
        or not os.getenv("TOKEN")
    ):
        raise ValueError("请配置 HTTPS 地址 WORKER_URL 和共享密钥 TOKEN")

    positive_values = (
        MAX_CONCURRENCY,
        PING_TIMEOUT,
        DEVICE_TIMEOUT,
        WOL_PACKETS,
        POLL_INTERVAL,
        HTTP_TIMEOUT,
    )
    non_negative_values = (
        WOL_INTERVAL,
        PING_INTERVAL,
    )
    if min(positive_values) <= 0 or min(non_negative_values) < 0:
        raise ValueError("轮询参数无效")


def init_logger() -> None:
    """
    同时输出容器日志和按任务名轮转的本地日志
    """
    logger.remove()
    log_level = os.getenv("LOG_LEVEL", "INFO")
    log_format = "{time:YYYY-MM-DD HH:mm:ss.SSS ZZ} | {level} | {message}"
    logger.add(
        sink=sys.stdout,
        level=log_level,
        diagnose=False,
        backtrace=False,
        colorize=False,
        format=log_format,
    )
    logger.add(
        sink=BASE_DIR / "logs" / f"{TASK_NAME}.log",
        encoding="utf-8",
        rotation="100 MB",
        retention=3,
        compression="gz",
        enqueue=True,
        level=log_level,
        diagnose=False,
        backtrace=False,
        colorize=False,
        format=log_format,
    )


async def main() -> None:
    """
    校验配置，启动轮询并在退出时写完日志
    """
    validate_environment()
    init_logger()
    try:
        await Wol.run_agent()
    finally:
        await logger.complete()


if __name__ == "__main__":
    asyncio.run(main())
