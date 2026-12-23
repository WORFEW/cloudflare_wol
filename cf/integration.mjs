import { Miniflare, convertV4MiniflareOptions } from "miniflare";
import { spawnSync } from "node:child_process";
import assert from "node:assert/strict";

const mf = new Miniflare(
  convertV4MiniflareOptions({
    workers: [
      {
        name: "wol",
        modules: ["src/index.js", "src/logic.js"].map((path) => ({
          type: "ESModule",
          path,
        })),
        compatibilityDate: "2026-01-01",
        bindings: { TOKEN: "integration" },
        durableObjects: { HOME: { className: "Home", useSQLite: true } },
      },
    ],
  }),
);
try {
  const url = await mf.ready;
  assert.equal((await fetch(new URL("/api/pc/status", url))).status, 401);
  const child = spawnSync("python", ["-B", "integration.py", url.origin], {
    cwd: "../wol_agent",
    stdio: "inherit",
    timeout: 30000,
  });
  assert.equal(child.status, 0);
} finally {
  await mf.dispose();
}
