import asyncio
from loguru import logger
from config import LIMIT
from core.device_manager import probe, execute
from services.cloudflare import call
from models.round import new_round

async def cycle(session):
    health = await call(session, "health")
    if health.get("ready") is not True or any(health.get(k) != "ok" for k in ("worker", "durable_objects", "status")):
        raise RuntimeError("云端健康检查未通过")
    base = new_round()
    info = await call(session, "round/start", base)
    if not base.items() <= info.items() or not isinstance(info["round_seq"], int):
        raise ValueError("轮次信息错误")
    with logger.contextualize(round=info["round_seq"]):
        logger.debug(f"轮次标识 {base['round_id']}，配置版本 {info['config_version']}")
        await process(session, base, info)


async def process(session, base, info):
    sem = asyncio.Semaphore(LIMIT)
    devices = {d["device_id"]: d for d in info["devices"]}
    results = await asyncio.gather(*(probe(d, sem) for d in devices.values()))
    counts = [sum(r["status"] == k for r in results) for k in ("online", "offline", "unknown")]
    logger.info(f"检测完成，在线 {counts[0]}，离线 {counts[1]}，异常 {counts[2]}")
    payload = dict(base, round_seq=info["round_seq"], config_version=info["config_version"], devices=results)
    sync = await call(session, "round/sync", payload)
    if sync.get("accepted") is not True or not base.items() <= sync.items() or sync["round_seq"] != info["round_seq"]:
        raise ValueError("同步未确认")
    offline = {r["device_id"] for r in results if r["status"] == "offline"}
    jobs, seen, grants = [], set(), set()
    for cmd in sync["devices"]:
        key = cmd["device_id"]
        if key in seen or key not in devices:
            raise ValueError("返回设备异常")
        seen.add(key)
        if cmd["action"] == "none":
            continue
        d = devices[key]
        if (cmd["action"] != "send_wol" or key not in offline or not base.items() <= cmd.items()
                or not cmd["request_id"] or not cmd["grant_id"] or cmd["grant_id"] in grants
                or any(cmd[k] != d[k] for k in ("mac", "broadcast", "port"))):
            raise ValueError("授权无效")
        grants.add(cmd["grant_id"])
        jobs.append((d, cmd))
    if seen != devices.keys():
        raise ValueError("同步结果不完整")
    logger.info(f"第 {sync['round_seq']} 轮全量同步成功，共 {len(seen)} 台，获准唤醒 {len(jobs)} 台")
    outcomes = await asyncio.gather(*(execute(session, d, c, sem) for d, c in jobs), return_exceptions=True)
    for (device, command), exc in zip(jobs, outcomes):
        if isinstance(exc, Exception):
            logger.error(f"领取授权或上报失败，设备 {device['name']}，授权 {command['grant_id']}，原因 {exc!r}")
