# Windows 上的小双直播工作站

> 本页适用于 C# 工作站开发包。请先核对[服务端版本及模式](AUTONOMY.md)。使用 `Xiaoshuang-Night.exe` 时按[夜航单场说明](harbor_app/README.md)操作。

从完整包解压目录启动。整个目录可以移动。下文假设目录为 `$HOME\Xiaoshuang-Availability-Win64`。如果用增量包更新了上一版，仍在旧目录启动。安装过 Blue-Helium 的话，请把本包单独解压。

| 路径 | 用途 |
| --- | --- |
| `Start-Xiaoshuang.ps1` | 在本机启动一次录制待机，保持窗口打开 |
| `win-x64\Rehearsal.exe` | 工作站。连服务器、检测本机状态、通过 OBS WebSocket 控制场景和输出 |
| `renderer\stage\studio.py` | 收到场次后，工作站用本机 Python 启动的舞台，负责 Blue V3 独立渲染、音频和互动 |
| `Ready\` | 随包模型。无需打开 VTube Studio |
| `obs-layouts.json` | 逻辑布局与 OBS 场景的对应关系 |
| `.station\<场次编号>\take\report.json` | 正常完成的场次报告。使用 OBS 时，视频保存在 OBS 的录像路径 |

## 第一次启动

1. 先更新服务器，再启动 Windows 新包。服务端设置见 [自主主持](AUTONOMY.md) 和 [工作站连接](STATION.md)。服务端与工作站之间只传结构化任务、简要状态和结果。工作站用 `BLUE_SSH` 单独连接服务器上的主持与语音服务。
2. 在本机按 [依赖说明](README.md) 安装对应 Python、Live2D、FFmpeg 等。设置 `HER_STAGE_PYTHON` 为已装依赖的 python.exe 绝对路径，留空时取当前终端的 python。设置 `HER_STATION_URL`、`HER_STATION_TOKEN`、`BLUE_SSH`。请使用自己的凭据管理工具，包内没有凭据。
3. 自己打开 Windows OBS。使用 Show 配置、Rehearsal 场景集合、名为 Xiaoshuang 的空场景。禁用全局音频，开启需要密码的 OBS WebSocket。配置本机的 `HER_OBS_PASSWORD`，默认地址为 `127.0.0.1:4455`。首次创建布局时运行带 `-InitLayouts` 的命令。这一步会补建缺失场景，执行后退出。已有布局直接运行最后一行即可。

```powershell
Set-Location "$HOME\Xiaoshuang-Availability-Win64"
.\Start-Xiaoshuang.ps1 -InitLayouts
.\Start-Xiaoshuang.ps1
```

默认脚本只启动 `station-host --obs`，允许小双自行决定是否录一场。选用 `-Events` 还需要已配置的 OpenBLive、HER_ROOM 和 HER_OPENBLIVE_TOKEN。录制会使用模型和语音额度。收到一场并完成回执后，工作站退出。再次使用需要重新运行脚本。

公开直播需要另行授权的 `station-air --obs --events` 入口，见 [公开模式](AUTONOMY.md) 和 [房间操作](BILI_ROOM.md)。小双在服务器决定发起后，Windows 本地核对授权和房间，经 B 站接口申请开播，交本机 OBS 编码推流，最后停止推流并核对关房。普通脚本不会切换到公开模式。真实账号推流尚未验收。

## 电脑何时算空闲

看到 STATION online 表示工作站已连接。托盘图标提示当前模式和忙闲原因。首次启动默认允许接一场，右键菜单可以暂停接新场、请求收尾、立即停止或退出。托盘开关只适用于本次进程。它不会赋予公开推流权限。

| 可选环境变量 | 默认值 | 判定规则 |
| --- | --- | --- |
| HER_STAGE_IDLE_SECONDS | 300 | 连续无键鼠操作至少这么多秒 |
| HER_STAGE_CPU_LIMIT | 80 | CPU 占用低于该百分比 |
| HER_STAGE_GPU_LIMIT | 85 | 最忙的 GPU 引擎低于该百分比 |
| HER_STAGE_VRAM_LIMIT | 90 | 独立显存占用低于该百分比 |
| HER_STAGE_GAMES | 空 | 额外的前台游戏进程名，用分号分隔，例 `game.exe;other.exe` |

前台全屏、系统报告的全屏游戏、Steam 游戏目录中的前台程序或额外配置的游戏会阻止新场次。识别依赖窗口和进程信息，可能漏掉窗口化的非 Steam 游戏，也可能误认全屏应用。OBS 断开、正在录制或推流时等待。CPU 或键鼠状态未知、采样过期也会等待。显卡驱动没提供的 GPU 或显存指标标为未知，该项不参与判断。

待机时按约半秒一次的工作站心跳同步忙闲原因、按 30 秒向下取整的空闲秒数和负载百分比。窗口标题、进程名和具体按键不传给服务器。服务端超过 5 秒没有心跳即视为离线。自主模式要求工作站上报状态。小双决定发起后，工作站还会在启动前重新检查。

如果准备期间检测到你回来，会取消开场。已经开始时只通知一次，由小双决定如何结束当前环节，最迟在该环节结束后转入告别。暂停或人工接管仍以你的操作为准。想立刻停止，请用托盘的“立即停止本场”或终端 `/stop`。

## 单场启动器的推流检查

使用 XS 单场启动器时，可以在 Windows PowerShell 运行以下命令。该命令只读取本机配置并解析域名，不连接直播间，也不消耗单场授权。

```powershell
$roomId = Read-Host '输入本机 XS 启动脚本文件名中的房间号'
if ($roomId -notmatch '^[0-9]+$') { throw '房间号只接受数字' }
py -3.12 "$HOME\XS-$roomId.py" --check-push
```

- 如果 OpenBlive 开启了「强制使用特定服务器推流」，就只检查指定主机。要启用自动选线，在 OpenBlive 系统设置里关闭该项并保存。保持 RTMP 协议，关闭 OBS 联动。
- 自动选线先检查 OpenBlive 默认入口。若它解析失败而直播 API 域名能解析，预检会给出提示，仍允许核对平台分配的实际线路。两个域名都解析失败时，不发起开播请求。直播 API 域名只做 DNS 对照，不用于推流。平台返回本场推流地址后，启动器按顺序检查首选线路、本场备用线路和适用的 OpenBlive 默认入口。域名解析通过只说明本机能找到地址，OBS 需要另外确认推流字节数和帧数有增长。
- OBS 出现 `RTMP_Connect … 11001` 时请检查 Windows DNS、代理和 OBS 的 IP 协议设置。在 OBS 确认首批推流数据前，节目音频时钟不会启动。启动器不自动重复开播，保留 `.used` 场次记录。

### 两个域名都无法解析时

在运行 OBS 的 Windows 上用 Python 3.12 运行 `push_diagnostic.py`。服务器上的独立副本名为 `XS-Net.py`。不需要管理员权限，也不会启动 OBS 或开播。

工具对比 Windows 应用解析、本机 DNS、指定 DNS 和 HTTPS 加密查询。后两列使用阿里公共 DNS 223.5.5.5，仅查询 B 站默认推流域名、直播 API 域名和对照域名 www.baidu.com。针对推流域名解析得到的公网 IPv4，分别抽测最多两个节点的 TCP 1935 握手，不发送音视频或密钥。以下结果有助于选择下一步。

- 本机 DNS 有可用 A 记录，系统列报错，检查 hosts、Windows 解析缓存和应用级过滤。
- 指定 DNS 和加密 DNS 正常，系统和本机 DNS 都失败，检查网卡、路由器和代理软件提供的 DNS。
- 普通 DNS 查询失败，加密 DNS 正常且能连接端口，检查普通 DNS 查询是否被拦截或被虚拟网卡接管。
- 系统可解析，抽测的节点均无法连接，检查 TCP 1935 出站规则。端口握手成功仍需由 OBS 验证推流。

不要把诊断过程中获得的 CDN 地址写死在 OBS 或 hosts 中。平台分配的推流地址可能随场次和网络变化。

### 核对弹幕回复

每场的 `report.json` 里，`turns` 中 `origin` 为 `audience` 的记录表示已选中观众消息。`received` 是进入节目队列的时间，`selected` 是交给主持模型的时间，`first_sound` 是开始本机播放的时间。三项都以本场节目开始为零点，单位为秒。`outcome=played` 说明本机播放结束，观众端还会有平台传输延迟。

杂谈、告别和等待画手时，普通消息最多保留 30 秒。每次选中消息后最多再带上 5 条连续的普通弹幕，供小双一起阅读。杂谈和告别中已选中的观众回复可以在预定转场后最多再等 15 秒开始播放，且从选中到开口的额外保护仅覆盖前 25 秒。开口后等这句播放完再自动转场。人工停播、静音、接管和硬性结束时间仍然优先。游戏揭晓和画面审核仍按原规则取消过时的回应。

自动切到杂谈、告别或等待画手时，符合条件且尚未处理的弹幕可以保留。已有画手时仍隔离观众猜测。手动跳过、接管、清空和停播都会清掉待处理消息。投票计入票数，结算时保留普通弹幕。

用 `timeline` 里的 `seq`、`seqs` 和 `turns` 里的 `event_numbers` 对照同一场中的事件。序号从 1 开始，仅在本场有效。新增的记录不包含昵称、UID 或弹幕正文。

| 事件 | 含义 |
| --- | --- |
| `audience_received` | 消息通过入口检查 |
| `on_screen` | 送到上屏队列 |
| `audience_vote` | 按投票处理，`counted` 表示是否计票 |
| `chat_carried` | 保留到下个环节 |
| `chat_suppressed`、`chat_isolated` | 重复、过于频繁或游戏隔离 |
| `chat_expired`、`chat_cleared`、`chat_overflow` | 过期、清空或队列已满 |
| `audience_selected`、`audience_started` | 选入模型输入、回复开始播放 |
