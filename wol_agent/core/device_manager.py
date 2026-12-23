import asyncio
from loguru import logger
from config import DEVICE_TIMEOUT, INTERVAL
from models.device import Device
from models.result import PingResult
from services.cloudflare import call
from services.ping import ping_once
from services.wol import send

async def probe(d: Device, sem) -> PingResult:
    result = dict(device_id=d["device_id"], ping_attempts=0)
    async with sem:
        try:
            async with asyncio.timeout(DEVICE_TIMEOUT):
                for n in range(1, 5):
                    result["ping_attempts"] = n
                    logger.debug(f"{d['name']}（{d['ip']}）第 {n}/4 次检测")
                    if await ping_once(d["ip"]):
                        logger.debug(f"{d['name']} 在线，检测 {n} 次")
                        return dict(result, status="online", ping_success=True)
                    if n < 4:
                        await asyncio.sleep(INTERVAL)
                logger.debug(f"{d['name']} 离线，4 次均无响应")
                return dict(result, status="offline", ping_success=False)
        except Exception as e:
            logger.warning(f"{d['name']}（{d['ip']}）检测异常，跳过唤醒，原因 {e!r}")
            return dict(result, status="unknown", ping_success=None, error="检测超时" if isinstance(e, TimeoutError) else "检测异常 " + repr(e)[:120])


async def execute(session, d, cmd, sem):
    grant = {k: cmd[k] for k in ("agent_id", "round_id", "device_id", "request_id", "grant_id")}
    async with sem:
        claim = await call(session, "claim", grant)
        if claim.get("allowed") is not True or claim.get("grant_id") != grant["grant_id"]:
            raise ValueError("云端未确认授权")
        logger.info(f"{d['name']} 已领取授权 {grant['grant_id']}，请求 {grant['request_id']}")
        error = None
        try:
            await asyncio.wait_for(send(d), 10)
        except Exception as e:
            error = repr(e)[:150]
            logger.error(f"{d['name']} 魔术包发送失败，{error}")
        else:
            logger.info(f"{d['name']} 魔术包已发送，等待后续检测确认开机")
        report = await call(session, "wol-report", dict(grant, wol_send_success=error is None, error=error))
        if report.get("ok") is not True:
            raise ValueError("云端未确认发送结果")
        logger.info(f"{d['name']} 发送结果上报成功")
