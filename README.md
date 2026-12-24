# Cloudflare WOL · 远程开机

用手机浏览器查看家里电脑的在线状态，点击「开机」远程唤醒电脑。你需要一个 Cloudflare Worker 和一台留在家里、持续运行的 Linux 主机。家里无需固定公网 IP，也无需在路由器上配置端口转发。

[系统设计](./完整设计文档.md) · [Worker 部署与 API](./cloudflare_wol_console/README.md) · [Agent 部署与日志](./wol_agent/README.md) · [Compose 配置](./wol_agent/docker-compose.yml)

## 手机控制台预览

<p align="center">
  <img src="./screenshots/mobile-dashboard.jpg" width="300" alt="手机控制台「我的电脑」页面，显示 Agent 在线、两台电脑的在线状态和开机按钮">
</p>

## 工作原理

```mermaid
flowchart LR
    Phone["手机控制台"] -->|HTTPS| Worker["Cloudflare Worker"]
    Worker --> Storage["Durable Object · SQLite"]
    Agent["Linux Agent"] -->|HTTPS 主动轮询| Worker
    Agent -->|Ping 检测与 WOL 广播| PC["目标电脑"]
```

手机提交开机请求后，Worker 通过 Durable Object 保存任务。Agent 主动获取设备列表，用 Ping 检测每台电脑，再将状态同步到云端。只有确认设备离线并领取到云端授权后，Agent 才会向局域网广播 WOL 魔术包。后续检测收到 Ping 回复，页面才会显示「在线」。

**多久能看到状态变化？** Agent 完成检测和上报后默认等待 **10 秒**，再开始下一次同步。手机控制台在前台空闲时每 **5 秒**读取一次云端状态。距上次成功同步满 **30 秒**时，页面提示状态过期。刷新页面不会让 Agent 提前开始检测。

## 部署前准备

- **云端**：准备 Cloudflare 账号。下面以 GitHub 仓库部署为例，也可以按 [Wrangler 命令行部署说明](./cloudflare_wol_console/README.md#可选方案本地-wrangler-部署) 从本地发布。
- **常开主机**：安装 Docker 和 Docker Compose，能访问 Worker，与目标电脑处于同一局域网广播域。当前 Agent 标识固定为 `agent-001`，每个控制台只运行一个 Agent。
- **目标电脑**：在 BIOS/UEFI 和网卡设置中启用 Wake-on-LAN，确认关机后网卡仍可接收魔术包。允许来自 Agent 的 ICMP 回显，建议在路由器中为这块网卡保留固定的局域网 IP。

> **Windows 目标电脑必须允许 Agent 主机 Ping。** 请在 Windows 防火墙的入站规则中允许来自 Agent 主机局域网 IP 的 ICMPv4 回显请求。否则，即使电脑已开机，控制台也可能显示「离线」。

## 第一步：部署云端控制台

将整个仓库推送到 GitHub。在 [Cloudflare 控制台](https://dash.cloudflare.com/) 的 **Workers & Pages** 中创建 Worker，连接仓库并选择生产分支。构建设置与 [cloudflare_wol_console/wrangler.toml](./cloudflare_wol_console/wrangler.toml) 保持一致。

| 配置项      | 填写内容                |
| ----------- | ----------------------- |
| Worker 名称 | `home-wol-console`    |
| 根目录      | `cloudflare_wol_console`   |
| 构建命令    | 留空                    |
| 部署命令    | `npx wrangler deploy` |

部署后，在 Worker 的生产环境中添加名为 **`TOKEN`** 的运行时 Secret，填入自行生成的随机密钥，保存并部署。记下 Worker 的 HTTPS 根地址，例如 `https://home-wol-console.<你的子域>.workers.dev`。自定义域名可选。

> 手机、Agent 和外部 API 共用这一个密钥。持有者可以管理全部设备。请勿使用 Cloudflare 账户的 API Token，也不要将真实密钥提交到仓库。

**验证**　用手机打开 Worker 地址，输入密钥，点击「进入控制台」。看到「我的电脑」即表示登录成功。此时显示「Agent 未同步」是正常的。

## 第二步：启动局域网 Agent

在常开 Linux 主机上获取项目代码，从仓库根目录执行以下命令。Compose 使用本地镜像，首次启动前需要先构建。

```sh
cd wol_agent
docker build -t wol-agent:local .
```

在 Dockge 编辑器或服务器的部署副本中修改 [docker-compose.yml](./wol_agent/docker-compose.yml) 现有的 `environment`。其余配置可先保留默认值，详见 [Agent 环境变量](./wol_agent/README.md#环境变量)。

| 变量           | 怎么填                                               |
| -------------- | ---------------------------------------------------- |
| `WORKER_URL` | 必填，使用第一步能登录的 HTTPS 根地址，不加 `/api` |
| `TOKEN`      | 必填，与手机登录密钥完全一致，不加 `Bearer ` 前缀  |
| `PROXY`      | 可选，留空直连。仅代理 Agent 到 Worker 的 HTTP 请求  |

以下两种启动方式任选一种。

**Dockge**　将完整的 Compose 文件粘贴到同一台主机的 Dockge 编辑器中，在编辑器里填入上述值并部署。打开容器日志查看同步结果。

**命令行**　在服务器上单独保存一份部署配置，避免把密钥写进仓库。以下命令从上一步的 `wol_agent` 目录执行，首次部署时复制一次即可。

```sh
mkdir -p "$HOME/wol-agent"
cp -n docker-compose.yml "$HOME/wol-agent/docker-compose.yml"
cd "$HOME/wol-agent"
chmod 600 docker-compose.yml
vi docker-compose.yml
docker compose config --quiet
docker compose up -d
docker compose logs -f wol-agent
```

**验证**　日志出现「全量同步成功」，手机页面显示「Agent 在线」。首次同步显示「共 0 台」也表示连接成功。按 `Ctrl+C` 退出日志查看，容器会继续运行。

## 第三步：添加电脑并验证开机

先让目标电脑保持开机。在手机控制台点击「添加电脑」，按实际网络填写。以下示例适用于 `192.168.1.0/24` 网段。

| 字段      | 示例                  | 说明                                      |
| --------- | --------------------- | ----------------------------------------- |
| 电脑名称  | 书房电脑              | 便于在列表中识别                          |
| 局域网 IP | `192.168.1.50`      | 目标电脑的 IPv4 地址                      |
| MAC 地址  | `AA:BB:CC:DD:EE:01` | 目标电脑上已启用 WOL 的网卡地址           |
| 广播地址  | `192.168.1.255`     | 页面按 /24 推算，其他子网需按实际掩码更正 |
| UDP 端口  | `9`                 | 默认值                                    |

1. 保存后等待页面显示「在线」。如果电脑开着却显示「离线」，先解决 Ping 连通性问题。
2. 正常关闭目标电脑，保持 Agent 主机运行。等页面显示「离线」后，点击一次「开机」。
3. 页面会显示「等待唤醒」或「唤醒中」。确认电脑启动并重新显示「在线」，首次验证即完成。

**为什么发包后还要等？** 默认每次授权会连续发送 3 个魔术包，算一次唤醒尝试。单个任务最多授权 3 次，两次授权之间至少等待 120 秒。最后一次授权后再观察 120 秒，确认仍离线才判定失败。检测异常时不会发包。

## 常见问题

| 现象                           | 优先检查                                                                                          |
| ------------------------------ | ------------------------------------------------------------------------------------------------- |
| 页面能打开，登录返回 401       | 确认生产环境的运行时 Secret 名为 `TOKEN`，保存后已部署，输入值没有多余空格                      |
| 容器找不到 `wol-agent:local` | 在运行容器的主机上进入源码的 `wol_agent/` 目录，执行第二步的构建命令                            |
| Agent 未同步或状态过期         | 页面距上次同步满 30 秒就会提示过期。查看容器日志，核对 `WORKER_URL`、`TOKEN` 和大写 `PROXY` |
| 电脑开着却显示离线             | 在 Agent 主机上执行 `ping -c 4 192.168.1.50`（替换为目标电脑的 IP）。若无回复，检查 Windows 防火墙的 ICMPv4 入站规则和网络隔离设置 |
| 显示检测异常                   | 查看 Agent 的检测警告，检查 Ping 权限和 `DEVICE_TIMEOUT` 是否足够完成整组检测                    |
| 魔术包已发送，电脑仍未启动     | 核对网卡 MAC、广播地址和广播域，再检查主板唤醒设置及关机后的网卡供电                              |

需要逐次查看 Ping 和 HTTP 耗时时，将 `LOG_LEVEL` 改为 `DEBUG` 并重新创建容器。更多排查命令见 [Worker 健康检查](./cloudflare_wol_console/README.md#常见问题) 和 [Agent 日志说明](./wol_agent/README.md#运行日志)。

## 更新与维护

- **仅更新页面或 Worker**：将 `cloudflare_wol_console/` 的改动推送到已连接的生产分支，检查 Cloudflare 部署结果。
- **更新 Agent 代码或依赖**：在源码的 `wol_agent/` 目录重新构建 `wol-agent:local`，再在 Dockge 重新部署，或在部署配置所在目录执行 `docker compose up -d --force-recreate`。
- **更换密钥**：更新 Worker 的 `TOKEN` 并部署，同步修改 Agent 配置并重新创建容器，最后用新密钥登录手机控制台。
