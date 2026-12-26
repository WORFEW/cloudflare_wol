import asyncio
import os
from collections import Counter
from time import monotonic

from loguru import logger

from core.cloudflare_sdk import CloudflareSDK
from managements.wol_managements.device import WolDevice
from models.device import Device
from models.result import PingResult
from models.round import Round, create_round

MAX_CONCURRENCY = int(os.getenv("MAX_CONCURRENCY", "20"))
POLL_INTERVAL = float(os.getenv("POLL_INTERVAL", "10"))


class Wol:
    """按轮次检测设备、同步状态并处理唤醒授权。"""

    @classmethod
    def get_wake_jobs(
        cls,
        round_data: Round,
        device_dict: dict[str, Device],
        result_list: list[PingResult],
        command_list: list[dict],
    ) -> list[tuple[Device, dict]]:
        """
        校验整轮同步指令，任一指令无效时拒绝整批任务
        :param round_data: 本轮的 Agent 标识和轮次标识
        :param device_dict: 以设备编号为键的设备信息字典
        :param result_list: 本轮所有设备的检测结果列表
        :param command_list: 云端返回的全量设备指令列表
        :return: 允许唤醒的设备与对应指令组成的二元组列表
        """
        offline_device_ids: set[str] = {
            result["device_id"] for result in result_list if result["status"] == "offline"
        }
        seen_device_ids: set[str] = set()
        grant_ids: set[str] = set()
        wake_jobs: list[tuple[Device, dict]] = []
        for command in command_list:
            device_id = command["device_id"]
            if device_id in seen_device_ids or device_id not in device_dict:
                raise ValueError("返回设备异常")
            seen_device_ids.add(device_id)
            if command["action"] == "none":
                continue

            device = device_dict[device_id]
            if (
                command["action"] != "send_wol"
                or device_id not in offline_device_ids
                or not round_data.items() <= command.items()
                or not command["request_id"]
                or not command["grant_id"]
                or command["grant_id"] in grant_ids
                or any(command[key] != device[key] for key in ("mac", "broadcast", "port"))
            ):
                raise ValueError("授权无效")
            grant_ids.add(command["grant_id"])
            wake_jobs.append((device, command))

        if seen_device_ids != device_dict.keys():
            raise ValueError("同步结果不完整")
        return wake_jobs

    @classmethod
    async def sync_device_status(
        cls,
        sdk: CloudflareSDK,
        round_data: Round,
        round_info: dict,
    ) -> None:
        """
        并发检测设备，全量同步状态后执行获准的唤醒任务
        :param sdk: 本轮复用的 Worker 接口客户端
        :param round_data: 本轮的 Agent 标识和轮次标识
        :param round_info: 云端返回的轮次序号、配置版本和设备列表
        """
        semaphore = asyncio.Semaphore(MAX_CONCURRENCY)
        device_dict: dict[str, Device] = {
            device["device_id"]: device for device in round_info["devices"]
        }
        probe_tasks = [
            WolDevice.get_device_status(device=device, semaphore=semaphore)
            for device in device_dict.values()
        ]
        result_list: list[PingResult] = await asyncio.gather(*probe_tasks)
        status_counts: Counter[str] = Counter(result["status"] for result in result_list)
        logger.info(
            f"检测完成，在线 {status_counts['online']}，"
            f"离线 {status_counts['offline']}，异常 {status_counts['unknown']}"
        )

        round_seq = round_info["round_seq"]
        sync_result = await sdk.request(
            path="round/sync",
            data={
                **round_data,
                "round_seq": round_seq,
                "config_version": round_info["config_version"],
                "devices": result_list,
            },
        )
        if (
            sync_result.get("accepted") is not True
            or not round_data.items() <= sync_result.items()
            or sync_result["round_seq"] != round_seq
        ):
            raise ValueError("同步未确认")

        wake_jobs: list[tuple[Device, dict]] = cls.get_wake_jobs(
            round_data=round_data,
            device_dict=device_dict,
            result_list=result_list,
            command_list=sync_result["devices"],
        )
        logger.success(f"全量同步成功，共 {len(device_dict)} 台，获准唤醒 {len(wake_jobs)} 台")
        wake_tasks = [
            WolDevice.wake_device(sdk=sdk, device=device, command=command, semaphore=semaphore)
            for device, command in wake_jobs
        ]
        wake_results = await asyncio.gather(*wake_tasks, return_exceptions=True)
        for (device, command), result in zip(wake_jobs, wake_results, strict=True):
            if isinstance(result, asyncio.CancelledError):
                raise result
            if isinstance(result, Exception):
                logger.error(
                    f"领取授权或上报失败，设备 {device['name']}，授权 {command['grant_id']}，原因 {result!r}",
                )

    @classmethod
    async def run_round(
        cls,
        sdk: CloudflareSDK,
    ) -> None:
        """
        检查云端健康状态，启动并执行一轮设备同步
        :param sdk: 本轮复用的 Worker 接口客户端
        """
        health: dict = await sdk.request(path="health")
        health_keys = ("worker", "durable_objects", "status")
        if health.get("ready") is not True or any(health.get(key) != "ok" for key in health_keys):
            raise RuntimeError("云端健康检查未通过")

        round_data: Round = create_round()
        round_info: dict = await sdk.request(path="round/start", data=round_data)
        if not round_data.items() <= round_info.items() or not isinstance(
            round_info["round_seq"], int
        ):
            raise ValueError("同步启动信息错误")
        logger.debug(f"配置版本 {round_info['config_version']}")
        await cls.sync_device_status(sdk=sdk, round_data=round_data, round_info=round_info)

    @classmethod
    async def run_agent(
        cls,
    ) -> None:
        """
        循环执行设备同步，每轮独立创建并关闭 HTTP 会话
        """
        interval: float = POLL_INTERVAL
        logger.info(f"局域网唤醒服务启动，轮询间隔 {interval} 秒")
        while True:
            started: float = monotonic()
            logger.info("开始执行同步")
            try:
                async with CloudflareSDK.init_session() as session:
                    await cls.run_round(sdk=CloudflareSDK(session=session))
            except Exception as error:
                message: str = f"同步执行失败，异常原因：{error}"
                logger.exception(message)
            logger.info(f"同步结束，耗时 {monotonic() - started:.2f} 秒，等待 {interval} 秒")
            await asyncio.sleep(interval)
