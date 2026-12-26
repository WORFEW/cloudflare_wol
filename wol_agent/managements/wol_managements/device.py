import asyncio
import os

from loguru import logger

from core.cloudflare_sdk import CloudflareSDK
from core.ping_tool import ping_once
from core.wol_tool import send_magic_packets
from models.device import Device
from models.result import PingResult

MAX_PING_ATTEMPTS = 4
WOL_SEND_TIMEOUT = 10
PING_INTERVAL = float(os.getenv("PING_INTERVAL", "0.2"))
DEVICE_TIMEOUT = float(os.getenv("DEVICE_TIMEOUT", "10"))


class WolDevice:
    """检测设备状态并执行已授权的唤醒任务。"""

    @classmethod
    async def get_device_status(
        cls,
        device: Device,
        semaphore: asyncio.Semaphore,
    ) -> PingResult:
        """
        检测设备是否在线，连续四次无响应才判定为离线
        :param device: 待检测设备的基本信息
        :param semaphore: 限制并发检测设备数量的信号量
        :return: 包含设备编号、在线状态、检测次数和检测结果的字典，检测异常时附带错误信息
        """
        result: PingResult = {
            "device_id": device["device_id"],
            "ping_attempts": 0,
            "status": "unknown",
            "ping_success": None,
        }
        name = device["name"]
        ip = device["ip"]
        async with semaphore:
            try:
                async with asyncio.timeout(DEVICE_TIMEOUT):
                    for attempt in range(1, MAX_PING_ATTEMPTS + 1):
                        result["ping_attempts"] = attempt
                        logger.debug(f"{name}（{ip}）第 {attempt}/{MAX_PING_ATTEMPTS} 次检测")
                        if await ping_once(ip=ip):
                            logger.debug(f"{name} 在线，检测 {attempt} 次")
                            result.update(status="online", ping_success=True)
                            return result
                        if attempt < MAX_PING_ATTEMPTS:
                            await asyncio.sleep(PING_INTERVAL)
                    logger.debug(f"{name} 离线，{MAX_PING_ATTEMPTS} 次均无响应")
                    result.update(status="offline", ping_success=False)
            except Exception as error:
                logger.warning(f"{name}（{ip}）检测异常，跳过唤醒，原因 {error!r}")
                result["error"] = (
                    "检测超时"
                    if isinstance(error, TimeoutError)
                    else f"检测异常 {repr(error)[:120]}"
                )
        return result

    @classmethod
    async def wake_device(
        cls,
        sdk: CloudflareSDK,
        device: Device,
        command: dict,
        semaphore: asyncio.Semaphore,
    ) -> None:
        """
        领取云端授权，发送魔术包并上报发送结果
        :param sdk: 用于领取授权和上报结果的接口客户端
        :param device: 本轮检测为离线的设备信息
        :param command: 通过本轮校验的唤醒指令，包含请求编号和授权编号
        :param semaphore: 限制并发唤醒设备数量的信号量
        """
        grant: dict[str, str] = {
            key: command[key]
            for key in ("agent_id", "round_id", "device_id", "request_id", "grant_id")
        }
        name = device["name"]
        async with semaphore:
            claim: dict = await sdk.request(path="claim", data=grant)
            if claim.get("allowed") is not True or claim.get("grant_id") != grant["grant_id"]:
                raise ValueError("云端未确认授权")
            logger.info(f"{name} 已领取授权 {grant['grant_id']}，请求 {grant['request_id']}")

            error_message: str | None = None
            try:
                await asyncio.wait_for(
                    send_magic_packets(device=device),
                    timeout=WOL_SEND_TIMEOUT,
                )
            except Exception as error:
                error_message = repr(error)[:150]
                logger.error(f"{name} 魔术包发送失败，{error_message}")
            else:
                logger.info(f"{name} 魔术包已发送，等待后续检测确认开机")

            report: dict = await sdk.request(
                path="wol-report",
                data={
                    **grant,
                    "wol_send_success": error_message is None,
                    "error": error_message,
                },
            )
            if report.get("ok") is not True:
                raise ValueError("云端未确认发送结果")
            logger.success(f"{name} 发送结果上报成功")
