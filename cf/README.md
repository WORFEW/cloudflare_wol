# 远程开机控制台

在 cf 目录中用 Node.js 和 Wrangler 部署。先确认 wrangler.toml 中的项目名属于本项目，避免覆盖同名服务。首次部署时尚未设置 TOKEN，业务接口会拒绝访问。

```sh
npm ci
npx wrangler login
npm run deploy
npx wrangler secret put TOKEN
```

按提示输入随机长密钥，建议使用 32 字节随机值的十六进制表示。将相同的值填入 Agent 的 Compose 配置中 environment 下的 TOKEN，勿提交密钥。手机登录后，密钥保存到当前标签页的 sessionStorage，刷新时自动验证。关闭标签页后新开页面需重新输入。浏览器恢复之前的标签页时可能同时恢复会话，共用设备上请主动退出登录。退出或收到 401 时清除密钥。所有持有者都有设备管理和 Agent 上报权限。轮换密钥时同步更新 Agent 并重建容器。

登录后添加电脑，填写用于 WOL 的网卡 MAC、固定局域网 IPv4 和广播地址。页面按 /24 推算广播地址，其他网段请自行更正。Agent 每轮获取启用设备。修改配置时进行中的旧配置同步会被拒绝，下一轮自动恢复。页面每 5 秒刷新，30 秒未同步标为过期。操作记录保留最近 100 条。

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
| POST /api/pc/wake/cancel | device_id、request_id |
| GET /api/agent/health | 检查 Worker 和 Durable Object |
| POST /api/agent/round/start | agent_id 固定为 agent-001，round_id 使用 UUID |
| POST /api/agent/round/sync | 轮次、配置版本和所有启用设备的检测结果 |
| POST /api/agent/claim | agent_id、round_id、device_id、request_id、grant_id |
| POST /api/agent/wol-report | 同领取字段，另传 wol_send_success 和 error |

单个 Durable Object 使用同步事务。轮次重试记录保留约 1 小时，请求及授权约 24 小时，在新轮次开始时清理。每分钟允许创建 20 个新开机任务。一次授权仅能在 30 秒内领取一次，领取响应丢失时跳过本次发送。取消不能撤回已领取并开始执行的发包操作。授权时即计次并开始 120 秒冷却，第三次后再观察 120 秒，检测异常继续等待，确认离线才失败。

本地开发可在 cf/.dev.vars 中填写 TOKEN 后执行 npm run dev。运行 npm test 测试状态机。在 Python 环境装好 ../wol_agent/requirements.txt 后，运行 node integration.mjs 联调临时本地 Worker 与 Agent，模拟 Ping 和 UDP 发送。

