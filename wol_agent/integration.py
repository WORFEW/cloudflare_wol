"""仅对本地临时 Worker 联调，不执行真实 Ping 或广播。"""
import asyncio
import sys
from unittest.mock import patch
import httpx
from core.round_manager import cycle
from services import cloudflare
from loguru import logger


async def run(url):
    assert url.startswith("http://127.0.0.1:")
    cloudflare.URL = url
    logger.remove()
    logger.add(sys.stdout, level="INFO", diagnose=False)
    async with httpx.AsyncClient(base_url=url, headers={"Authorization":"Bearer integration"}, trust_env=False) as c:
        pc = dict(name="联调电脑", ip="192.168.1.11", mac="aa:bb:cc:dd:ee:00", broadcast="192.168.1.255")
        response = await c.post("/api/pc/add", json=pc)
        response.raise_for_status()
        key = response.json()["device_id"]
        (await c.post("/api/pc/wake", json={"device_id":key})).raise_for_status()
        with patch("core.device_manager.ping_once", side_effect=[False]*4+[True]), patch("core.device_manager.send") as send:
            await cycle(c)
            send.assert_awaited_once()
            d = (await c.get("/api/pc/status")).json()["devices"][0]
            assert d["last_report"]["success"]
            await cycle(c)
            send.assert_awaited_once()
            assert (await c.get("/api/pc/status")).json()["devices"][0]["wake_status"] == "completed"


if __name__ == "__main__":
    asyncio.run(run(sys.argv[1]))
