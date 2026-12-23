import asyncio
from config import PING

async def ping_once(ip):
    proc = await asyncio.create_subprocess_exec(
        "ping", "-4", "-n", "-c", "1", "-W", str(PING), ip,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    try:
        code = await asyncio.wait_for(proc.wait(), PING + 1)
    finally:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.wait()
    if code not in (0, 1):
        raise RuntimeError(f"Ping 程序异常退出，退出码 {code}")
    return code == 0
