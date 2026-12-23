import asyncio
from time import monotonic

import httpx
from loguru import logger
from tenacity import retry, wait_fixed, stop_after_attempt

from config import URL, TOKEN, HTTP_TIMEOUT, PROXY


def client():
    return httpx.AsyncClient(
        headers={"Authorization": "Bearer " + TOKEN},
        timeout=HTTP_TIMEOUT,
        proxy=PROXY,
        trust_env=False,
    )


def log_retry(state):
    path = state.args[1] if len(state.args) > 1 else state.kwargs["path"]
    logger.warning(
        f"接口 {path} 第 {state.attempt_number} 次请求失败，"
        f"{state.next_action.sleep:g} 秒后重试，原因 {state.outcome.exception()!r}"
    )


@retry(
    reraise=True,
    wait=wait_fixed(3),
    stop=stop_after_attempt(3),
    before_sleep=log_retry,
)
async def call(session, path, data=None):
    # HTTPX 分阶段计时，外层超时限制单次请求的总时长。
    started = monotonic()
    async with asyncio.timeout(HTTP_TIMEOUT):
        res = await session.request(
            "GET" if data is None else "POST",
            URL + "/api/agent/" + path,
            json=data,
            follow_redirects=False,
            timeout=HTTP_TIMEOUT,
        )
        if res.status_code != 200:
            raise ValueError(f"{path} HTTP {res.status_code}: {res.text[:150]}")
        result = res.json()
        if not isinstance(result, dict):
            raise ValueError("接口响应格式错误")
        logger.debug(f"接口 {path} 成功，耗时 {(monotonic() - started) * 1000:.0f} 毫秒")
        return result
