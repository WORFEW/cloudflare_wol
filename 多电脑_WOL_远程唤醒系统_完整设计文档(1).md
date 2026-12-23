# 多电脑远程 WOL 唤醒系统

## 完整程序设计与开发需求文档

-   **文档用途**：Cloudflare Worker 与 Python Docker Agent
    的统一开发依据
-   **文档状态**：已确认设计
-   **核心架构**：Cloudflare 云端决策 + 局域网 Python Agent 执行
-   **本地持久化**：不使用 SQLite，不保存本地业务状态

------------------------------------------------------------------------

# 1. 项目目标

构建一套支持多台 Windows 电脑的远程开机系统。

用户通过手机或 Web 管理端向 Cloudflare Worker
提交开机请求。运行在局域网设备上的 Python Docker Agent 主动连接
Cloudflare，周期性检测所有电脑的在线状态。

当目标电脑离线且存在有效开机请求时，Cloudflare 判断是否允许唤醒，并向
Agent 发放唯一 WOL 授权。Agent 收到有效授权后，在局域网内发送
Wake-on-LAN（WOL）魔术包。

系统需要具备：

1.  多台电脑并发 Ping 检测。
2.  每台电脑最多 Ping 4 次，成功一次立即停止剩余检测。
3.  每轮对全部设备进行周期性全量状态同步。
4.  只有存在有效开机请求且获得云端授权时才发送 WOL。
5.  WOL 授权由 Cloudflare 原子预留，授权时开始计算 120 秒冷却。
6.  成功熔断：Ping 成功后立即完成开机请求。
7.  失败熔断：最多发送 3 次 WOL，第三次发送后继续观察 120
    秒，仍未开机才判定失败。
8.  Cloudflare Worker 与 Durable Objects 健康检查。
9.  轮次、请求、授权均有唯一 ID，并支持幂等处理。
10. 单台电脑超时或异常不能影响其他电脑。
11. 一轮所有处理和上报完成后等待 5 秒，再开始下一轮。
12. Docker Agent 无状态运行，不使用 SQLite。

# 2. 设计原则与职责边界

## 2.1 Cloudflare 负责决策和业务状态

Cloudflare 是唯一业务状态来源，负责：

-   设备配置及设备列表。
-   设备在线状态。
-   用户开机请求。
-   开机请求状态机。
-   WOL 授权和授权记录。
-   120 秒冷却时间。
-   WOL 最大尝试次数。
-   成功熔断和失败熔断。
-   `round_seq` 轮次序号。
-   幂等记录和重复请求控制。

建议使用 Cloudflare Worker 提供 HTTP API，使用 Durable Objects
管理需要原子更新的设备任务状态。

## 2.2 Python Docker Agent 负责执行

Agent 只负责：

-   主动检查 Cloudflare 健康状态。
-   获取设备配置和轮次信息。
-   并发 Ping 所有电脑。
-   将全部设备检测结果全量同步到 Cloudflare。
-   接收并执行 Cloudflare 发放的 WOL 授权。
-   上报 WOL 本机发送结果。
-   管理本轮并发任务和 5 秒全局等待。

Agent 不负责：

-   决定是否存在有效开机请求。
-   自行计算 120 秒冷却时间。
-   自行决定 WOL 最大尝试次数。
-   自行完成成功或失败熔断。
-   在没有云端授权时发送 WOL。

## 2.3 本地无状态原则

-   不使用 SQLite。
-   不保存本地设备业务状态。
-   不保存本地冷却时间。
-   不保存本地 WOL 尝试次数。
-   不使用本地数据库恢复任务。
-   设备状态和任务状态以 Cloudflare 为准。

HTTP 请求在当前进程内可以进行有限重试，但不建立本地持久化任务队列。

------------------------------------------------------------------------

# 3. 整体架构

``` text
                 手机 / Web 管理端
                         |
                         | HTTPS
                         v
              Cloudflare Worker
              -------------------
              设备管理 API
              开机请求 API
              状态查询 API
              Agent API
                         |
                         v
               Durable Objects
              -------------------
              设备状态
              开机请求状态
              WOL 授权记录
              120 秒冷却
              最大尝试次数
              成功 / 失败熔断
              round_seq
                         ^
                         |
                 HTTPS 主动通信
                         |
                Python Docker Agent
              -----------------------
              Cloudflare 健康检查
              asyncio 并发调度
              Ping 检测
              周期性全量同步
              WOL 魔术包发送
              结果上报
                         |
                         | 局域网 UDP 广播
                         v
                 多台 Windows 电脑
```

## 3.1 组件职责表

  组件                  职责
  --------------------- ------------------------------------
  手机 / Web            提交开机请求、查看设备状态
  Cloudflare Worker     HTTP API、鉴权、请求路由、业务入口
  Durable Objects       设备任务状态、原子授权、冷却和熔断
  Python Docker Agent   Ping、全量同步、执行 WOL、上报结果
  Windows 网卡 / 主板   接收 WOL 魔术包并触发唤醒
  局域网                转发 UDP 广播包

## 3.2 通信原则

-   手机或 Web 通过 HTTPS 访问 Cloudflare。
-   Docker Agent 主动通过 HTTPS 访问 Cloudflare。
-   不要求家庭网络开放公网入站端口。
-   WOL 魔术包只在局域网内发送。
-   Docker Agent 使用 Host 网络模式。

------------------------------------------------------------------------

# 4. 核心配置参数

  参数                              默认值 管理位置
  ------------------------ --------------- ---------------
  每台电脑最大 Ping 次数              4 次 Agent
  Ping 成功提前结束                     是 Agent
  单次 Ping 等待时间                  1 秒 Agent，可配置
  同一设备 Ping 间隔              200 毫秒 Agent，可配置
  单设备处理超时                  独立设置 Agent
  最大并发设备数                        20 Agent，可配置
  全局轮询等待                        5 秒 Agent
  WOL 冷却时间                      120 秒 Cloudflare
  WOL 最大尝试次数                    3 次 Cloudflare
  第三次 WOL 后观察期               120 秒 Cloudflare
  每次授权发送魔术包数量         建议 3 个 Agent，可配置
  同次魔术包发送间隔         建议 200 毫秒 Agent，可配置
  WOL UDP 端口                      默认 9 设备配置
  本地数据库                        不使用 ---

以上 Ping 和 WOL
的执行参数可以通过环境变量或配置文件调整；业务状态和冷却规则由
Cloudflare 控制。

------------------------------------------------------------------------

# 5. 单轮全局调度逻辑

## 5.1 全局轮询原则

采用：

**一轮所有电脑处理完成、结果上报完成后，再等待 5 秒，才开始下一轮。**

不是每隔 5 秒无条件启动一个新任务，也不是每台电脑单独等待 5 秒。

计算方式：

``` text
下一轮开始时间 = 本轮全部处理及上报完成时间 + 5 秒
```

例如：

  时间           操作
  -------------- -------------------------------
  00:00          第一轮开始
  00:00～00:01   CF 健康检查、获取设备配置
  00:01～00:03   并发 Ping、全量同步、WOL 处理
  00:03          本轮处理及上报完成
  00:03～00:08   等待 5 秒
  00:08          第二轮开始

如果 Cloudflare 健康检查失败，该轮直接跳过，等待 5 秒后重新检查。

## 5.2 完整轮询流程

``` text
开始新一轮
    |
    v
检查 Cloudflare 健康状态
    |
    +---- 不可用
    |       |
    |       v
    |    跳过整轮
    |       |
    |       v
    |    等待 5 秒
    |       |
    |       +------> 下一轮
    |
    +---- 可用
            |
            v
       创建 round_id
            |
            v
       获取 round_seq 和设备配置
            |
            v
       asyncio 并发 Ping 所有电脑
            |
            v
       汇总全部设备状态
            |
            v
       周期性全量同步 Cloudflare
            |
            v
       Cloudflare 更新状态并判断开机任务
            |
            v
       返回本轮允许执行的 WOL 授权
            |
            v
       Agent 并发执行获准的 WOL
            |
            v
       上报 WOL 执行结果
            |
            v
       等待所有任务和上报完成
            |
            v
       等待 5 秒
            |
            v
       开始下一轮
```

## 5.3 不允许轮次重叠

-   同一个 Agent 同一时刻只允许执行一轮。
-   上一轮未结束，不得启动下一轮。
-   某台电脑异常不能无限阻塞整轮，必须有独立超时。
-   整轮结束后统一等待 5 秒。

------------------------------------------------------------------------

# 6. Cloudflare 健康检查

## 6.1 检查时机

每轮开始时，必须首先检查 Cloudflare 是否可用。

只有健康检查通过，才允许获取设备配置和执行本轮 Ping。

## 6.2 健康检查接口

建议：

``` http
GET /api/agent/health
```

成功响应示例：

``` json
{
  "status": "ok",
  "worker": "ok",
  "durable_objects": "ok",
  "ready": true,
  "timestamp": 1798000000
}
```

健康检查必须验证：

1.  Worker API 能正常处理请求。
2.  Durable Objects 核心状态服务可以访问。
3.  Agent 本轮依赖的核心状态服务处于可用状态。

不能只访问 Cloudflare 官网，也不能只确认 Worker 边缘路由返回 HTTP 200。

建议健康检查通过一次轻量、只读的 Durable Object readiness 操作完成。

## 6.3 健康检查判定

  检查结果                   判定     Agent 行为
  -------------------------- -------- ------------
  HTTP 200 且 `ready=true`   正常     继续本轮
  Worker 连接失败            不可用   跳过本轮
  DNS / TLS 错误             不可用   跳过本轮
  请求超时                   不可用   跳过本轮
  HTTP 5xx                   不可用   跳过本轮
  Durable Objects 不可用     不可用   跳过本轮
  响应格式异常               不可用   跳过本轮

建议健康检查超时为 3 秒，可配置。

## 6.4 Cloudflare 不可用时

直接跳过当前整轮：

-   不获取设备配置。
-   不执行 Ping。
-   不执行设备状态全量同步。
-   不申请 WOL 授权。
-   不发送新的 WOL。
-   等待 5 秒后重新执行健康检查。

## 6.5 Cloudflare 在轮询中途发生故障

健康检查通过不代表后续所有请求一定成功。

中途出现 Cloudflare 请求失败时：

-   全量同步没有成功确认：不得认为状态已同步。
-   没有收到有效 WOL 授权：不得发送 WOL。
-   已经收到有效授权的 WOL，可以按该授权执行。
-   WOL 结果上报失败时，不得认为云端已经记录。
-   停止后续依赖云端决策的操作。
-   记录错误日志，结束本轮并等待 5 秒后重新检查。

Agent 不得在 Cloudflare 不可用时自行决定是否发送 WOL。

------------------------------------------------------------------------

# 7. 轮次管理：round_id 与 round_seq

## 7.1 唯一标识

  字段           用途                   生成方
  -------------- ---------------------- -----------------
  `agent_id`     标识 Docker Agent      配置 / 云端登记
  `round_id`     标识一次轮询           Agent 生成 UUID
  `round_seq`    标识轮次先后顺序       Cloudflare 分配
  `request_id`   标识一次用户开机请求   Cloudflare
  `grant_id`     标识一次 WOL 授权      Cloudflare

## 7.2 round_seq 规则

`round_seq` 必须由 Cloudflare 为对应 Agent 单调递增分配。

建议轮次开始接口：

``` http
POST /api/agent/round/start
```

请求示例：

``` json
{
  "agent_id": "agent-001",
  "round_id": "uuid-round-001"
}
```

响应示例：

``` json
{
  "agent_id": "agent-001",
  "round_id": "uuid-round-001",
  "round_seq": 1024,
  "config_version": 12,
  "devices": []
}
```

要求：

-   同一个 `round_id` 重试调用，必须返回原来的
    `round_seq`，不能重复分配。
-   新的 `round_id` 才分配新的递增序号。
-   `round_seq` 由 Cloudflare 负责维护。
-   全量同步必须同时携带 `round_id` 和 `round_seq`。
-   Worker 不允许旧轮次覆盖新轮次。
-   允许因失败或跳过而出现序号间隔，不要求序号连续提交。

## 7.3 防止旧轮次覆盖

假设：

``` text
round_seq = 1024：较早轮次
round_seq = 1025：较新轮次
```

如果 1025 已经提交成功，随后 1024 的请求才到达：

``` text
Worker 当前最新序号：1025
收到的轮次序号：1024

结果：拒绝旧轮次更新
```

同一个 `round_id`
的重试属于幂等重试，应返回原处理结果，而不是再次产生业务副作用。

## 7.4 设备配置版本

`round/start` 同时返回 `config_version`。

Agent 本轮必须使用该版本对应的完整设备列表执行检测和全量同步。

Worker
校验全量同步中的设备集合与该版本的设备集合一致，防止设备配置更新期间出现漏报。

------------------------------------------------------------------------

# 8. 多电脑并发 Ping 检测

## 8.1 并发模型

使用 Python `asyncio`，每台电脑独立执行检测任务。

建议：

``` python
MAX_CONCURRENCY = 20
PING_COUNT = 4
PING_TIMEOUT = 1
PING_INTERVAL = 0.2
```

使用 `asyncio.Semaphore`
限制最大并发设备数，避免设备数量增加后同时创建过多子进程。

## 8.2 每台电脑 Ping 规则

每台电脑最多 Ping 4 次。

**一旦任意一次 Ping 成功，立即停止该设备剩余 Ping，判定为 `online`。**

示例：

``` text
电脑 A：

第 1 次：无响应
第 2 次：成功
第 3 次：不再执行
第 4 次：不再执行

最终状态：online
```

如果 4 次均正常执行但没有响应，则为 `offline`。

## 8.3 Ping 结果区分

  情况                         状态        说明
  ---------------------------- ----------- -----------------------
  任意一次成功                 `online`    立即停止剩余 Ping
  4 次均正常执行但无响应       `offline`   可以进入云端 WOL 判断
  Ping 程序无法启动            `unknown`   检测程序异常
  Ping 子进程卡死或执行超时    `unknown`   不能当成目标关机
  参数错误或本地执行环境异常   `unknown`   记录错误原因

必须区分：

-   **目标无响应**：Ping 正常执行，但没有收到目标回复。
-   **检测程序异常**：Ping 命令本身不能正常完成。

只有前者连续 4 次发生，才可以判定 `offline`。

## 8.4 单设备超时

每台电脑设置独立超时：

-   单次 Ping 有响应等待上限。
-   单台设备整个 Ping 流程有最大执行时间。
-   子进程超时后应终止并回收子进程。
-   一台设备超时不得阻塞其他设备。

## 8.5 异常隔离

推荐：

``` python
results = await asyncio.gather(
    *(process_device(device) for device in devices),
    return_exceptions=True,
)
```

要求：

-   单台设备异常不影响其他设备。
-   异常设备也必须生成结果。
-   异常设备上报为 `unknown`。
-   不能因为一台电脑报错而丢弃整轮其他电脑的结果。

------------------------------------------------------------------------

# 9. 设备状态周期性全量同步

## 9.1 同步方式

采用 **周期性全量同步（Full Sync）**，不采用只上报变化设备的增量同步。

每轮所有设备检测完成后，Agent 将本轮负责的全部设备一次性提交给
Cloudflare。

即使某台电脑连续多轮状态不变，也必须每轮上报。

## 9.2 设备状态

  内部状态    含义                           前端建议显示
  ----------- ------------------------------ --------------
  `online`    Ping 至少成功一次              已开机
  `offline`   4 次 Ping 均正常执行且无响应   已关机
  `unknown`   Ping 程序异常或检测超时        检测异常

设备状态与开机请求状态必须分开存储。

例如：

``` text
设备状态：offline
开机请求：waking
前端显示：正在唤醒
```

## 9.3 全量同步请求

建议：

``` http
POST /api/agent/round/sync
```

请求示例：

``` json
{
  "agent_id": "agent-001",
  "round_id": "uuid-round-001",
  "round_seq": 1024,
  "config_version": 12,
  "devices": [
    {
      "device_id": "pc-001",
      "status": "online",
      "ping_attempts": 2,
      "ping_success": true
    },
    {
      "device_id": "pc-002",
      "status": "offline",
      "ping_attempts": 4,
      "ping_success": false
    },
    {
      "device_id": "pc-003",
      "status": "unknown",
      "ping_attempts": 2,
      "ping_success": null,
      "error": "ping_process_timeout"
    }
  ]
}
```

## 9.4 Worker 全量同步处理

Worker 必须：

1.  校验 Agent 身份。
2.  校验 `round_id`、`round_seq` 和 `config_version`。
3.  校验设备集合是否完整。
4.  校验是否为重复轮次或过期轮次。
5.  原子更新本轮设备状态。
6.  根据设备状态处理开机请求。
7.  为符合条件的离线设备预留 WOL 授权。
8.  返回本轮处理结果和授权列表。

只有完整且有效的全量同步才算成功。

不完整批次、旧轮次、错误设备集合不得覆盖当前设备状态。

## 9.5 全量同步的幂等规则

-   同一 `round_id`、相同内容重复提交：返回之前的处理结果。
-   同一 `round_id`、内容不同：拒绝，返回冲突错误。
-   旧 `round_seq`：拒绝覆盖。
-   新 `round_seq`：校验完整后更新。

如果同步请求已经被 Worker 成功处理，但 Agent 没有收到响应，Agent
使用相同 `round_id`、`round_seq` 和相同请求内容重试。

Worker 必须返回之前的处理结果，包括原有 `grant_id`，不能重复创建 WOL
授权。

------------------------------------------------------------------------

# 10. Cloudflare 开机请求与 WOL 授权

## 10.1 触发条件

只有同时满足以下条件，Cloudflare 才能授权 WOL：

1.  设备本轮状态为 `offline`。
2.  存在有效开机请求。
3.  开机请求没有完成、取消或失败。
4.  120 秒冷却已经结束。
5.  WOL 尝试次数没有达到最大次数。
6.  当前没有冲突的有效授权。

`unknown` 不允许触发 WOL。

## 10.2 云端建议维护的数据

  字段                        含义
  --------------------------- -------------------------------
  `device_id`                 设备唯一 ID
  `status`                    最新设备状态
  `wake_requested`            是否有有效开机请求
  `request_id`                当前开机请求 ID
  `wake_status`               开机请求状态
  `wol_attempts`              已预留的 WOL 尝试次数
  `max_wol_attempts`          最大次数，默认 3
  `last_grant_time`           最近一次授权预留时间
  `next_wol_time`             下次允许授权时间
  `final_observation_until`   最后一次 WOL 的观察期截止时间
  `last_grant_id`             最近一次授权 ID

时间全部使用 Cloudflare 服务端时间。

## 10.3 原子授权

WOL 授权必须由 Cloudflare 原子完成。

处理顺序：

1.  检查开机请求是否有效。
2.  检查设备是否离线。
3.  检查当前是否存在有效授权。
4.  检查 120 秒冷却。
5.  检查最大尝试次数。
6.  创建唯一 `grant_id`。
7.  将 WOL 尝试次数加一。
8.  记录授权预留时间。
9.  设置下一次允许授权时间。
10. 返回授权给 Agent。

建议使用 Durable Objects
的事务或等效原子状态更新，防止并发请求重复授权。

## 10.4 120 秒从授权预留时间开始计算

**冷却时间从 Cloudflare 成功原子预留并发放 WOL 授权时开始，而不是从
Agent 上报发送成功时开始。**

例如：

``` text
00:00 Cloudflare 预留第一次 WOL 授权
00:00 开始 120 秒冷却
00:00 Agent 收到授权并发送魔术包
02:00 冷却结束，可以检查是否允许第二次授权
```

Agent 不维护、不计算、不持久化 120 秒冷却时间。

## 10.5 授权计数规则

本设计以 Cloudflare 成功预留并发放授权作为一次 WOL 尝试的计数点。

因此：

-   授权成功：`wol_attempts + 1`。
-   Agent 实际发送成功或失败：只记录执行结果，不重复增加尝试次数。
-   授权发放后 Agent 崩溃或没有发送：该次预留仍计入尝试次数。

这是无本地持久化方案的明确取舍，可避免因发送结果丢失而无限重复领取授权。

------------------------------------------------------------------------

# 11. WOL 魔术包发送

## 11.1 魔术包格式

``` text
6 Bytes：FF FF FF FF FF FF
96 Bytes：目标 MAC 地址重复 16 次

总长度：102 Bytes
```

## 11.2 发送参数

  参数                 建议值
  -------------------- ----------------
  协议                 UDP
  广播地址             每台电脑配置
  端口                 默认 9，可配置
  每次授权内发送数量   3 个
  魔术包间隔           200 毫秒

UDP 9 是常用端口，不是唯一可用端口。

## 11.3 Python 发送示例

``` python
import socket


def wake_on_lan(
    mac: str,
    broadcast: str = "192.168.31.255",
    port: int = 9,
):
    mac = mac.replace(":", "").replace("-", "")

    if len(mac) != 12:
        raise ValueError("Invalid MAC address")

    packet = b"\xff" * 6 + bytes.fromhex(mac) * 16

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        return sock.sendto(packet, (broadcast, port))
```

注意：

-   MAC 地址必须是目标电脑用于 WOL 的网卡 MAC。
-   广播地址必须与 Docker 宿主机所在局域网匹配。
-   `sendto()` 成功只代表操作系统接受了 UDP 发送请求。
-   不代表目标电脑已经收到魔术包或已经开机。
-   是否真正开机，以后续 Ping 检测为准。

## 11.4 授权执行规则

Agent 只能执行 Cloudflare 返回的有效授权：

-   每个 `grant_id` 最多执行一次授权对应的发送流程。
-   不得自行创建授权。
-   不得重复执行已经处理过的授权。
-   请求已完成、取消或失效的旧授权不能继续执行。
-   WOL 结果必须携带原来的 `grant_id`。

------------------------------------------------------------------------

# 12. 成功熔断与失败熔断

两种熔断均由 Cloudflare 管理。

## 12.1 成功熔断

触发条件：

**任意一轮 Ping 检测中，4 次以内至少有一次成功。**

处理：

1.  设备状态更新为 `online`。
2.  当前有效开机请求更新为 `completed`。
3.  停止该请求后续 WOL 授权。
4.  取消或使尚未执行的旧授权失效。
5.  后续轮询继续检测设备状态，但不再为该请求发送 WOL。

如果设备在最后一次 WOL 后的观察期内启动，也必须立即成功熔断。

## 12.2 失败熔断

最大 WOL 尝试次数默认为 3 次，由 Cloudflare 配置。

**第三次 WOL 发送后，不立即判定失败，必须继续观察 120 秒。**

### 时间轴

  时间           操作
  -------------- ----------------------------------------
  00:00          第一次授权并发送 WOL，开始 120 秒冷却
  02:00          仍离线且请求有效，第二次授权并发送 WOL
  04:00          仍离线且请求有效，第三次授权并发送 WOL
  04:00～06:00   最终观察期，继续按正常轮询周期 Ping
  06:00          仍然离线，触发失败熔断

### 最终判断

-   最终观察期内 Ping 成功：成功熔断，标记 `completed`。
-   最终观察期结束，最新有效检测仍为 `offline`：失败熔断，标记
    `failed`。
-   最终观察期结束时检测为
    `unknown`：不能直接判定失败，应等待下一次有效检测。
-   失败熔断后停止自动唤醒，等待用户重新提交开机请求。

### 失败熔断状态

``` text
wake_status = failed
```

前端显示：

``` text
唤醒失败
```

失败请求不能自动重新获得 WOL 授权。

------------------------------------------------------------------------

# 13. 设备状态与开机请求状态分离

必须使用两个独立状态维度。

## 13.1 设备状态

  内部值      含义
  ----------- --------------------
  `online`    Ping 已确认在线
  `offline`   Ping 已确认离线
  `unknown`   检测异常，无法确认

## 13.2 开机请求状态

  内部值        含义
  ------------- ----------------------------
  `pending`     用户已提交，等待处理
  `waking`      正在执行唤醒流程
  `completed`   Ping 已确认电脑开机
  `failed`      达到最大尝试次数，失败熔断
  `cancelled`   用户取消请求

## 13.3 组合示例

  设备状态    请求状态         前端显示建议
  ----------- ---------------- --------------
  `online`    `completed`      已开机
  `offline`   无请求           已关机
  `offline`   `pending`        等待唤醒
  `offline`   `waking`         正在唤醒
  `offline`   `failed`         唤醒失败
  `unknown`   任意未完成状态   检测异常

设备状态不能因为有开机请求就直接改成 `online`。

只有 Ping 成功才能确认已开机。

------------------------------------------------------------------------

# 14. API 接口设计

以下为建议的接口路径和职责，具体响应字段在编码时统一定义。

## 14.1 接口清单

  ------------------------------------------------------------------------------------
  接口                       方法                    用途
  -------------------------- ----------------------- ---------------------------------
  `/api/agent/health`        GET                     检查 Worker 和 Durable Objects
                                                     是否就绪

  `/api/agent/round/start`   POST                    创建轮次，获取
                                                     `round_seq`、配置版本和设备列表

  `/api/agent/round/sync`    POST                    全量提交设备状态并获取 WOL 授权

  `/api/agent/wol-report`    POST                    上报 WOL 本机发送结果

  `/api/pc/wake`             POST                    用户提交开机请求

  `/api/pc/status`           GET                     查询设备和开机请求状态

  `/api/pc/wake/cancel`      POST                    用户取消开机请求
  ------------------------------------------------------------------------------------

## 14.2 健康检查响应

``` json
{
  "status": "ok",
  "worker": "ok",
  "durable_objects": "ok",
  "ready": true
}
```

## 14.3 轮次开始响应

``` json
{
  "agent_id": "agent-001",
  "round_id": "uuid-round-001",
  "round_seq": 1024,
  "config_version": 12,
  "devices": [
    {
      "device_id": "pc-001",
      "name": "办公电脑",
      "ip": "192.168.31.200",
      "mac": "AA:BB:CC:DD:EE:01",
      "broadcast": "192.168.31.255",
      "port": 9
    },
    {
      "device_id": "pc-002",
      "name": "游戏电脑",
      "ip": "192.168.31.201",
      "mac": "AA:BB:CC:DD:EE:02",
      "broadcast": "192.168.31.255",
      "port": 9
    }
  ]
}
```

## 14.4 全量同步响应示例

``` json
{
  "agent_id": "agent-001",
  "round_id": "uuid-round-001",
  "round_seq": 1024,
  "accepted": true,
  "devices": [
    {
      "device_id": "pc-001",
      "status": "online",
      "wake_status": "completed",
      "action": "none"
    },
    {
      "device_id": "pc-002",
      "status": "offline",
      "wake_status": "waking",
      "action": "send_wol",
      "request_id": "req-002",
      "grant_id": "grant-002",
      "broadcast": "192.168.31.255",
      "mac": "AA:BB:CC:DD:EE:02",
      "port": 9
    }
  ]
}
```

以上是响应结构示意。只有 Worker 实际返回有效授权的设备才能执行 WOL。

## 14.5 WOL 结果上报示例

``` json
{
  "agent_id": "agent-001",
  "round_id": "uuid-round-001",
  "device_id": "pc-002",
  "request_id": "req-002",
  "grant_id": "grant-002",
  "wol_send_success": true,
  "error": null
}
```

`wol_send_success` 只表示本机 UDP 发送调用是否成功，不代表电脑已开机。

## 14.6 幂等要求

-   相同 `round_id` 和相同请求内容重复提交，返回原处理结果。
-   相同 `round_id` 但内容不同，返回冲突。
-   相同 `request_id` 不重复创建开机请求。
-   相同 `grant_id` 的结果重复上报，不重复增加尝试次数。
-   旧 `round_seq` 不得覆盖新状态。
-   同一设备同一请求不能并发获得重复有效授权。

------------------------------------------------------------------------

# 15. Cloudflare Durable Objects 状态管理建议

## 15.1 为什么需要 Durable Objects

本系统存在以下需要原子处理的操作：

-   同一设备可能被多次请求唤醒。
-   同一轮全量同步可能因网络重试重复提交。
-   同一设备不能同时获得重复 WOL 授权。
-   120 秒冷却和最大尝试次数需要统一判断。
-   Ping 成功后需要终止当前开机请求。
-   第三次 WOL 后需要维护最终观察期。

建议使用 Durable Objects 处理同一设备或同一 Agent 的状态变更。

## 15.2 建议保存的云端数据

### Agent 维度

  字段                         含义
  ---------------------------- ------------------------
  `agent_id`                   Agent ID
  `last_issued_round_seq`      最近分配的轮次序号
  `last_committed_round_seq`   最近成功提交的轮次序号
  `config_version`             设备配置版本

### 设备维度

  字段                    含义
  ----------------------- ----------------------
  `device_id`             设备 ID
  `status`                最新设备状态
  `last_seen_round_seq`   最近一次有效检测轮次
  `last_ping_time`        最近检测时间

### 开机请求维度

  字段                        含义
  --------------------------- --------------------
  `request_id`                开机请求 ID
  `device_id`                 目标设备
  `wake_status`               请求状态
  `wol_attempts`              已预留授权次数
  `max_wol_attempts`          最大次数
  `last_grant_time`           最近授权时间
  `next_wol_time`             下次允许授权时间
  `final_observation_until`   最终观察期截止时间

### WOL 授权维度

  字段            含义
  --------------- --------------------
  `grant_id`      授权 ID
  `request_id`    所属请求
  `device_id`     目标设备
  `issued_at`     授权时间
  `status`        授权执行状态
  `reported_at`   Agent 结果上报时间

## 15.3 原子状态更新

同一设备的授权、冷却和熔断必须在一个原子状态操作中完成。

不能采用：

``` text
先查询是否冷却结束
    |
    v
再单独更新尝试次数
    |
    v
最后创建授权
```

因为多个并发请求可能同时通过冷却检查。

应当在同一 Durable Object 状态操作或事务中完成检查和预留。

------------------------------------------------------------------------

# 16. Python Docker Agent 程序结构

建议目录：

``` text
wol-agent/
├── main.py
├── config.py
├── services/
│   ├── cloudflare.py
│   ├── ping.py
│   └── wol.py
├── core/
│   ├── scheduler.py
│   ├── device_manager.py
│   └── round_manager.py
├── models/
│   ├── device.py
│   ├── round.py
│   └── result.py
├── Dockerfile
├── docker-compose.yml
└── requirements.txt
```

## 16.1 模块职责

  模块                  职责
  --------------------- ----------------------------------------------
  `main.py`             程序入口
  `config.py`           环境变量和参数
  `cloudflare.py`       健康检查、获取配置、全量同步、授权和结果上报
  `ping.py`             单设备最多 Ping 4 次，成功提前结束
  `wol.py`              生成并发送魔术包
  `scheduler.py`        全局轮询和 5 秒等待
  `device_manager.py`   单设备检测和结果处理
  `round_manager.py`    `round_id`、`round_seq` 和轮次生命周期

## 16.2 主循环伪代码

``` python
import asyncio

POLL_INTERVAL = 5


async def main_loop():
    while True:
        try:
            # 1. 每轮开始先检查 Cloudflare
            health = await check_cloudflare_health(timeout=3)

            if not health.ready:
                await asyncio.sleep(POLL_INTERVAL)
                continue

            # 2. 创建轮次并获取云端分配的 round_seq 和设备配置
            round_info = await start_round()

            round_id = round_info.round_id
            round_seq = round_info.round_seq
            devices = round_info.devices

            # 3. 并发 Ping 所有电脑
            results = await asyncio.gather(
                *[
                    process_ping(device)
                    for device in devices
                ],
                return_exceptions=True,
            )

            # 4. 规范化结果，确保所有设备都有一条状态
            full_status = normalize_results(devices, results)

            # 5. 周期性全量同步
            commands = await sync_full_status(
                round_id=round_id,
                round_seq=round_seq,
                devices=full_status,
            )

            # 6. 只执行 Cloudflare 返回的有效 WOL 授权
            await execute_and_report_wol(
                commands=commands,
                round_id=round_id,
            )

        except CloudflareUnavailable:
            # CF 中途不可用：不执行没有云端授权的操作
            log_cloudflare_error()

        except Exception:
            # 未预期异常不能让主循环退出
            log_unexpected_error()

        # 7. 本轮结束后统一等待 5 秒
        await asyncio.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    asyncio.run(main_loop())
```

这是主循环结构示意。实际实现必须保证：

-   `start_round` 失败时不执行 Ping。
-   全量同步失败时不执行新 WOL。
-   只有成功收到有效授权才执行 WOL。
-   某台电脑异常时仍然生成 `unknown` 结果。
-   WOL 结果上报失败时使用原 `grant_id` 在当前进程内有限重试。
-   所有子任务都结束或超时后才结束本轮。

## 16.3 单设备 Ping 伪代码

``` python
async def ping_device(device):
    for attempt in range(1, 5):
        result = await ping_once(
            device.ip,
            timeout=1,
        )

        if result.success:
            return {
                "device_id": device.device_id,
                "status": "online",
                "ping_attempts": attempt,
                "ping_success": True,
            }

        if result.execution_error:
            return {
                "device_id": device.device_id,
                "status": "unknown",
                "ping_attempts": attempt,
                "ping_success": None,
                "error": result.error,
            }

        if attempt < 4:
            await asyncio.sleep(0.2)

    return {
        "device_id": device.device_id,
        "status": "offline",
        "ping_attempts": 4,
        "ping_success": False,
    }
```

这里的 `ping_once` 必须区分目标无响应和 Ping 子进程执行异常。

------------------------------------------------------------------------

# 17. Docker 部署建议

建议使用 Host 网络模式：

``` yaml
services:
  wol-agent:
    build: .
    container_name: wol-agent
    restart: unless-stopped

    network_mode: host

    cap_add:
      - NET_RAW

    environment:
      WORKER_URL: "https://你的域名"
      AGENT_TOKEN: "替换为独立 Agent Token"

      POLL_INTERVAL: "5"
      PING_COUNT: "4"
      PING_TIMEOUT: "1"
      PING_INTERVAL: "0.2"
      MAX_CONCURRENCY: "20"
```

说明：

-   `network_mode: host` 便于使用宿主机所在局域网发送广播。
-   `NET_RAW` 是否需要取决于 Ping 实现；使用原始套接字方式时添加。
-   不需要 `privileged: true`。
-   不需要开放公网入站端口。
-   不需要 SQLite。
-   不需要本地业务数据卷。
-   Agent 主动通过 HTTPS 访问 Cloudflare。

------------------------------------------------------------------------

# 18. 异常处理与边界

  异常                  处理
  --------------------- ----------------------------------
  CF 健康检查失败       跳过整轮，5 秒后重试
  CF 在轮次中途不可用   停止没有授权的后续操作
  获取设备配置失败      不执行 Ping，结束本轮
  单台 Ping 无响应      继续剩余 Ping
  单台 Ping 程序异常    标记 `unknown`
  单台设备超时          结束该设备任务，其他设备继续
  某台设备任务抛异常    捕获异常并生成 `unknown` 结果
  全量同步失败          不执行新 WOL
  没有有效 WOL 授权     不发送魔术包
  WOL Socket 发送异常   记录本机发送失败并上报
  WOL 结果上报失败      使用相同 `grant_id` 有限重试
  Docker 重启           重新检查 CF 并从云端获取最新状态
  重复轮次请求          根据 `round_id` 幂等返回
  旧轮次迟到            根据 `round_seq` 拒绝覆盖
  重复开机请求          根据 `request_id` 去重
  重复 WOL 结果         根据 `grant_id` 幂等处理

## 18.1 无本地持久化的明确边界

Agent 不使用 SQLite，也不建立本地持久化队列。

因此，如果 Docker 在 WOL
已经发送、但结果尚未上报时突然退出，该条执行结果可能丢失。

本方案不承诺每一条 WOL
执行事件都能在进程崩溃后恢复。云端预留的授权记录和 120
秒冷却可以防止立即重复授权；下一轮全量 Ping
同步可以重新确认实际设备状态。

这是当前无本地持久化设计的明确取舍。

------------------------------------------------------------------------

# 19. 安全要求

1.  Agent 使用独立 Token 访问 Worker。
2.  Token 不得写入公开代码仓库。
3.  Worker 校验 Agent 身份和设备归属。
4.  手机端开机请求需要身份验证和频率限制。
5.  不在前端暴露 Agent Token。
6.  不开放家庭网络公网入站端口。
7.  WOL 魔术包只在可信局域网发送。
8.  Worker 对 `round_id`、`request_id`、`grant_id` 做幂等检查。
9.  同一设备的 WOL 授权必须原子控制。
10. 旧授权不能绕过成功熔断或失败熔断继续执行。

------------------------------------------------------------------------

# 20. 开发与验收测试清单

## 20.1 Cloudflare 测试

-   [ ] Worker 健康时返回 `ready=true`。
-   [ ] Durable Objects 不可用时健康检查失败。
-   [ ] Agent 能获取设备配置和 `round_seq`。
-   [ ] 相同 `round_id` 重试返回相同轮次结果。
-   [ ] 旧 `round_seq` 不能覆盖新状态。
-   [ ] 全量同步缺少设备时被拒绝。
-   [ ] 相同开机请求不会重复创建任务。
-   [ ] 同一设备不会重复获得冲突授权。
-   [ ] WOL 授权成功时开始 120 秒冷却。
-   [ ] 达到第三次授权后进入 120 秒最终观察期。
-   [ ] 观察期结束且设备离线才失败熔断。
-   [ ] Ping 成功后成功熔断优先于失败熔断。
-   [ ] 重复 `grant_id` 上报不会重复计数。

## 20.2 Python Agent 测试

-   [ ] 多台电脑可以并发 Ping。
-   [ ] Ping 成功后立即停止剩余检测。
-   [ ] 4 次无响应判定为 `offline`。
-   [ ] Ping 程序异常判定为 `unknown`。
-   [ ] 单台设备超时不会阻塞其他设备。
-   [ ] 异常设备也进入全量同步。
-   [ ] 每轮上报全部设备。
-   [ ] 没有授权时不会发送 WOL。
-   [ ] 获得授权后能发送正确的魔术包。
-   [ ] WOL 发送结果携带正确的 `grant_id`。
-   [ ] CF 不可用时跳过整轮。
-   [ ] 上一轮未结束时不会启动下一轮。
-   [ ] 整轮结束后等待 5 秒。

## 20.3 联调场景

  场景                    预期结果
  ----------------------- ----------------------------
  电脑本来就开机          Ping 成功，不发送 WOL
  电脑关机且没有请求      不发送 WOL
  电脑关机且有请求        获得授权后发送 WOL
  WOL 后电脑启动          下一轮 Ping 成功，成功熔断
  第一次 WOL 后仍关机     冷却结束后允许第二次
  第三次 WOL 后启动       观察期内成功熔断
  第三次 WOL 后一直关机   观察期结束后失败熔断
  CF 服务不可用           跳过整轮
  一台电脑检测异常        其他电脑正常处理
  旧轮次晚到              Worker 拒绝旧状态覆盖
  重复上报同一授权        Worker 幂等处理

------------------------------------------------------------------------

# 21. 最终确认的系统规则

以下是本项目最终采用的规则：

1.  **Cloudflare 是唯一业务状态来源。**
    设备配置、设备状态、开机请求、冷却、尝试次数和熔断状态全部由云端管理。
2.  **Python Docker Agent 无状态运行。** 不使用
    SQLite，不持久化本地业务状态。
3.  **每轮首先检查 CF。** Worker 和 Durable Objects
    均就绪才允许进入本轮。
4.  **多电脑并发 Ping。** 每台电脑最多 Ping 4 次，成功一次立即停止剩余
    Ping。
5.  **状态分为三种。**
    `online`、`offline`、`unknown`；检测程序异常不能误判为关机。
6.  **设备状态周期性全量同步。** 每轮提交全部设备，不只提交变化设备。
7.  **只有有效开机请求和云端授权同时满足时才发送 WOL。**
8.  **WOL 授权原子预留。** Cloudflare 成功预留授权时立即开始 120
    秒冷却。
9.  **最大 WOL 尝试次数为 3 次。** 默认值由 Cloudflare 管理。
10. **第三次 WOL 后增加 120 秒最终观察期。** 期间继续
    Ping，观察期结束仍确认离线才失败熔断。
11. **成功熔断优先。** Ping 成功后立即完成开机请求，停止后续 WOL。
12. **失败熔断后停止自动重试。** 等待用户重新提交开机请求。
13. **唯一 ID 与幂等。** 使用
    `agent_id`、`round_id`、`round_seq`、`request_id`、`grant_id`。
14. **单设备异常隔离。**
    一台电脑失败不影响其他电脑，异常设备仍需进入全量同步。
15. **整轮完成后等待 5 秒。** 不允许轮次重叠。
16. **不开放公网入站端口。** Agent 主动通过 HTTPS 连接 Cloudflare。

## 全局轮询公式

``` text
下一轮开始时间
    =
本轮所有设备处理及结果上报完成时间
    +
5 秒
```

## 最终架构总结

``` text
Cloudflare：负责状态、任务、授权、冷却和熔断
Python Docker：负责检测、并发、执行和上报
Windows 电脑：接收 WOL 魔术包并启动

每轮：
CF 健康检查
    -> 获取轮次和设备配置
    -> 并发 Ping
    -> 全量同步
    -> 获取云端 WOL 授权
    -> 并发发送 WOL
    -> 上报结果
    -> 等待 5 秒
    -> 下一轮
```

**本文件作为 Cloudflare Worker 和 Python Docker Agent
后续开发、联调及验收的统一设计依据。**
