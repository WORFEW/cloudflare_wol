import asyncio
import os

PING_TIMEOUT = float(os.getenv("PING_TIMEOUT", "1"))


async def ping_once(
    ip: str,
) -> bool:
    """
    执行一次 IPv4 Ping，超时或取消时回收子进程
    :param ip: 目标设备的 IPv4 地址
    :return: 收到回显时返回 True，无响应时返回 False，执行异常时抛出异常
    """
    timeout = PING_TIMEOUT
    process: asyncio.subprocess.Process = await asyncio.create_subprocess_exec(
        "ping",
        "-4",
        "-n",
        "-c",
        "1",
        "-W",
        str(timeout),
        ip,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        exit_code: int = await asyncio.wait_for(process.wait(), timeout=timeout + 1)
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()

    if exit_code not in (0, 1):
        raise RuntimeError(f"Ping 程序异常退出，退出码 {exit_code}")
    return exit_code == 0
