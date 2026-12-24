# Linux 局域网 WOL Agent

先按照 ../cf/README.md 部署 Worker。选择与目标电脑处于同一广播域且持续运行的 Linux 主机，安装 Docker 和 Compose。仅启动一个 Agent。

在 Dockge 的 Compose 编辑器中粘贴 docker-compose.yml，直接修改 environment 下的 WORKER_URL 和 TOKEN。填写 Worker 的 HTTPS 根地址和与 Worker Secret 相同的密钥，勿添加 Bearer 前缀。Agent 直接读取 Compose 注入的环境变量，无需创建 .env 或 config.py。密钥会明文保存在 Dockge 的项目配置中，请勿将填入密钥的文件提交到 GitHub。

在服务器的 wol_agent 目录执行第一条命令构建镜像，然后在 Dockge 中部署。若使用命令行管理，在本地部署用的 docker-compose.yml 中填写同样的配置，再执行以下命令。

```sh
docker build -t wol-agent:local .
docker compose up -d
docker compose logs -f wol-agent
```

Compose 只使用本地镜像 `wol-agent:local`。首次部署或更新代码、依赖、Dockerfile 后，先运行上面的构建命令，成功后再启动容器。仅修改 environment 时，在 Dockge 中重新部署或执行 `docker compose up -d --force-recreate` 即可。前台启动用 `docker compose up`，停止并移除容器用 `docker compose down`。

也可打开 Docker 管理界面的容器日志页。Python 通过 Loguru 向标准输出打印中文日志，同时写入 `logs/局域网唤醒.log`，每 100 MB 轮转，保留 3 份 gzip 压缩历史日志。默认日志在容器内，重建容器后不保留。Docker 自行保存输出并按每个文件 5 MB、最多 2 个文件轮转。需要逐次 Ping 和 HTTP 耗时时将 LOG_LEVEL 改为 DEBUG。

## 可选代理

在 Dockge 的 environment 中设置大写 `PROXY: "http://127.0.0.1:7890"`，即可让 Agent 通过 HTTP 代理访问 Cloudflare。当前使用 Linux host 网络，127.0.0.1 指向 Docker 宿主机。若代理在其他设备上，请填写该设备的局域网地址。留空 `PROXY: ""` 或删除这一项即可直连。局域网 Ping 和 WOL 不经过代理。

## 代码结构

- `main.py` 保留原启动方式，调用 `tasks/run_wol_agent.py` 校验环境变量、配置日志并管理 HTTP 会话。
- `managements/wol_managements/wol.py` 负责轮询和全量同步，`device.py` 负责单台设备检测、授权领取和结果上报。
- `core/` 封装 Cloudflare 接口、Ping 和魔术包发送，`models/` 定义设备、轮次和检测结果类型。

## 工作流程

每轮先检查云端，再获取设备并发检测。最多 4 次 Ping，首次成功立即停止。检测异常记为 unknown。全量上报成功且领取有效授权后才广播，每次默认发送 3 个魔术包。所有任务和上报结束后等待 5 秒。不持久化任务，崩溃时尚未上报的发送结果可能丢失。

所有 Agent 云端接口复用 HTTPX 连接。HTTP_TIMEOUT 控制每次 HTTP 尝试的总超时，默认 10 秒。旧配置 HEALTH_TIMEOUT 请改为 HTTP_TIMEOUT。Tenacity 在请求异常、非 200 响应或 JSON 解析失败时固定等待 3 秒后重试，含首次共尝试最多 3 次，最后一次失败抛出原异常。连续超时合计约 36 秒。重试复用原请求数据，仅重试 HTTP 调用，不重复执行 UDP 发包。如果云端已确认领取但响应丢失，重复领取会被拒绝，Agent 跳过本次发送。

配置参数见 .env.example，时间单位为秒。调整 PING_TIMEOUT 时请同步留足 DEVICE_TIMEOUT。网络使用 host 模式和 NET_RAW，无入站端口。电脑需启用主板与网卡 WOL，允许来自 Agent 的 ICMP 回显。建议固定 DHCP 租约。先在电脑在线时确认页面显示在线，再关机测试唤醒。发包成功只代表本机 UDP 调用成功。

## 测试

在 Python 3.12 环境中运行以下命令，测试使用模拟检测，不发送真实广播。

```sh
python -m pip install -r requirements.txt
python -m unittest
```

