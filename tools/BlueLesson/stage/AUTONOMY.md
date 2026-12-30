# 小双的自主主持和 OBS 导播

> 这是心跳与工作站的开发说明。主仓 `prod@1086c0e` 缺少 `live_station.py` 和 `live_invite.py`，单改环境变量无法启用此流程。已授权的 Windows 单场开播走[夜航控制台](harbor_app/README.md)。

新版 Windows 启动入口、空闲检测、托盘开关和收尾方式见 [Windows 工作站](WINDOWS.md)。

## 先看运行方式

| 工作站入口 | 小双能做什么 | 是否会对外开播 |
| --- | --- | --- |
| station | 运行离线示例 | 不会 |
| station-host | 自主决定是否现在录制，现场主持和控制 OBS | 不会。使用模型和语音额度 |
| station-air | 在服务端和本机都单独允许时，自主决定公开开播与下播 | **会实际操作 B 站房间并推流**。本次没有在线验收或启用 |

原 C# 独立模式仍保留。主服务和 Windows 工作站均要更新才会有无邀请的自主入口。服务端没有推流码，也不能通过弹幕发任意 OBS 命令。开发包不含运行凭证。

## 日常心跳

沿用 [工作站说明](STATION.md) 的本机 Python、OpenGL、FFmpeg、OBS 配置和服务端连接。主服务使用更新后的 her.live_station、her.live_invite、her.app、her.day.heartbeat。在服务端配置工作站的两个不同凭证后启用 HER_PRIVATE_REHEARSAL=1 和 HER_AUTONOMOUS_STAGE=1。保持 HER_ENABLE_PUBLIC_LIVE 未设置就只允许本地录播。修改服务端环境变量需重启主服务。

空闲的 station-host 在线时，普通心跳可以直接用 start_live 发起本机录制，也能决定等下次醒来再说。原有聊天避让、活动占用、邀请和排他检查都保留。心跳不会直接发送台词、个人上下文、文件名或指令到 Windows。她决定现在开始后，现场的 Helium 再决定参加或谢绝，选择标题、分类、时长和节目。启动权一次只交给一个工作站，连续两次点击不能开两场。每次 station-host 或 station-air 启动只接一场，完成后回传结果并退出。

默认上限 300 秒和 36 次主持决策。可在工作站通过 HER_STAGE_MAX_SECONDS（60 到 3600）和 HER_STAGE_MAX_CALLS 单独设置，原有模型费用、语音字数和额度保留线仍然生效。正常收尾等当前话说完，再进入告别环节。断连或取消按原工作站规则处理。

## 布置 OBS

使用专门的 Show 配置和 Rehearsal 场景集合，1280×720，24 fps。关闭全局麦克风和桌面音频。先新建一个空的 Xiaoshuang 场景。确认本机 OBS WebSocket 已启用认证，沿用本机 HER_OBS_PORT 和 HER_OBS_PASSWORD。从完整包根目录运行以下初始化命令。

```powershell
.\win-x64\Rehearsal.exe init-layouts .\obs-layouts.json
```

这一步只补齐缺少的场景和嵌套节目源。已存在的同名场景不会被重写。初始化不会开播或录制。你可以在 OBS 里分别移动、裁剪、缩放每个场景的 Xiaoshuang 来源。基础场景保持空白，录制时自动接入 Blue V3 的节目音画，退出后删除临时输入。这里使用合成节目源，皮套、桌面和弹幕还没有拆成各自可拖动的独立源。

| 代号 | 默认场景 | 用途 |
| --- | --- | --- |
| talk | XS-杂谈 | 聊天 |
| draw | XS-画画 | 小双画，大家猜 |
| trip | XS-游戏 | 黑猫找挂件 |
| reverse | XS-猜画 | 大家画，小双猜 |
| portrait | XS-锐评 | 头像锐评和分档 |
| rest | XS-休息 | 休息、暂停和恢复连接 |
| outro | XS-告别 | 下播前告别 |

场景名在 obs-layouts.json 里映射，可以自己改。每个布局允许一个额外的可开关图层。先把图片、色块或本地分档浏览器源加进该场景，再把该行 source 的 null 改成来源名称。没有配置就留 null。分档浏览器地址可填 http://127.0.0.1:17653/board?theme=glass ，并在工作站设置 HER_STAGE_TIER_PORT=17653。场控批准报名的流程见 [分档屏](TIERS.md)。场景集合中不要混入其他场景、窗口、摄像头或麦克风。若只用旧版单场景录制，保持 HER_STAGE_LAYOUTS 未设置并使用原来的单空场景集合。

## 本机验证

下面是离线录制命令，使用示例素材与模拟互动，不读真实 B 站账号。需要先安装 [开发包说明](README.md) 列出的依赖。在 PowerShell 从包根目录运行，每次使用新的输出目录。

```powershell
$env:PYTHONPATH = "$PWD\renderer\stage;$PWD\renderer;$PWD"
$env:HER_STAGE_LAYOUTS = (Resolve-Path .\obs-layouts.json).Path
$env:HER_STAGE_TIER_PORT = '17653'
python .\renderer\stage\studio.py --demo demo --attention attention.json --obs (Resolve-Path .\win-x64\Rehearsal.exe).Path --tier-screen 17653 --out "Take-$([guid]::NewGuid().ToString('N'))"
```

要让小双在心跳时自己决定是否录制，先配置 STATION.md 中的连接、BLUE_SSH 和主服务，再运行以下命令。启动后不要同时开另一份工作站。此命令会消耗模型和语音额度，未授权公开推流。

```powershell
$env:HER_STAGE_PYTHON = (Get-Command python).Source
$env:HER_STAGE_LAYOUTS = (Resolve-Path .\obs-layouts.json).Path
.\win-x64\Rehearsal.exe station-host --obs
```

OpenBLive 已在相同房间监听且本机已配置 HER_ROOM、HER_OPENBLIVE_TOKEN 时可追加 --events。正常结束、急停和人工接管分别使用 /end、/stop、/takeover。工作站控制以本机终端支持的按键为准。直接在 OBS 手动切场将中止自动录制，不会强行抢回。自动恢复只在原集合、同一来源和同一状态下进行。

## 决策与核对

每轮 get_live_state 反馈当前节目、目标布局、OBS 最近一次读回结果、可用图层、标题和分类。主持可用 director.switch_scene 切布局、director.set_source 开关配置图层、director.set_title 改标题和分类。flow 可选 stay、next、rest、go:节目代号、finish。go 在当前话说完后重排剩余时长。未结束的游戏、报名审核和人工接管优先。finish 转到告别，再执行下播。只选杂谈也能完成一场。

检查录制目录的 report.json 中 local_show.recorded_layouts，只有实际读回成功的切换才会列在其中。OBS 开场先录制并解码一段检测音画。普通切换依据视频缓冲延迟发出，暂停和接管立即处理。HER_LAYOUT_TRIM_FRAMES 默认 7，代表从检测片头扣除的录制启动开销，Windows 实测不同时可按帧微调。若额外图层出现过早，适当调小此值。独立浏览器源自身的加载延迟不包含在内。

## 公开模式的边界

公开模式使用 [B 站房间适配层](BILI_ROOM.md) 中的社区接口。日常心跳显式选择 bilibili、主服务单独开启 HER_ENABLE_PUBLIC_LIVE、本机使用 station-air 入口并持有单场授权，三者缺一不可。常规演示或录制入口不接收公开场次。当前未在真实账号上启用或验证，不能保证平台接受。平台需要人工验证时请在官方客户端处理。

真实场次使用本机房间配置 HER_BILI_ROOM_FILE，与 HER_ROOM 对应的真实房间号须一致。station-air 要求 --obs、--events、布局映射及本机 HER_AIR_ARMED 为 one-show。只在明确准备向公众直播时才使用此入口。该模式会使用当前专用 OBS 配置并暂时改变推流服务。正常结束时先停止本场推流，再恢复原服务和已更改的图层，随后核对关房。程序不会自动接管已有推流。开场结果不确定、房间场次被替换、平台或 OBS 失联时需要人工核实。推流和房间回执不能证明观众端已经看到画面和听到声音。未实现自动判定所有观众端播放质量。
