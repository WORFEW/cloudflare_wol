# Linux 局域网 WOL Agent

[项目首页](../README.md) · [云端部署](../cf/README.md) · [系统设计](../完整设计文档.md) · [Compose 配置](./docker-compose.yml)

Agent 运行在常开的 Linux 主机上，主动向 Worker 同步设备状态，获得授权后在局域网发送魔术包。每个控制台只运行一个 Agent。目标电脑关机时，Agent 主机必须继续运行。

## 部署与启动

1. 先部署 Worker，确认手机可以用共享密钥登录。准备一台与目标电脑处于同一广播域的 Linux 主机，安装 Docker 和 Compose。
2. 在目标电脑的 BIOS/UEFI 和网卡设置中启用 WOL，确认关机后网卡仍供电。建议固定局域网 IP。**Windows 防火墙需要允许来自 Agent 主机的 ICMPv4 回显请求。**
3. 在 Linux 主机的仓库根目录执行以下命令。Compose 使用 `pull_policy: never`，必须在实际运行容器的主机上先构建本地镜像。

```sh
cd wol_agent
docker build -t wol-agent:local .
```

**Dockge 部署**　把完整的 [docker-compose.yml](./docker-compose.yml) 粘贴到编辑器中，填写 `WORKER_URL` 和 `TOKEN`，按需配置 `PROXY`，保存并部署。密钥在部署配置中为明文，避免分享配置截图或提交到 Git。

**命令行部署**　从刚才的 `wol_agent/` 目录执行以下命令。在独立目录维护运行配置，编辑后保存退出。已经使用 Dockge 时请跳过。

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

看到「全量同步成功」后，确认手机显示「Agent 在线」。没有添加设备时同步 0 台是正常现象。添加电脑后先在开机状态验证在线，再关机测试唤醒。

## 环境变量

程序直接读取 Compose 的 `environment`，无需创建 `config.py` 或 `.env`。[.env.example](./.env.example) 仅供查阅。时间单位均为秒。

| 名称 | 默认值或要求 | 用途 |
| --- | --- | --- |
| `WORKER_URL` | 必填 | Worker 的 HTTPS 根地址，例如 `https://wol.example.com`，不要附加 `/api` |
| `TOKEN` | 必填 | 与 Worker 运行时 Secret 和手机登录密钥一致，不加 `Bearer ` 前缀 |
| `PROXY` | 留空直连 | 仅代理 Worker 请求，旧配置中的小写 `proxy` 请改为大写 |
| `LOG_LEVEL` | `INFO` | 排查逐次 Ping 和 HTTP 耗时时使用 `DEBUG` |
| `TZ` | `Asia/Shanghai` | 容器时区，影响日志时间 |
| `MAX_CONCURRENCY` | 20 | 检测和唤醒阶段各自允许同时处理的设备数，正整数 |
| `PING_TIMEOUT` | 1 | 单次 Ping 等待回复的时间，须大于 0 |
| `PING_INTERVAL` | 0.2 | 同一台设备两次 Ping 之间的间隔，可为 0 |
| `DEVICE_TIMEOUT` | 10 | 单台设备整组检测的上限，须大于 0 |
| `POLL_INTERVAL` | 10 | 整轮结束后到下次同步前的等待时间，须大于 0 |
| `HTTP_TIMEOUT` | 10 | 含健康检查在内，每次 HTTP 尝试的总超时，须大于 0 |
| `WOL_PACKETS` | 3 | 每次领取授权后广播的魔术包数量，正整数 |
| `WOL_INTERVAL` | 0.2 | 同组魔术包的发送间隔，可为 0 |

容器使用 host 网络和 `NET_RAW`，无需映射入站端口。若代理运行在宿主机，可设置 `PROXY: "http://127.0.0.1:7890"`。代理在其他设备上时请填写对应的局域网地址。Ping 和 WOL 广播始终在本地执行。

## 检测与轮询

- 每台设备最多 Ping 4 次，任意一次成功即在线，连续 4 次正常执行但无响应才判为离线。进程错误或整组超时记为 `unknown`，跳过唤醒并照常上报。
- 调整超时时，建议 `DEVICE_TIMEOUT` 大于 `4 × PING_TIMEOUT + 3 × PING_INTERVAL`，并为启动进程留出余量。默认四次无响应约需 4.6 秒。
- 同步并处理完所有授权和上报后，再等待 **10 秒**。例如本次耗时 4.8 秒，两次开始时间就相隔约 14.8 秒。手机页面每 5 秒刷新，距上次成功同步满 30 秒显示状态过期。
- 所有 Agent 接口复用一个 HTTPX 会话。请求异常、非 200 响应或响应格式错误时，固定等待 3 秒重试，含首次最多尝试 3 次。一次请求连续超时约需 36 秒。健康检查也使用 `HTTP_TIMEOUT`。
- 只有全量同步通过校验，且云端确认领取授权后才广播。HTTP 重试不会重新执行 UDP 发包。领取成功但响应丢失时，重复领取会被拒绝。Agent 不在本地保存待上报任务，进程中断时可能丢失尚未上报的结果。

## 运行日志

默认输出到控制台和容器内的 `/app/logs/局域网唤醒.log`。下方示例省略时间戳。同步日志不显示内部轮次编号。

```text
INFO | 开始执行同步
INFO | 检测完成，在线 1，离线 1，异常 0
SUCCESS | 全量同步成功，共 2 台，获准唤醒 0 台
INFO | 同步结束，耗时 4.80 秒，等待 10.0 秒
```

| 日志 | 保留规则 |
| --- | --- |
| Docker 标准输出 | Compose 配置为每个文件 5 MB，最多 2 个文件 |
| Loguru 文件 | 每 100 MB 轮转，保留 3 个 gzip 压缩历史文件，默认未挂载数据卷，重建容器后不保留 |
| 手机操作日志 | 云端保留最近 100 条设备事件，不包含完整运行日志 |

`run_agent` 捕获整轮异常后用 `logger.exception` 打印堆栈，等待后继续下一次同步。单台检测异常记录警告，发送失败记录错误并尝试上报。看到「魔术包已发送」仅表示本机发送调用成功，等后续 Ping 确认在线后才算开机成功。

## 更新与停止

- 只修改运行参数时，在 Dockge 重新部署，或在部署目录执行 `docker compose up -d --force-recreate`。旧配置中显式填写的 `POLL_INTERVAL: "5"` 会继续生效，如需改用新默认值请更新为 `"10"`。
- 更新代码、依赖或 Dockerfile 后，在源码的 `wol_agent/` 目录重新构建镜像，再回到部署目录重建容器。
- 命令行部署可在部署目录执行 `docker compose stop` 暂停，`docker compose start` 恢复，`docker compose down` 停止并移除容器。已保存在云端的设备配置不会因此清空。

## 代码与测试

`main.py` 调用 [任务入口](./tasks/run_wol_agent.py) 初始化日志和 HTTP 会话。[wol.py](./managements/wol_managements/wol.py) 组织调度与全量同步，[device.py](./managements/wol_managements/device.py) 执行单台检测、领取、发送与上报。`core/` 封装通用工具，`models/` 定义数据类型。

在 Python 3.12 环境中从源码的 `wol_agent/` 目录执行以下命令。测试使用模拟检测和发送，跨端联调见 [Worker 测试](../cf/README.md#本地开发与测试)。

```sh
python -m pip install -r requirements.txt
python -m unittest
```
