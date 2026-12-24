import test from "node:test";
import assert from "node:assert/strict";
import { run } from "../src/logic.js";

function fixture() {
  const m = new Map();
  const db = {
    get: (k) => structuredClone(m.get(k)),
    put: (k, v) => m.set(k, structuredClone(v)),
  };
  const api = (p, b = {}, t = 0) => run(db, p, b, t * 1000);
  const pc = api("pc/add", {
    ip: "192.168.1.2",
    mac: "aa:bb:cc:dd:ee:01",
    name: "电脑",
    broadcast: "192.168.1.255",
  });
  const device_id = pc.device_id;
  const wake = () => api("pc/wake", { device_id });
  function start(round_id = crypto.randomUUID()) {
    const base = { agent_id: "agent-001", round_id };
    const { round_seq, config_version } = api("agent/round/start", base);
    return { ...base, round_seq, config_version };
  }
  function sync(t, status = "offline", r = start()) {
    const p = {
      device_id,
      status,
      ping_attempts: 4,
      ping_success: status === "unknown" ? null : status === "online",
    };
    return api("agent/round/sync", { ...r, devices: [p] }, t).devices[0];
  }
  return { api, start, sync, wake, device_id };
}
test("授权冷却、观察期、未知状态和成功优先", () => {
  for (const final of ["online", "offline"]) {
    const { sync, wake } = fixture();
    assert.equal(sync(0).action, "none");
    assert.deepEqual(wake(), wake());
    for (const t of [1, 121, 241]) {
      assert.equal(sync(t).action, "send_wol");
      assert.equal(sync(t + 119).wake_status, "waking");
    }
    assert.equal(sync(361, "unknown").wake_status, "waking");
    assert.equal(
      sync(362, final).wake_status,
      final === "online" ? "completed" : "failed",
    );
    assert.equal(sync(600).action, "none");
  }
});
test("操作日志只保留最新 100 条", () => {
  const { api, device_id } = fixture();
  for (let i = 1; i <= 105; i++)
    api("pc/enable", { device_id, enabled: i % 2 === 0 }, i);
  const { logs } = api("pc/status");
  assert.equal(logs.length, 100);
  assert.equal(logs[0].time, 105);
  assert.equal(logs.at(-1).time, 6);
});
test("轮次幂等、完整性及冲突", () => {
  const { api, start, sync, wake } = fixture();
  const old = start(),
    r = start();
  assert.deepEqual(start(r.round_id), r);
  assert.throws(() => api("agent/round/sync", { ...r, devices: [] }));
  wake();
  const grant = sync(1, "offline", r);
  assert.deepEqual(sync(2, "offline", r), grant);
  assert.throws(() => sync(3, "online", r));
  assert.throws(() => sync(3, "offline", old));
  assert.equal(sync(4, "online").wake_status, "completed");
  assert.throws(() => api("agent/claim", grant, 4));
});
test("单次领取、重复上报、禁用设备、配置版本", () => {
  const { api, start, sync, wake, device_id } = fixture();
  wake();
  const g = sync(1);
  api("agent/claim", g, 2);
  assert.throws(() => api("agent/claim", g, 3));
  const report = { ...g, wol_send_success: true };
  for (let i = 0; i < 2; i++) api("agent/wol-report", report, 4);
  assert.equal(api("pc/status").devices[0].wol_attempts, 1);
  sync(5, "online");
  const r = start();
  api("pc/enable", { device_id, enabled: false });
  assert.throws(() => sync(6, "offline", r));
  assert.deepEqual(
    api("agent/round/sync", { ...start(), devices: [] }).devices,
    [],
  );
});
