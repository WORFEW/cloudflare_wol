const $ = (s) => document.querySelector(s);
const editor = $("#editor"),
  f = editor.elements,
  dialog = $("dialog");
const sessionKey = "wol.token";
let token = "",
  editing = null,
  timer,
  revision = 0,
  busy = false;
const date = (t) => (t ? new Date(t * 1000).toLocaleString("zh-CN") : "暂无");
function el(tag, text, cls = "") {
  const e = document.createElement(tag);
  e.textContent = text;
  e.className = cls;
  return e;
}
function button(text, fn, cls = "") {
  const e = el("button", text, cls);
  e.onclick = fn;
  return e;
}
function notify(text) {
  $("#notice").textContent = text;
  $("#notice").hidden = false;
  clearTimeout(timer);
  timer = setTimeout(() => ($("#notice").hidden = true), 3600);
}
function tab(name) {
  for (const item of document.querySelectorAll("[data-tab]")) {
    const selected = item.dataset.tab === name;
    item.classList.toggle("selected", selected);
    $("#" + item.dataset.tab).hidden = !selected;
  }
}
function logout() {
  token = "";
  try {
    sessionStorage.removeItem(sessionKey);
  } catch {
    // 浏览器禁用存储时只使用页面内存。
  }
  revision++;
  dialog.close();
  $("#login").reset();
  $("#login").hidden = false;
  $("nav").hidden = true;
  tab("");
  $("#list").replaceChildren();
  $("#history").replaceChildren();
}
async function api(route, body) {
  const requestToken = token;
  const res = await fetch("/api/pc/" + route, {
    method: body ? "POST" : "GET",
    cache: "no-store",
    redirect: "error",
    headers: {
      Authorization: "Bearer " + token,
      "Content-Type": "application/json",
    },
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(10000),
  });
  if (res.status === 401) {
    if (requestToken === token) logout();
    throw Error("密钥无效，请重新输入");
  }
  const data = await res.json();
  if (!res.ok) throw Error(data.error || "请求失败");
  return data;
}
async function change(route, body) {
  if (busy) return;
  busy = true;
  try {
    await api(route, body);
    dialog.close();
    notify("操作成功");
    await refresh();
  } catch (e) {
    if (dialog.open) $("#invalid").textContent = e.message;
    else notify(e.message);
  } finally {
    busy = false;
  }
}
function edit(d) {
  editing = d;
  editor.reset();
  $("#invalid").textContent = "";
  $("#remove").hidden = !d;
  $("h2").textContent = d ? "编辑电脑" : "添加电脑";
  if (d) {
    for (const k of ["name", "ip", "mac", "broadcast", "port", "note"])
      f[k].value = d[k];
    f.enabled.checked = d.enabled;
  }
  dialog.showModal();
}
f.ip.onchange = () => {
  if (!f.broadcast.value && /^\d+(\.\d+){3}$/.test(f.ip.value))
    f.broadcast.value = f.ip.value.replace(/\d+$/, "255");
};
editor.onsubmit = (e) => {
  e.preventDefault();
  change(editing ? "update" : "add", {
    ...Object.fromEntries(new FormData(editor)),
    device_id: editing?.device_id,
    enabled: f.enabled.checked,
    port: Number(f.port.value),
  });
};
$("#remove").onclick = () => {
  if (confirm("确认删除 " + editing.name + "？"))
    change("delete", { device_id: editing.device_id });
};
$("#close").onclick = () => dialog.close();
$("#add").onclick = () => edit(null);
$("#logout").onclick = logout;
for (const item of document.querySelectorAll("[data-tab]"))
  item.onclick = () => tab(item.dataset.tab);

function card(d, now, live) {
  const { device_id, request_id } = d;
  const active = ["pending", "waking"].includes(d.wake_status);
  const status = !d.enabled
    ? "已禁用"
    : !live
      ? "状态过期"
      : !d.last_ping_time
        ? "等待检测"
        : d.status === "unknown"
          ? "检测异常"
          : d.status === "online"
            ? "在线"
            : { waking: "唤醒中", pending: "等待唤醒", failed: "唤醒失败" }[
                d.wake_status
              ] || "离线";
  const box = el("article", "", "card"),
    head = el("header", ""),
    row = el("div", "", "actions");
  head.append(
    el("b", d.name),
    el(
      "span",
      status,
      "tag " + (live && d.enabled ? (active ? "waking" : d.status) : ""),
    ),
  );
  box.append(
    head,
    el("p", d.ip + " · " + d.mac),
    el("small", "上次检测 " + date(d.last_ping_time)),
  );
  if (d.note) box.append(el("p", d.note));
  if (d.error) box.append(el("p", d.error));
  if (active) {
    const left = Math.max(0, Math.ceil(d.next_wol_time - now));
    box.append(
      el(
        "p",
        "已授权 " +
          d.wol_attempts +
          "/3 次 · " +
          (left
            ? (d.wol_attempts === 3 ? "观察剩余 " : "冷却剩余 ") + left + " 秒"
            : "等待检测"),
      ),
    );
    row.append(
      button(
        "取消唤醒",
        () => change("wake/cancel", { device_id, request_id }),
        "red",
      ),
    );
  } else {
    row.append(
      button("编辑", () => edit(d), "link"),
      button(
        d.enabled ? "禁用" : "启用",
        () => change("enable", { device_id, enabled: !d.enabled }),
        "link",
      ),
    );
    if (d.enabled) {
      const wake = button(
        live && d.status === "online" ? "已开机" : "开机",
        () => change("wake", { device_id, request_id: crypto.randomUUID() }),
      );
      wake.disabled = live && d.status === "online";
      row.append(wake);
    }
  }
  box.append(row);
  return box;
}
async function refresh() {
  const seq = ++revision;
  try {
    const x = await api("status");
    if (seq !== revision || !token) return;
    const live = x.timestamp - x.last_sync < 30;
    $("#agent").textContent =
      (live ? "🟢 Agent 在线" : "⚪ Agent 未同步") + " · " + date(x.last_sync);
    $("#detail").textContent = "agent-001 · 最近同步轮次 " + x.round_seq;
    const count = (k) =>
      live ? x.devices.filter((d) => d.enabled && d.status === k).length : "—";
    $("#stats").replaceChildren(
      ...[
        ["全部", x.devices.length],
        ["在线", count("online")],
        ["离线", count("offline")],
      ].map(([name, n]) => {
        const node = el("div", "");
        node.append(el("b", n), el("small", name));
        return node;
      }),
    );
    $("#list").replaceChildren(
      ...x.devices.map((d) => card(d, x.timestamp, live)),
    );
    if (!x.devices.length)
      $("#list").append(el("p", "还没有电脑，点击右上角添加。", "card"));
    $("#history").replaceChildren(
      ...x.logs.map((l) => {
        const row = el("div", l.name + " · " + l.event);
        row.append(el("br", ""), el("small", date(l.time)));
        return row;
      }),
    );
    if (!x.logs.length) $("#history").textContent = "暂无操作记录";
    if ($("nav").hidden) {
      try {
        sessionStorage.setItem(sessionKey, token);
      } catch {
        notify("浏览器禁用了会话存储，刷新后需重新登录");
      }
      $("#login").hidden = true;
      $("nav").hidden = false;
      tab("home");
    }
  } catch (e) {
    if ($("nav").hidden) $("#login").hidden = false;
    $("#agent").textContent = "刷新失败，当前显示上次数据";
    notify(e.message);
  }
}
$("#login").onsubmit = (e) => {
  e.preventDefault();
  token = e.target.elements.token.value.trim();
  e.target.reset();
  refresh();
};
setInterval(() => {
  if (token && !document.hidden && !busy && !$("nav").hidden) refresh();
}, 5000);
function restoreSession() {
  try {
    token = sessionStorage.getItem(sessionKey) || "";
  } catch {
    return;
  }
  if (token) {
    $("#login").hidden = true;
    refresh();
  } else if (!$("nav").hidden) {
    logout();
  }
}
restoreSession();
window.addEventListener("pageshow", (event) => {
  if (event.persisted) restoreSession();
});
