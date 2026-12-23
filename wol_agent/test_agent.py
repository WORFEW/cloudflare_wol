import asyncio
import unittest
from unittest.mock import AsyncMock, call, patch
import httpx
from services import cloudflare
from core.device_manager import probe
from core.round_manager import cycle
from services.wol import magic


class AgentTest(unittest.IsolatedAsyncioTestCase):
    def test_optional_proxy(self):
        for proxy in (None, "http://127.0.0.1:7890"):
            with patch.object(cloudflare, "PROXY", proxy), patch.object(cloudflare, "TOKEN", "test"), \
                    patch("services.cloudflare.httpx.AsyncClient") as create:
                cloudflare.client()
                self.assertEqual(create.call_args.kwargs["proxy"], proxy)
                self.assertFalse(create.call_args.kwargs["trust_env"])

    async def test_http_retry(self):
        for path in ("health", "round/start", "round/sync", "claim", "wol-report"):
            requests = []

            def respond(request):
                requests.append(request)
                return httpx.Response(503 if len(requests) < 3 else 200, json={"ok": True})

            sleep = AsyncMock()
            request = cloudflare.call.retry_with(sleep=sleep)
            with patch.object(cloudflare, "URL", "https://test.invalid"):
                async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as session:
                    data = None if path == "health" else {"round_id": "same"}
                    self.assertEqual(await request(session, path, data), {"ok": True})
            self.assertEqual(sleep.await_args_list, [call(3), call(3)])
            self.assertEqual(len(requests), 3)
            self.assertEqual(len({r.content for r in requests}), 1)
            for r in requests:
                self.assertEqual(set(r.extensions["timeout"].values()), {cloudflare.HTTP_TIMEOUT})

    async def test_http_timeout(self):
        async def slow(*args, **kwargs):
            await asyncio.sleep(1)

        session = AsyncMock()
        session.request.side_effect = slow
        request = cloudflare.call.retry_with(sleep=AsyncMock())
        with patch.object(cloudflare, "HTTP_TIMEOUT", 0.01):
            with self.assertRaises(TimeoutError):
                await request(session, "health")
        self.assertEqual(session.request.await_count, 3)

    async def test_probe(self):
        device = dict(device_id="pc", ip="192.168.1.2", name="电脑")
        for steps, status in [([False, True], "online"), ([False]*4, "offline"),
                              ([TimeoutError()], "unknown"), ([OSError()], "unknown")]:
            with patch("core.device_manager.ping_once", side_effect=steps) as ping:
                result = await probe(device, asyncio.Semaphore(1))
                self.assertEqual(result["status"], status)
                self.assertEqual(ping.await_count, len(steps))

    async def test_health(self):
        with patch("core.round_manager.call", return_value={"ready": False}) as call:
            with self.assertRaises(RuntimeError):
                await cycle(None)
            self.assertEqual(call.await_count, 1)

    async def test_no_grant(self):
        from core.round_manager import process
        base = {"agent_id": "agent-001", "round_id": "test"}
        info = dict(base, devices=[], round_seq=1, config_version=1)
        with patch("core.round_manager.call", return_value=dict(info, accepted=True)), \
                patch("core.round_manager.execute") as execute:
            await process(None, base, info)
            execute.assert_not_awaited()

    def test_magic(self):
        self.assertEqual(magic("AA:BB:CC:DD:EE:01"), b"\xff"*6 + bytes.fromhex("aabbccddee01")*16)
