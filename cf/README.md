# 远程开机控制台

## 通过 GitHub 和 Cloudflare 后台部署

本项目把手机页面、API 和 Durable Object 一起部署到一个 Cloudflare Worker。整个仓库可以放在 GitHub，Cloudflare 只需在 `cf` 目录执行部署。局域网里的 [Python Agent](../wol_agent/README.md) 单独在 Linux 主机上运行。

已有 Worker 时，直接查看第 2 步的「已有 Worker」或第 3 步的密钥设置。只更新代码时，参见[后续更新](#后续更新)。

### 1. 准备 GitHub 仓库

将整个项目推送到 GitHub，建议使用私有仓库。在 GitHub 打开生产分支，确认目录层级如下。

```text
仓库根目录/
├── cf/
│   ├── public/             手机页面、样式和脚本
│   ├── src/
│   │   ├── index.js        Worker 入口与鉴权
│   │   └── logic.js        设备和唤醒逻辑
│   ├── package.json
│   ├── package-lock.json
│   └── wrangler.toml       Worker 名称、静态资源、绑定与迁移
└── wol_agent/              Linux 主机上的 Docker Agent
```

提交前检查 `wol_agent/docker-compose.yml` 中的 `TOKEN` 是否留空。真实密钥只填在 Cloudflare 和服务器的 Dockge 中。不要上传 `.env`、`.dev.vars`、`node_modules/` 或 `.wrangler/`。

### 2. 连接 GitHub 并部署 Worker

登录 [Cloudflare 控制台](https://dash.cloudflare.com/)，选择目标账户，进入 **Workers 和 Pages（Workers & Pages）**。

- **首次创建**，点击 **创建应用程序 → GitHub**，按提示授权访问仓库并选中项目。选择 Workers 部署方式，避免将 `public` 单独发布成静态站点。
- **已有 Worker**，打开原 Worker，进入 **设置 → 构建（Builds）→ 连接（Connect）**，选择仓库。已连接时直接检查构建设置。沿用原 Worker 和 Durable Object 绑定，以便继续使用已有设备数据。

在构建配置中核对下表。部分字段位于高级设置。

| 后台字段 | 本项目填写值 |
|---|---|
| Worker 名称 | `home-wol-console`，必须和 [wrangler.toml](./wrangler.toml) 的 `name` 一致 |
| 生产分支（Production branch） | `main`，如果仓库使用其他生产分支，请选择实际分支 |
| 根目录（Root directory） | `cf`，即包含 `wrangler.toml` 的目录 |
| 构建命令（Build command） | 留空，前端已是静态文件 |
| 部署命令（Deploy command） | `npx wrangler deploy` |
| 构建用 API Token | 使用 Cloudflare 自动生成的部署凭据 |

如果 GitHub 仓库根目录直接放着 `wrangler.toml`，根目录选仓库根目录即可。若已有同名但无关的 Worker，先在仓库中修改 `name` 并提交，再用相同的新名称创建项目。

新项目点击 **保存并部署（Save and Deploy）**。已有 Worker 首次关联仓库后，向生产分支推送一次提交触发部署。在构建日志中确认部署成功，然后打开 Worker 概览中的 `https://home-wol-console.<你的子域>.workers.dev` 地址。若系统提示设置 workers.dev 子域名，按向导完成即可。

Wrangler 会按配置上传 `public/`，并通过 `v1` 迁移创建使用 SQLite 存储的 `Home` 类。可在 Worker 的 **绑定（Bindings）** 中检查 `HOME` 是否指向 `Home`。无需另建 D1、KV 或 Pages 项目。首次部署后能打开登录页，但配置下一步的密钥前，API 会返回 401。

界面参考 [Cloudflare 仓库接入指南](https://developers.cloudflare.com/workers/ci-cd/builds/) 和 [构建配置说明](https://developers.cloudflare.com/workers/ci-cd/builds/configuration/)。

### 3. 设置运行时密钥 TOKEN

1. 打开已部署的 Worker，进入 **设置 → 变量和机密（Variables and Secrets）→ 添加**。确认正在配置生产环境的运行时变量，构建设置里的变量不会供此处的登录接口读取。
2. 类型选择 **Secret（密钥）**，名称填大写的 **`TOKEN`**。小写 `token` 无效。
3. 值填一串随机密钥，例如用密码管理器生成的 64 位十六进制字符串。只填密钥本身，勿加引号或 `Bearer ` 前缀。先保存到自己的密码管理器，后台保存后只显示「值已加密」。
4. 点击 **部署** 或 **保存并部署**。打开生产地址，输入同一密钥。能进入「我的电脑」即表示鉴权和设备查询成功。此时没有电脑或 Agent 未同步都属正常。

手机、外部 API 和 Agent 共用这个密钥，持有者可管理所有设备和上报状态。请勿使用 Cloudflare 账户的 API Token 作为登录密钥。详见 [Worker 运行时密钥](https://developers.cloudflare.com/workers/configuration/secrets/)。

### 4. 绑定自定义域名（可选）

使用默认 `workers.dev` 地址可跳过本步。若希望用 `https://wol.example.com` 访问，请把示例域名替换成自己的域名。

1. 确认根域名在同一个 Cloudflare 账户中显示 **Active**。若尚未接入，按 [DNS 接入指南](https://developers.cloudflare.com/dns/zone-setups/full-setup/setup/) 添加域名，核对现有网站和邮件记录后再修改注册商处的名称服务器。
2. 在 Worker 中打开 **设置 → 域和路由（Domains & Routes）→ 添加 → 自定义域（Custom Domain）**。
3. 输入 `wol.example.com`，不带 `https://`、路径或通配符。若该名称已有 DNS 记录，先核对用途，或选一个未使用的子域名。
4. 点击 **添加自定义域**，等待 DNS 和证书生效。Cloudflare 会创建所需记录，无需将域名解析到家庭公网 IP。用新地址打开页面并重新登录。

参见 [Cloudflare 自定义域名配置](https://developers.cloudflare.com/workers/configuration/routing/custom-domains/)。

### 5. 连接 Dockge 并验证开机

先按 [Agent 部署说明](../wol_agent/README.md) 在 Linux 主机构建 `wol-agent:local` 镜像。将 [docker-compose.yml](../wol_agent/docker-compose.yml) 粘贴到 Dockge，找到已有的 `environment`，修改其中两项，保留其余配置。

```yaml
environment:
  WORKER_URL: "https://wol.example.com"
  TOKEN: "替换为第 3 步保存的密钥"
```

`WORKER_URL` 填实际可访问的 HTTPS 根地址，不加 `/api`。保存并部署容器。服务器不需要开放公网入站端口。

1. 在 Dockge 日志中确认出现「全量同步成功」。尚未添加电脑时显示「共 0 台」也表示连接正常。
2. 在手机端确认 **Agent 在线**，点击 **添加电脑**。填写固定局域网 IP、支持 WOL 的网卡 MAC 和广播地址。页面按 /24 推算广播地址，其他网段请自行更正。
3. 先让电脑保持开机，确认下一轮检测显示在线。再关机，等页面显示离线后点击 **开机**。Agent 发包后，页面需等 Ping 成功才显示在线。

页面每 5 秒刷新，30 秒未同步会提示状态过期。操作日志保留最近 100 条。手机密钥保存在当前标签页的 sessionStorage，刷新时自动验证。浏览器恢复标签页时可能同时恢复会话，共用设备请主动退出。

## 后续更新

- **更新 Worker 或页面**。将 `cf/` 的改动推送到已连接的生产分支，在 Worker 的构建记录中核对提交和部署结果。只更新云端时无需重建 Agent 镜像。
- **更换密钥**。先在 Worker 中更新生产环境的 `TOKEN` 并部署，再修改 Dockge 的 `TOKEN`，重新创建容器。手机端用新密钥登录。
- **更换域名**。新域名验证通过后，更新 Dockge 的 `WORKER_URL` 并重新创建容器。仅修改环境变量无需重新构建镜像。

## 常见问题

| 现象 | 排查方法 |
|---|---|
| 构建找不到入口或 Wrangler 配置 | 检查生产分支是否包含 `cf/wrangler.toml`，整个仓库部署时根目录填 `cf` |
| Worker 名称不匹配 | 对照后台名称和 `wrangler.toml` 中的 `name`，确认连接了正确项目 |
| 能打开页面但登录返回 401 | 检查生产环境运行时 Secret 是否为大写 `TOKEN`，保存后是否部署，输入值是否多了空格或前缀 |
| 登录成功但 Agent 未同步 | 查看 Dockge 日志，核对地址、密钥和代理。可在 Linux 服务器用下方命令检查健康接口 |
| 健康接口返回 503 | 检查生产部署的 `HOME` 绑定、迁移记录和 Worker 实时日志 |
| Agent 在线但电脑持续离线 | 检查 IP、局域网连通性和目标电脑防火墙是否允许 ICMP 回显 |

在 Linux 的 Bash 中执行以下命令。输入密钥时终端不回显。成功时应看到 `"ready":true`、`"worker":"ok"` 和 `"durable_objects":"ok"`。

```bash
WORKER_URL=https://wol.example.com
read -rsp "输入共享密钥 " TOKEN
echo
curl -sS --max-time 10 -H "Authorization: Bearer $TOKEN" "$WORKER_URL/api/agent/health"
echo
unset TOKEN
```

## 可选方案：本地 Wrangler 部署

已通过 GitHub 自动部署时可跳过。在安装 Node.js 和 npm 的电脑上，从仓库根目录执行以下命令。先确认当前 Cloudflare 账户和 Worker 名称正确。最后一条命令仅在首次设置或更换密钥时执行。

```sh
cd cf
npm ci
npx wrangler login
npm run deploy
npx wrangler secret put TOKEN
```

## 接口

所有 API 都需要 Authorization 请求头，值为 Bearer 加空格和密钥。POST 请求体为 JSON。以下示例使用环境变量 WORKER_URL、TOKEN。

```sh
curl -H "Authorization: Bearer $TOKEN" "$WORKER_URL/api/pc/status"
curl -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"device_id":"替换为设备ID","request_id":"每次新请求使用新的UUID"}' "$WORKER_URL/api/pc/wake"
```

| 方法与路径 | 参数或用途 |
|---|---|
| GET /api/pc/status | 设备、日志、最近同步时间 |
| POST /api/pc/add | name、ip、mac、broadcast，可选 port、enabled、note |
| POST /api/pc/update | device_id 及完整配置 |
| POST /api/pc/delete | device_id |
| POST /api/pc/enable | device_id、enabled 布尔值 |
| POST /api/pc/wake | device_id，可选 request_id，重试请复用同一 UUID |
| GET /api/agent/health | 检查 Worker 和 Durable Object |
| POST /api/agent/round/start | agent_id 固定为 agent-001，round_id 使用 UUID |
| POST /api/agent/round/sync | 轮次、配置版本和所有启用设备的检测结果 |
| POST /api/agent/claim | agent_id、round_id、device_id、request_id、grant_id |
| POST /api/agent/wol-report | 同领取字段，另传 wol_send_success 和 error |

单个 Durable Object 使用同步事务。轮次重试记录保留约 1 小时，请求及授权约 24 小时，在新轮次开始时清理。每分钟允许创建 20 个新开机任务。一次授权仅能在 30 秒内领取一次，领取响应丢失时跳过本次发送。任务结束后才能编辑、删除或禁用设备。授权时即计次并开始 120 秒冷却，第三次后再观察 120 秒，检测异常继续等待，确认离线才失败。

本地开发可在 cf/.dev.vars 中填写 TOKEN 后执行 npm run dev。运行 npm test 测试状态机。在 Python 环境装好 ../wol_agent/requirements.txt 后，运行 node integration.mjs 联调临时本地 Worker 与 Agent，模拟 Ping 和 UDP 发送。

