import { DurableObject } from "cloudflare:workers";
import { run, Problem } from "./logic.js";

const json = (data, status = 200) =>
  Response.json(data, { status, headers: { "Cache-Control": "no-store" } });

export default {
  async fetch(req, env) {
    const enc = new TextEncoder();
    const actual = enc.encode(req.headers.get("Authorization") || "");
    const expected = enc.encode("Bearer " + env.TOKEN);
    if (
      !env.TOKEN ||
      actual.length !== expected.length ||
      !crypto.subtle.timingSafeEqual(actual, expected)
    )
      return json({ error: "密钥无效" }, 401);
    try {
      return await env.HOME.get(env.HOME.idFromName("home")).fetch(req);
    } catch {
      return json({ error: "状态服务不可用" }, 503);
    }
  },
};

export class Home extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.storage = ctx.storage;
    const sql = ctx.storage.sql;
    this.exec = (...args) => sql.exec(...args).toArray();
    this.exec(
      "CREATE TABLE IF NOT EXISTS records (key TEXT PRIMARY KEY, data TEXT, expires INTEGER)",
    );
    this.exec("CREATE INDEX IF NOT EXISTS expiry ON records(expires)");
  }
  async fetch(req) {
    const path = new URL(req.url).pathname.slice(5);
    const read = ["pc/status", "agent/health"].includes(path);
    if (req.method !== (read ? "GET" : "POST"))
      return json({ error: "请求方法错误" }, 405);
    let b = {};
    if (!read) {
      try {
        b = await req.json();
        if (!b || typeof b !== "object" || Array.isArray(b)) throw Error();
      } catch {
        return json({ error: "JSON 格式错误" }, 400);
      }
    }
    try {
      const now = Date.now();
      const db = {
        get: (key) =>
          JSON.parse(
            this.exec("SELECT data FROM records WHERE key=?", key)[0]?.data ??
              "null",
          ),
        put: (key, value, ttl = null) =>
          this.exec(
            "INSERT OR REPLACE INTO records VALUES(?,?,?)",
            key,
            JSON.stringify(value),
            ttl && now + ttl,
          ),
      };
      return json(
        this.storage.transactionSync(() => {
          if (path === "agent/round/start")
            this.exec("DELETE FROM records WHERE expires<=?", now);
          return run(db, path, b, now);
        }),
      );
    } catch (e) {
      if (e instanceof Problem) return json({ error: e.message }, e.code);
      console.error(e);
      return json({ error: "状态服务不可用" }, 503);
    }
  }
}
