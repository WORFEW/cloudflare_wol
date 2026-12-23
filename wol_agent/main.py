import asyncio
import os
import sys
from loguru import logger
from config import validate
from core.scheduler import run


if __name__ == "__main__":
    logger.remove()
    logger.configure(extra={"round": "-"})
    logger.add(sys.stdout, level=os.getenv("LOG_LEVEL", "INFO"), diagnose=False,
               backtrace=False, colorize=False,
               format="{time:YYYY-MM-DD HH:mm:ss.SSS ZZ} | {level} | 轮次 {extra[round]} | {message}")
    validate()
    asyncio.run(run())

