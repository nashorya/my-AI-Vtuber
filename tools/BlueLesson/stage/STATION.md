# 小双工作站和录像复盘

新版 Windows 启动入口、空闲检测、托盘开关和收尾方式见 [Windows 工作站](WINDOWS.md)。

本文说明普通工作站和可选邀请模式。要让小双无需邀请自主发起，参阅 [自主主持](AUTONOMY.md)。station-air 是另外的公开模式。

## 不用外部账号的整包自检

这是私有开发包。包含你的 Blue V3 和三段往期声音，请勿公开分发。测试只在本机启动临时服务、C# 工作站和独立渲染器，不用 OBS，不读取房间、模型、语音或生产服务的凭证。测试会在包内另建一个 Test 目录，里面的 .station 保留这次录制及报告，与正式工作目录隔离。

在 Windows x64 解压到短路径。需要 Python 3.12、可执行的 ffmpeg 和 ffprobe、支持 OpenGL 兼容上下文的显卡、微软雅黑和以下 Python 依赖。C# 工具已经包含 .NET 运行时。独立渲染器可使用 live2d-py 1.1.1 导出的 Cubism Core。如果该版本在系统上没有导出 C 接口，把 BLUE_CUBISM_CORE 设为本机已获授权的 Cubism Core 动态库绝对路径。此包未分发 SDK。Linux 实测了这两种加载方式，Windows 仅交叉构建。

在已经配置好渲染环境的 PowerShell 中运行。第一条用于补充自检服务的依赖。原渲染环境依赖见 README.md。

```powershell
python -m pip install "fastapi>=0.115" "uvicorn[standard]" httpx "pydantic>=2"
.\Test-Station.ps1
.\Test-Station.ps1 -Full
```

短测在工作站报告运行后约 5 秒请求取消，检查存在录制文件且回执已确认。长测使用本地事件和声音完成 1913 帧并核对回执。两者都测试重复请求与并发占用。如果本地策略不允许运行脚本，也可在包根目录执行下列命令。每次选择新的输出目录。

```powershell
python renderer\stage\station_check.py --out Test01 --full
```

Linux 下使用同一个脚本，另加 --exe 指向本机构建的 Rehearsal。--python 可以单独指定渲染器解释器。长测通过会显示 PASS done，短测通过会显示 PASS cancelled。测试目录不会自动上传。

## 常驻工作站

独立模式和原有 events、studio 入口照常可用。常驻模式是额外入口。主服务须运行包含 her.live_station 的版本。本次未改线上配置或启动线上服务。

1. 在服务端的凭证管理中分别生成 HER_STATION_TOKEN 和 HER_STATION_OPERATOR_TOKEN，使用两个不同的 32 字节随机数的十六进制文本。不得与原 HER_LIVE_TOKEN 共用。工作站仅配置前者，操作者仅配置后者。没有配置对应凭证时拒绝访问。
2. 工作站设置 HER_STAGE_PYTHON 为解释器的完整路径。HER_STATION_URL 为服务的 wss 地址，路径固定为 /ws/live-stage/station。本地或受保护的端口转发也可使用 ws://127.0.0.1:端口/ws/live-stage/station。地址中禁止用户名、密码、查询串或片段。服务只运行一个协调进程。管理路由仅用于服务本机，反向代理不要对外转发 /ops/live-stage/。
3. 在包根目录运行下列命令，等待 STATION online。默认只受理 demo，仅使用本地素材。追加 --monitor 可预览，追加 --obs 使用 README.md 所列的专用录制场景。工作站不接收远程脚本、文件路径、操作按键或开播指令。

```powershell
$env:HER_STAGE_PYTHON = (Get-Command python).Source
.\win-x64\Rehearsal.exe station
```

服务本机用 Authorization 请求头传 Bearer 和操作者凭证，使用以下接口。任务编号为新生成的 32 位小写十六进制，重复提交同一编号只查询已有结果。ttl 为启动有效期，范围 2 到 300 秒。未领取时到期，运行后不以这个值截断节目。

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | /ops/live-stage/station | 在线、模式、交互舞台占用和当前任务 |
| POST | /ops/live-stage/station | 请求体示例 `{"job":"0df4e888e2404a5fac23d73e33ff0001","profile":"demo","ttl":45}` |
| GET | /ops/live-stage/station?job=任务编号 | 查看该次状态及汇总 |
| POST | /ops/live-stage/station/cancel | 请求体只含 job。接管后返回 409 |

- /takeover 由当地操作员接管，/resume 恢复本机的节目进度，控制权保持在本地。/stop 结束当前彩排，/quit 退出工作站。临时任务最多等待 35 秒完成退出。日常前台操作仍由本机决定。
- 5 秒无心跳后标为离线。未接管且 10 秒没有收到有效确认时本机请求停止。服务端 16 秒没有收到工作站的有效续约时标为 lost，不会把原任务交给别人。结果持久化在本地 .station，未确认时重新用同一模式运行，补交结果。意外中断的任务会报告失败，不能自动重开。不要复制、共享或清除在用的 .station。
- station-host 是单独的本机授权入口，最多接一场 host 任务，使用 --model --autoplan，默认最多 300 秒和 36 次主持决策，会产生真实费用。需另行配置 BLUE_SSH。--events 和 --preview 仅由本机开启。工作站本地额度设置见 CONTINUITY.md。精确时段限制可用 README.md 中的独立主持入口。此次没有运行 station-host。
- 服务器持久化任务标识、配置档、状态、设备编号、时间和汇总数据。画稿、昵称、模型输出、截图、私有视频和费用明细均不通过此通道上送。旧版实时舞台与工作站互斥。不要把在线状态当作房间已经开播。

## 交给日常心跳决定

此选项属于主服务，开发包内的离线自检不需要开启。服务端默认关闭。配置 HER_PRIVATE_REHEARSAL=1 并启用上述两种独立凭证后，场控可在服务本机向 /ops/live-stage/station/invite 发送 POST，请求体与直接排队相同。这里 ttl 是一次邀请的有效期，范围 30 至 7200 秒，默认 1800 秒。选择 demo 只回放历史材料，host 须本机已使用 station-host 明确选择真实付费主持。工作站收到邀请不会立即动作。

小双不在其他活动中、工作站模式匹配且在线空闲时，下一次正常心跳可以选择接受或谢绝。不会打断正在进行的聊天，也不会为邀请强制唤醒小双。接受后最长 45 秒内领取，仍不能晚于邀请原到期时间。没有选择就跳过并释放名额。邀请被取消、过期或已处理后，同编号不能再启动。小双只能决定是否接受，不能通过工具换配置、转发私聊或公开开播。

收尾阶段只把实际录制的统计送回后续心跳。模型调用失败会保留未读状态，已排队的任务不会重复启动。离线演示不写入公开记忆。完整联调需在主仓库运行 main/tests/day/test_heartbeat.py 中的 test_private_rehearsal_integration，BLUE_TEST_KIT 设成开发包根路径，BLUE_RELAY_EXE、HER_STAGE_PYTHON 分别指向本机 C# 工作站和渲染器解释器。测试使用 FakeProvider、回环 WebSocket 和真实本机文件录制。

## 从实录复核动作

使用同一场的 report.json、performances.json 和对齐首尾的本地录像。普通文件录制在 studio.py 追加 --review-clips 3 会在结束后导出前三段符合条件的动作，不调用模型。OBS 独立录制需要先剪除首尾黑场，帧数应与报告一致。包中 results 和另附的 Xiaoshuang-Station-OBS.mp4 即为一组，可在包根目录复现。

```powershell
$env:PYTHONUTF8 = "1"
$env:PYTHONPATH = "$PWD\renderer\stage;$PWD\renderer;$PWD"
python renderer\stage\review_show.py prepare --take results --video .\Xiaoshuang-Station-OBS.mp4 --out Review01
```

只保留原速动作和同段三倍慢放，裁掉字幕、积分、礼物和聊天，去掉音轨。跳过头像、反向画稿、打断、撤回、切场和无法匹配的片段。clips.json 中的 reference_intensity 对应表演库强度，weight 为当前混合权重，两者都不能代表看视频后感受到的强度。extension_keys 是现场关键帧中显式使用的扩展参数，表演库本身也可能带有扩展。

judge 是单独的付费复核入口。只有在允许使用模型、逐段预览并确认裁切正确后，才可传入 --out、--number 和 --approve-sha256，最后一个参数须为已确认片段的完整 SHA-256。使用 BLUE_SSH 和原 AGY gemini-helium-low，接收一个完整 MP4。每次只发送一段，不发原片或观众数据。单段写入 verdict 文件后不会重试。保留情绪、主观强度、自然度、动作证据和下场建议，区分保留、需修改和看不清。不会修改参数、重新训练或写回日常记忆。调用失败时尽量保留可用的额度与用量。此次仅模拟返回，没有真实自评分数。
