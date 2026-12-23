import asyncio
from time import monotonic
from loguru import logger
from config import POLL
from core.round_manager import cycle
from services.cloudflare import client


async def run():
    logger.info(f"局域网唤醒服务启动，轮询间隔 {POLL} 秒")
    async with client() as session:
        while True:
            started = monotonic()
            try:
                await cycle(session)
            except Exception:
                logger.exception("本轮中断，将在下一轮重新检查云端")
            logger.info(f"本轮结束，耗时 {monotonic() - started:.2f} 秒，等待 {POLL} 秒")
            await asyncio.sleep(POLL)
