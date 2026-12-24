"""仅对本地临时 Worker 联调，不执行真实 Ping 或广播。"""

import asyncio
import sys
from unittest.mock import patch

import httpx
from loguru import logger

from managements.wol_managements import device
from managements.wol_managements.wol import Wol
from core.cloudflare_sdk import CloudflareSDK


async def get_device_status(
    session: httpx.AsyncClient,
) -> dict:
    """
    查询本地联调设备的状态
    :param session: 连接临时 Worker 的异步 HTTP 会话
    :return: 临时 Worker 中唯一一台设备的状态字典
    """
    response = await session.get("/api/pc/status")
    response.raise_for_status()
    return response.json()["devices"][0]


async def run(
    url: str,
) -> None:
    """
    模拟首轮离线发包和次轮在线确认，检查是否重复发送
    :param url: 本机临时 Worker 的根地址
    """
    assert url.startswith("http://127.0.0.1:")
    logger.remove()
    logger.add(sys.stdout, level="INFO", diagnose=False)
    async with httpx.AsyncClient(
        base_url=url,
        headers={"Authorization": "Bearer integration"},
        trust_env=False,
    ) as session:
        sdk = CloudflareSDK(session=session)
        pc = {
            "name": "联调电脑",
            "ip": "192.168.1.11",
            "mac": "aa:bb:cc:dd:ee:00",
            "broadcast": "192.168.1.255",
        }
        response = await session.post("/api/pc/add", json=pc)
        response.raise_for_status()
        device_id = response.json()["device_id"]
        response = await session.post("/api/pc/wake", json={"device_id": device_id})
        response.raise_for_status()

        with (
            patch.object(device, "ping_once", side_effect=[False] * 4 + [True]),
            patch.object(device, "send_magic_packets") as send,
        ):
            await Wol.run_round(sdk=sdk)
            send.assert_awaited_once()
            status = await get_device_status(session=session)
            assert status["last_report"]["success"]

            await Wol.run_round(sdk=sdk)
            send.assert_awaited_once()
            status = await get_device_status(session=session)
            assert status["wake_status"] == "completed"


if __name__ == "__main__":
    asyncio.run(run(sys.argv[1]))
