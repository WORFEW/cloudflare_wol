export class Problem extends Error {
  constructor(message, code) {
    super(message);
    this.code = code;
  }
}
function check(ok, msg = "参数错误", code = 400) {
  if (!ok) throw new Problem(msg, code);
}
const uuid = () => crypto.randomUUID();
const id = (x) => typeof x === "string" && /^[\w-]{1,64}$/.test(x);
const active = (d) => ["pending", "waking"].includes(d.wake_status);
const hour = 3600000;
function canonical(x) {
  if (Array.isArray(x)) return x.map(canonical);
  if (x && typeof x === "object")
    return Object.fromEntries(
      Object.keys(x)
        .sort()
        .map((k) => [k, canonical(x[k])]),
    );
  return x;
}
function lan(ip) {
  check(typeof ip === "string");
  const parts = ip.split(".").map(Number);
  const [a, b] = parts;
  check(
    parts.length === 4 &&
      parts.join(".") === ip &&
      parts.every((n) => Number.isInteger(n) && n >= 0 && n <= 255) &&
      (a === 10 ||
        (a === 192 && b === 168) ||
        (a === 172 && b >= 16 && b <= 31)),
    "请输入局域网 IPv4 地址",
  );
}
function config(b) {
  const { ip, broadcast, port = 9, enabled = true, note = "" } = b;
  lan(ip);
  if (broadcast !== "255.255.255.255") lan(broadcast);
  check(
    ip !== broadcast && Number.isInteger(port) && port > 0 && port <= 65535,
    "请检查广播地址和端口",
  );
  check(
    typeof b.name === "string" &&
      b.name.trim() &&
      b.name.length <= 50 &&
      typeof note === "string" &&
      note.length <= 200 &&
      typeof enabled === "boolean",
  );
  check(
    typeof b.mac === "string" &&
      /^([a-f\d]{2}[:-]?){5}[a-f\d]{2}$/i.test(b.mac),
    "MAC 格式错误",
  );
  const mac = b.mac.toUpperCase().replace(/[:-]/g, "").match(/../g).join(":");
  check(
    !(parseInt(mac, 16) & 1) && mac !== "00:00:00:00:00:00",
    "请输入单播网卡 MAC",
  );
  return { name: b.name.trim(), mac, ip, broadcast, port, note, enabled };
}

export function run(db, path, b, ms) {
  const now = ms / 1000;
  const s = db.get("state") || {
    devices: [],
    logs: [],
    version: 1,
    seq: 0,
    committed: 0,
    limits: [],
    cool: {},
  };
  const find = (k) => s.devices.find((d) => d.device_id === k);
  const save = (result) => {
    db.put("state", s);
    return result;
  };
  const log = (d, event) => {
    s.logs.unshift({ time: now, name: d.name, device_id: d.device_id, event });
    s.logs.length = Math.min(100, s.logs.length);
  };
  if (path === "agent/health")
    return {
      status: "ok",
      worker: "ok",
      durable_objects: "ok",
      ready: true,
      timestamp: now,
    };
  if (path === "pc/status")
    return {
      devices: s.devices,
      logs: s.logs,
      last_sync: s.last_sync,
      round_seq: s.committed,
      timestamp: now,
    };
  if (path.startsWith("pc/")) {
    const d = path === "pc/add" ? null : find(b.device_id);
    if (path !== "pc/add") check(d, "设备不存在", 404);
    if (path === "pc/add" || path === "pc/update") {
      const c = config(b);
      check(
        !s.devices.some((x) => x !== d && (x.ip === c.ip || x.mac === c.mac)),
        "IP 或 MAC 已存在",
        409,
      );
      const item = {
        ...c,
        device_id: path === "pc/add" ? uuid() : d.device_id,
        status: "unknown",
        wake_status: "idle",
        wol_attempts: 0,
        next_wol_time: s.cool[c.mac] || 0,
      };
      if (path === "pc/add") s.devices.push(item);
      else {
        check(!active(d), "请先取消唤醒", 409);
        s.devices[s.devices.indexOf(d)] = item;
      }
      s.version++;
      log(item, path === "pc/add" ? "添加电脑" : "更新电脑");
      return save(item);
    }
    if (path === "pc/delete" || path === "pc/enable") {
      check(!active(d), "请先取消唤醒", 409);
      if (path === "pc/delete") s.devices.splice(s.devices.indexOf(d), 1);
      else {
        check(typeof b.enabled === "boolean");
        Object.assign(d, {
          enabled: b.enabled,
          status: "unknown",
          last_ping_time: null,
          error: null,
        });
      }
      log(d, path === "pc/delete" ? "删除电脑" : d.enabled ? "启用" : "禁用");
      s.version++;
      return save({ ok: true });
    }
    if (path === "pc/wake/cancel") {
      check(
        b.request_id === d.request_id && id(b.request_id),
        "请求已变更",
        409,
      );
      if (active(d)) {
        d.wake_status = "cancelled";
        log(d, "取消唤醒");
      }
      return save(d);
    }
    if (path === "pc/wake") {
      const key = b.request_id ?? uuid();
      check(id(key));
      const prev = db.get("wake:" + key);
      if (prev) {
        check(prev.device_id === d.device_id, "请求冲突", 409);
        return prev;
      }
      check(d.enabled, "设备已禁用", 409);
      if (!active(d)) {
        s.limits = s.limits.filter((t) => t > now - 60);
        check(s.limits.length < 20, "请求过于频繁", 429);
        s.limits.push(now);
        Object.assign(d, {
          request_id: key,
          wake_status: "pending",
          wol_attempts: 0,
          last_grant_id: null,
          last_grant_time: null,
          final_observation_until: null,
          last_report: null,
        });
        log(d, "提交开机请求");
      }
      const result = {
        request_id: d.request_id,
        device_id: d.device_id,
        wake_status: d.wake_status,
      };
      db.put("wake:" + key, result, 24 * hour);
      return save(result);
    }
    throw new Problem("接口不存在", 404);
  }

  const { agent_id, round_id } = b;
  check(agent_id === "agent-001" && id(round_id), "Agent 或轮次错误");
  const key = "round:" + round_id;
  const r = db.get(key);
  const body = JSON.stringify(canonical(b));
  if (path === "agent/round/start") {
    if (r) {
      check(r.body === body, "轮次冲突", 409);
      return r.start;
    }
    const start = {
      agent_id,
      round_id,
      round_seq: ++s.seq,
      config_version: s.version,
      devices: s.devices
        .filter((d) => d.enabled)
        .map(({ device_id, name, ip, mac, broadcast, port }) => ({
          device_id,
          name,
          ip,
          mac,
          broadcast,
          port,
        })),
    };
    db.put(key, { start, body }, hour);
    return save(start);
  }
  if (path === "agent/round/sync") {
    check(r, "轮次不存在", 409);
    if (r.response) {
      check(body === r.sync, "重复同步内容冲突", 409);
      return r.response;
    }
    check(
      b.round_seq === r.start.round_seq &&
        b.round_seq > s.committed &&
        b.config_version === r.start.config_version &&
        b.config_version === s.version,
      "轮次或配置过期",
      409,
    );
    const ids = new Set(r.start.devices.map((x) => x.device_id));
    check(
      Array.isArray(b.devices) && b.devices.length === ids.size,
      "全量设备不完整",
    );
    for (const p of b.devices) {
      check(p && ids.delete(p.device_id), "设备重复或不存在");
      const { status, ping_success: v, ping_attempts: n } = p;
      check(
        Number.isInteger(n) &&
          n >= 0 &&
          n <= 4 &&
          ((status === "online" && v === true && n > 0) ||
            (status === "offline" && v === false && n === 4) ||
            (status === "unknown" && v === null)),
        "检测数据无效",
      );
    }
    const devices = b.devices.map((p) => {
      const d = find(p.device_id);
      const { device_id, mac, broadcast, port } = d;
      Object.assign(d, {
        status: p.status,
        last_ping_time: now,
        last_seen_round_seq: b.round_seq,
        ping_attempts: p.ping_attempts,
        error:
          p.status === "unknown"
            ? String(p.error || "检测异常").slice(0, 150)
            : null,
      });
      const reply = { device_id, status: d.status, action: "none" };
      if (active(d)) {
        if (d.status === "online") {
          d.wake_status = "completed";
          log(d, "已确认开机");
        } else if (d.status === "offline" && now >= d.next_wol_time) {
          if (d.wol_attempts >= 3) {
            d.wake_status = "failed";
            log(d, "观察期结束，唤醒失败");
          } else {
            const grant_id = uuid();
            d.wake_status = "waking";
            d.wol_attempts++;
            d.last_grant_id = grant_id;
            d.last_report = null;
            d.last_grant_time = now;
            d.next_wol_time = s.cool[mac] = now + 120;
            if (d.wol_attempts === 3) d.final_observation_until = now + 120;
            const grant = {
              agent_id,
              round_id,
              device_id,
              request_id: d.request_id,
              grant_id,
            };
            db.put(
              "grant:" + grant_id,
              { ...grant, issued_at: now },
              24 * hour,
            );
            Object.assign(reply, grant, {
              action: "send_wol",
              mac,
              broadcast,
              port,
            });
            log(d, "授权唤醒 " + d.wol_attempts + "/3");
          }
        }
      }
      return { ...reply, wake_status: d.wake_status };
    });
    for (const mac of Object.keys(s.cool)) if (s.cool[mac] <= now) delete s.cool[mac];
    s.committed = b.round_seq;
    s.last_sync = now;
    r.sync = body;
    r.response = {
      agent_id,
      round_id,
      round_seq: b.round_seq,
      accepted: true,
      devices,
    };
    db.put(key, r, hour);
    return save(r.response);
  }
  const g = id(b.grant_id) && db.get("grant:" + b.grant_id);
  check(
    g &&
      ["agent_id", "device_id", "request_id", "round_id"].every(
        (k) => g[k] === b[k],
      ),
    "授权不匹配",
    409,
  );
  const d = find(g.device_id);
  if (path === "agent/claim") {
    check(
      !g.claimed &&
        now - g.issued_at < 30 &&
        d?.enabled &&
        d.last_grant_id === g.grant_id &&
        d.status === "offline" &&
        d.wake_status === "waking" &&
        d.request_id === g.request_id,
      "授权已失效或已领取",
      409,
    );
    g.claimed = true;
    db.put("grant:" + g.grant_id, g, 24 * hour);
    return { allowed: true, grant_id: g.grant_id };
  }
  check(path === "agent/wol-report", "接口不存在", 404);
  check(g.claimed && typeof b.wol_send_success === "boolean");
  if (g.report) {
    check(g.report === body, "上报冲突", 409);
    return { ok: true };
  }
  g.report = body;
  g.reported_at = now;
  db.put("grant:" + g.grant_id, g, 24 * hour);
  if (d?.last_grant_id === g.grant_id) {
    d.last_report = {
      success: b.wol_send_success,
      error: String(b.error || "").slice(0, 150),
    };
    log(d, b.wol_send_success ? "魔术包已发送" : "魔术包发送失败");
  }
  return save({ ok: true });
}
