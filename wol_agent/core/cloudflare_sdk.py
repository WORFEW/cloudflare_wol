import asyncio
import os
from time import monotonic

import httpx
from loguru import logger
from tenacity import RetryCallState, retry, stop_after_attempt, wait_fixed

AGENT_API_PREFIX = "/api/agent"
HTTP_RETRY_WAIT = 3
HTTP_MAX_ATTEMPTS = 3
HTTP_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "10"))


def log_retry(
    state: RetryCallState,
) -> None:
    """
    记录失败的接口、重试次数和等待时间
    :param state: 当前请求的重试状态
    """
    path = state.kwargs["path"]
    logger.warning(
        f"接口 {path} 第 {state.attempt_number} 次请求失败，"
        f"{state.next_action.sleep:g} 秒后重试，原因 {state.outcome.exception()!r}",
    )


class CloudflareSDK:
    """复用同一个 HTTP 会话访问 Worker。"""

    def __init__(
        self,
        session: httpx.AsyncClient,
    ) -> None:
        """
        使用任务入口管理的 HTTP 会话初始化客户端
        :param session: 访问 Worker 时复用的异步 HTTP 会话
        """
        self.session = session

    @classmethod
    def init_session(
        cls,
    ) -> httpx.AsyncClient:
        """
        根据环境变量创建访问 Worker 的 HTTP 会话
        :return: 由调用方负责关闭的异步 HTTP 会话
        """
        base_url = os.getenv("WORKER_URL", "").rstrip("/")
        token = os.getenv("TOKEN", "")
        headers: dict[str, str] = {"Authorization": f"Bearer {token}"}
        proxy = os.getenv("PROXY", "").strip() or None
        return httpx.AsyncClient(
            base_url=base_url,
            headers=headers,
            timeout=HTTP_TIMEOUT,
            proxy=proxy,
            trust_env=False,
        )

    @retry(
        reraise=True,
        wait=wait_fixed(HTTP_RETRY_WAIT),
        stop=stop_after_attempt(HTTP_MAX_ATTEMPTS),
        before_sleep=log_retry,
    )
    async def request(
        self,
        *,
        path: str,
        data: dict | None = None,
    ) -> dict:
        """
        向 Worker 发送请求，重试时复用原请求数据
        :param path: 相对于 /api/agent/ 的接口路径
        :param data: POST 请求的 JSON 数据，传入 None 时使用 GET
        :return: Worker 返回的响应字典
        """
        started = monotonic()
        method = "GET" if data is None else "POST"
        url = f"{AGENT_API_PREFIX}/{path}"
        json_data: dict | None = data

        # HTTPX 分阶段计时，外层超时限制单次请求的总时长。
        async with asyncio.timeout(HTTP_TIMEOUT):
            response = await self.session.request(
                method=method,
                url=url,
                json=json_data,
                follow_redirects=False,
                timeout=HTTP_TIMEOUT,
            )
            response.raise_for_status()
            if response.status_code != 200:
                raise ValueError(f"{path} HTTP {response.status_code}")
            re_dict: dict = response.json()
            if not isinstance(re_dict, dict):
                raise ValueError("接口响应格式错误")
            logger.debug(f"接口 {path} 成功，耗时 {(monotonic() - started) * 1000:.0f} 毫秒")
            return re_dict
