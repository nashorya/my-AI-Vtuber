# 小双的海边画室 · 开发彩排包

> 本页保留多节目开发包的模拟玩法与测试参数，包括探险、反向猜画和投票。当前四类节目目标和已接入的功能见[直播开发与验收](../../../docs/live-modules.md)。

新版 Windows 启动入口、空闲检测、托盘开关和收尾方式见 [Windows 工作站](WINDOWS.md)。

多节目入口是 renderer/stage/studio.py。保留原 C# 独立模式。Rehearsal.exe 支持事件转接、OBS 私有录制和常驻工作站。Windows 自检和私有任务见 [STATION.md](STATION.md)。故障自动恢复、回访、跨场复盘和 Opus 试验见 [CONTINUITY.md](CONTINUITY.md)。在这个工作站包中，只有另行授权的 station-air 入口可公开推流。这个开发包内有私人模型和历史配音，请勿公开分发。

[从夯到拉独立屏幕](TIERS.md) 可单独打开，也可在舞台命令末尾加 `--tier-screen`，从 OBS 或直播姬取画面。

新版的自主心跳、七套 OBS 布局与开关播模式见 [自主主持](AUTONOMY.md)。以下单一空场景的操作适用于未设置 HER_STAGE_LAYOUTS 时。

## 本机复现

本次用 Linux、Python 3.12、live2d-py 1.1.1、pygame 2.6.1、PyOpenGL 4.0.0、NumPy 2.5.5、Pillow 13.0.0 和 FFmpeg。需要可用的 OpenGL 兼容上下文、8 位模板缓冲、Noto Sans CJK 字体。live2d 扩展需要导出 Cubism Core 的 C 接口。重新生成背景才需要 Inkscape。Windows x64 完成录制、工作站和事件桥交叉构建，尚未在真机验证独立渲染器。

在解压目录下，从已经安装上述依赖的环境运行。每次指定一个新目录。离线演示禁用实时账号和弹幕输入。三处口播放的是历史语音和表演，其他片段静音。观众、主持决定、游戏、投票和场控全部使用测试数据。

```bash
export PYTHONPATH="$PWD/renderer/stage:$PWD/renderer:$PWD"
python renderer/stage/studio.py --demo demo --attention attention.json --out take-01 --fast
```

生成 take-01/full.mp4、report.json、recap.json 和 performances.json。去掉 --fast 按正常时钟运行。--monitor 打开本机预览，需要 24 kHz 单声道播放设备。以源码工作时，把 PYTHONPATH 三项分别设为 my-AI-Vtuber/tools/BlueLesson/stage、它的上级目录、my-ai-wife/main/src，当前工作目录仍需有 Ready、params.json 和 room.png。手工画室 interactive.py 也需要共享裁判模块。

## 本机 OBS

[开场自检与半小时录制](PREFLIGHT.md) 提供 Windows 的 Test-Obs.ps1。独立舞台和包内 C# 工具须使用同一版。每次启用 --obs 会先录一段带测试音的短片。若同时使用 --events，则先核对监听中的房间，失配时跳过本次主持。

配置 Show、场景集合 Rehearsal、唯一空场景 Xiaoshuang。画布 1280×720，建议 24 帧，关闭所有全局音频设备。仅使用本机认证的 OBS WebSocket，在进程环境提供 HER_OBS_PASSWORD、HER_OBS_PORT。录制开始前禁用推流并停止其他录制。向上述离线命令追加 --obs 和 Rehearsal 可执行文件的绝对路径，去掉 --fast。该模式由 OBS 输出录像，复盘文件仍在 --out。

OBS 收到的是合成画面，不采集桌面、场控终端和审核预览。在软件渲染落后时，按延迟最多连续沿用上一帧三次，仍逐帧推进音频与逻辑。撤回、切场、暂停和新语音不会复用旧帧。录制报告记录重复数和峰值落后毫秒数。

## 实时主持与输入

--model 会使用 AGY gemini-helium-low 和 Fish Audio 语音条音色，产生实际用量。只在已授权的服务器上运行。把 BLUE_SSH 设为校验主机密钥的舞台 SSH 命令，远端需要已配置小双的服务环境。只启动临时工作进程。勿把密码或令牌写在命令行、素材或复盘里。

```bash
python renderer/stage/studio.py --model --autoplan --seconds 300 --calls 36 \
  --preview --attention attention.json --out take-02
```

- --autoplan 让小双先决定要不要做彩排和节目顺序。--seconds 取 60 到 3600。--calls 限制主持决策次数，定提纲也占一次，不能等同于费用上限。--cards 可选，使用 JSON 数组，每条须有 scope 为 public、approved 为 true、source 为 host 或 published 和 text 字段。
- --events 指向本机 Rehearsal 可执行文件，接入本机 OpenBLive。设置 HER_OPENBLIVE_TOKEN、HER_ROOM，头像服务使用 127.0.0.1 的 12450 端口。不要把它暴露到公网。未授权时不连接真实房间。终端可输入“昵称 内容”，这类输入无平台身份，不能替别人报名。
- 输入“评我 温柔”“评我 吐槽”“评我 加辣”报名本人头像。场控私下看 operator-preview.png 后输入终端提示的完整 /approve 指令，或 /dismiss 跳过。本人可发“撤回”。新版本图片需重新确认。
- --lottery 从正在等候的报名中抽取一位，默认按先后顺序。画手撤销或场控用 /dismiss 跳过后，剩余时间超过 4 秒时由候补接手。“我来画”只发放当局画手使用的本机页面。链接含临时凭证，禁止上屏。补画后必须先审核新版本。本人发“取消画画”撤销。画手本机页尚未开放外网访问。
- --preview 逐句等待场控放行。/hold 暂缓，/play 放行，/clear 清空当前口播和队列，/freeze 暂停选择新互动，/pause 切休息画面，/mute 静音，/takeover 接管，/resume 恢复，/skip 跳段，/end 提前收尾，/stop 或 Esc 急停。仅本地操作员可用。
- 复盘不回写日常服务。报告里的空额度、空价格或空延迟表示没有可靠数据。results/soak.json 使用虚拟时钟，不能代表实机长场。详细开发状态见 live-modules.md。

## 主持与局后互动

小双收到每轮可用的编排选项。stay 继续，next 在当前话说完后转场，rest 进入五秒休息，finish 提前去告别环节。节目状态变化、报名或场控打断后会重新核对。每段最多自动休息一次，场控接管后不会自动恢复。逆向画稿的每次补画都会使旧回复失效。/resume 仅恢复运行，逐句审核仍需 /play。

揭晓后，观众可以分别发 A、B、C 选最佳误猜，发“回放 8”选第八笔，发 +1 或 -1 调整下一题笔数。每项按同一账号最后一张有效票结算。误猜只取不同账号提交的前三个简短候选。票数相同不宣布赢家。没人点播或平票时标明默认回看最后一笔。原画面、模型收到的画和计分保持不变。回放不会把尚未画出的笔段补完。

## 时段和预算

下列选项只用于 --model。没有配置的阈值不会自动启用。

| 选项 | 行为 |
| --- | --- |
| --window START END | 两个带时区的 ISO 8601 日期时间。当前时间和完整时长必须落在时段内。启动前及提纲完成后分别检查，演出中到截止时间停止。不会自行设定后台定时任务 |
| --model-limit USD 0.50 | 按服务返回的同币种模型估价累计。每次返回才知道费用，最后一次可能越过阈值。无法定价或币种不匹配时停止后续请求。未计入 Fish 的账单 |
| --voice-limit 1000 | 按请求文字长度在合成前检查，超出时不合成该句 |
| --weekly-reserve 10 | 最近一次模型调用后，周额度剩余百分比不高于 10 或无法读取时，不再调用 |
| --five-hour-reserve 15 | 同上，按五小时额度判断 |

同一个工作目录一次只允许运行一个实时主持进程，进程退出后本机文件锁自动释放。达到费用或合成限制后，不追加收费的告别请求。正在播放的句子自然播完，随后本地显示结束画面。紧急停止优先。额度与费用限制按每次请求返回值检查，首个请求前仍需确保账号可用。报告中 first_pcm_s 是语音工作进程拿到第一块 PCM 的时间，不代表平台观众听见声音的时刻。

## 独立联调

在相同 PYTHONPATH 下执行以下命令可用模拟服务走一遍异步主持、语音和录制代码。这里使用短测试音，所有用量和延迟都是合成数据。不要用此输出评价音色、费用或真实模型表现。

```bash
python renderer/stage/simulate.py --attention attention.json --out synthetic-01
python renderer/stage/simulate.py --attention attention.json --out synthetic-02 --voice-limit 1
python renderer/stage/soak.py --out virtual-clock.json
```

测试附加依赖为 websockets。启用 BLUE_TEST_GL=1 运行着色器测试，BLUE_TEST_SESSIONS=1 在同一进程连续录制两场，BLUE_RELAY_EXE 设为本机可执行的 Rehearsal 绝对路径才会启动模拟事件桥。模拟事件桥独占回环端口 12450，勿与正常 OpenBLive 同时使用。包内 Win64 工具仅适用 Windows。

```bash
python -m unittest test_autonomy test_bili_room test_obs_publish test_tier_screen test_preflight test_continuity test_review_show test_director test_session test_metering test_stage_link test_program test_relay test_interactive test_stage test_blue_mesh test_idle_v3 test_iris_mask
```
