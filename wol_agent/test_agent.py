import asyncio
import os
import unittest
from unittest.mock import AsyncMock, call, patch

import httpx

from core import cloudflare_sdk
from core.cloudflare_sdk import CloudflareSDK
from core.wol_tool import format_magic_packet
from managements.wol_managements import device
from managements.wol_managements.device import WolDevice
from managements.wol_managements.wol import Wol


class AgentTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        """
        准备模拟设备、对应授权和本地会话替身
        """
        self.sdk = AsyncMock(spec=CloudflareSDK)
        self.round_data = {"agent_id": "agent-001", "round_id": "test"}
        self.device = {
            "device_id": "pc",
            "ip": "192.168.1.2",
            "name": "电脑",
            "mac": "AA:BB:CC:DD:EE:01",
            "broadcast": "192.168.1.255",
            "port": 9,
        }
        self.command = {
            **self.round_data,
            **self.device,
            "action": "send_wol",
            "request_id": "request",
            "grant_id": "grant",
        }

    def test_optional_proxy(self) -> None:
        """
        仅使用配置指定的代理
        """
        for proxy in (None, "http://127.0.0.1:7890"):
            with (
                patch.dict(os.environ, {"PROXY": proxy or ""}),
                patch("httpx.AsyncClient") as create,
            ):
                CloudflareSDK.init_session()
                self.assertEqual(create.call_args.kwargs["proxy"], proxy)
                self.assertFalse(create.call_args.kwargs["trust_env"])

    async def test_compose_environment(self) -> None:
        """
        从容器环境变量读取 Worker 地址和密钥
        """
        environment = {"WORKER_URL": "https://test.invalid/", "TOKEN": "test", "PROXY": ""}
        with patch.dict(os.environ, environment):
            async with CloudflareSDK.init_session() as session:
                request = session.build_request("GET", "/api/agent/health")
                self.assertEqual(str(request.url), "https://test.invalid/api/agent/health")
                self.assertEqual(session.headers["Authorization"], "Bearer test")

    async def test_http_retry(self) -> None:
        """
        各接口最多请求三次，重试保持请求内容不变
        """
        for path in ("health", "round/start", "round/sync", "claim", "wol-report"):
            requests = []

            def respond(
                request: httpx.Request,
            ) -> httpx.Response:
                """
                模拟前两次请求失败、第三次请求成功
                :param request: 待记录并检查的 HTTP 请求
                :return: 前两次返回 503 响应，第三次返回 200 响应
                """
                requests.append(request)
                return httpx.Response(503 if len(requests) < 3 else 200, json={"ok": True})

            sleep = AsyncMock()
            request = CloudflareSDK.request.retry_with(sleep=sleep)
            async with httpx.AsyncClient(
                base_url="https://test.invalid",
                transport=httpx.MockTransport(respond),
            ) as session:
                data = None if path == "health" else {"round_id": "same"}
                result = await request(CloudflareSDK(session=session), path=path, data=data)
                self.assertEqual(result, {"ok": True})

            self.assertEqual(sleep.await_args_list, [call(3), call(3)])
            self.assertEqual(len(requests), 3)
            self.assertEqual(len({item.content for item in requests}), 1)
            for item in requests:
                self.assertEqual(item.url.path, f"/api/agent/{path}")
                self.assertEqual(item.method, "GET" if data is None else "POST")
                self.assertEqual(
                    set(item.extensions["timeout"].values()),
                    {cloudflare_sdk.HTTP_TIMEOUT},
                )

    async def test_http_timeout(self) -> None:
        """
        每次请求均受总超时限制
        """
        async def slow(
            **kwargs: object,
        ) -> None:
            """
            模拟响应时间超过请求时限的接口
            :param kwargs: 模拟 HTTP 请求接收的关键字参数
            """
            await asyncio.sleep(1)

        session = AsyncMock()
        session.request.side_effect = slow
        request = CloudflareSDK.request.retry_with(sleep=AsyncMock())
        with patch.object(cloudflare_sdk, "HTTP_TIMEOUT", 0.01):
            with self.assertRaises(TimeoutError):
                await request(CloudflareSDK(session=session), path="health")
        self.assertEqual(session.request.await_count, 3)

    async def test_probe(self) -> None:
        """
        区分在线、离线和检测异常
        """
        cases = [
            ([False, True], "online", True),
            ([False] * 4, "offline", False),
            ([TimeoutError()], "unknown", None),
            ([OSError()], "unknown", None),
        ]
        for steps, status, success in cases:
            with patch.object(device, "ping_once", side_effect=steps) as ping:
                result = await WolDevice.get_device_status(
                    device=self.device,
                    semaphore=asyncio.Semaphore(1),
                )
                self.assertEqual(result["status"], status)
                self.assertIs(result["ping_success"], success)
                self.assertEqual(result["ping_attempts"], len(steps))
                self.assertEqual(ping.await_count, len(steps))

    async def test_health(self) -> None:
        """
        健康检查失败后不启动轮次
        """
        self.sdk.request.return_value = {"ready": False}
        with self.assertRaises(RuntimeError):
            await Wol.run_round(sdk=self.sdk)
        self.sdk.request.assert_awaited_once_with(path="health")

    async def test_no_grant(self) -> None:
        """
        空设备列表正常同步，不执行唤醒
        """
        info = dict(self.round_data, devices=[], round_seq=1, config_version=1)
        self.sdk.request.return_value = dict(info, accepted=True)
        with patch.object(WolDevice, "wake_device") as wake:
            await Wol.sync_device_status(sdk=self.sdk, round_data=self.round_data, round_info=info)
            wake.assert_not_awaited()

    async def test_incomplete_sync(self) -> None:
        """
        云端漏掉一台设备时，已返回的授权也不能执行
        """
        info = {
            "round_seq": 1,
            "config_version": 1,
            "devices": [self.device, dict(self.device, device_id="other")],
        }
        self.sdk.request.return_value = dict(
            self.round_data,
            accepted=True,
            round_seq=1,
            devices=[self.command],
        )
        with (
            patch.object(device, "ping_once", return_value=False),
            patch.object(device, "PING_INTERVAL", 0),
            patch.object(WolDevice, "wake_device") as wake,
        ):
            with self.assertRaisesRegex(ValueError, "同步结果不完整"):
                await Wol.sync_device_status(
                    sdk=self.sdk,
                    round_data=self.round_data,
                    round_info=info,
                )
            wake.assert_not_awaited()

    async def test_wake_cancellation(self) -> None:
        """
        唤醒任务被取消时继续向上传播，不能静默忽略
        """
        info = dict(self.round_data, devices=[self.device], round_seq=1, config_version=1)
        self.sdk.request.return_value = dict(
            self.round_data,
            accepted=True,
            round_seq=1,
            devices=[self.command],
        )
        with (
            patch.object(device, "ping_once", return_value=False),
            patch.object(device, "PING_INTERVAL", 0),
            patch.object(WolDevice, "wake_device", side_effect=asyncio.CancelledError),
        ):
            with self.assertRaises(asyncio.CancelledError):
                await Wol.sync_device_status(
                    sdk=self.sdk,
                    round_data=self.round_data,
                    round_info=info,
                )

    async def test_claim_denied(self) -> None:
        """
        领取被拒绝或授权编号不符时禁止广播
        """
        for claim in [{"allowed": False}, {"allowed": True, "grant_id": "other"}]:
            self.sdk.request.return_value = claim
            with patch.object(device, "send_magic_packets") as send:
                with self.assertRaisesRegex(ValueError, "云端未确认授权"):
                    await WolDevice.wake_device(
                        sdk=self.sdk,
                        device=self.device,
                        command=self.command,
                        semaphore=asyncio.Semaphore(1),
                    )
                send.assert_not_awaited()

    async def test_send_failure(self) -> None:
        """
        发送失败后上报错误，不重复广播
        """
        self.sdk.request.side_effect = [{"allowed": True, "grant_id": "grant"}, {"ok": True}]
        with patch.object(device, "send_magic_packets", side_effect=OSError("失败")) as send:
            await WolDevice.wake_device(
                sdk=self.sdk,
                device=self.device,
                command=self.command,
                semaphore=asyncio.Semaphore(1),
            )
            send.assert_awaited_once()
        report = self.sdk.request.await_args.kwargs
        self.assertEqual(report["path"], "wol-report")
        self.assertIs(report["data"]["wol_send_success"], False)
        self.assertIn("失败", report["data"]["error"])

    def test_magic(self) -> None:
        """
        魔术包包含六个同步字节和十六份 MAC 地址
        """
        packet = format_magic_packet(mac=self.device["mac"])
        self.assertEqual(packet, b"\xff" * 6 + bytes.fromhex("aabbccddee01") * 16)
