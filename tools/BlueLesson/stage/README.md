# Blue V3 独立舞台彩排

本文讲 `record.py` 和 `interactive.py` 的本地模拟。两种布局复用 BlueLesson 独立渲染器。它们不启动公开直播或执行 `studio.py` 的场后归档。使用真实模型时仍会连接短时主持进程，按请求类型读取公开人设和记忆。

Windows 单场开播请看[夜航控制台](harbor_app/README.md)，心跳与工作站联调请看[自主主持](AUTONOMY.md)。原 C# 独立模式仍可使用。各入口的权限与验收状态见[直播开发与验收](../../../docs/live-modules.md)。

## 运行方式

使用 BlueLesson 的 Python 3.12 环境，需 live2d-py 1.1.1、Pygame、PyOpenGL、NumPy、Pillow、可用的兼容 OpenGL 显示和 8 位模板缓冲。另需 FFmpeg、Inkscape、Noto Sans CJK 字体、模型 V3 的 Ready 文件夹和上次入选的 accepted-params.json。首次运行在当前目录生成 room.png。不要使用共享可写目录或来源不明的输入。

在工作目录下执行以下命令。将 STAGE 设为此目录的绝对路径，BLUE_SSH 使用已配置并核验主机密钥的舞台 SSH 命令。Ready 放在工作目录下。测试不调用模型和语音。

```bash
export PYTHONPATH="$STAGE:$STAGE/.."
python "$STAGE/test_stage.py"
```

下列命令启动真实的模型和语音调用，会消耗 AGY 与 Fish Audio 用量。请使用新输出目录。远端需已配置小双的舞台环境、her 用户及对应的认证和配额。voice_host.py 在临时 systemd 单元中运行，随连接退出，无须部署文件。不会将密钥传回渲染机。

```bash
python "$STAGE/record.py" --library accepted-params.json --out rehearsal-01
```

## 动作如何产生

- layouts.json 使用小双面对屏幕时的坐标，左上为原点。杂谈左弹幕、右礼物，桌面右弹幕、左画板。没有额外对视点。
- performer.py 先让 AGY 的 gemini-helium-low 为收到三类事件设计初始视线与表情。后续事件由 scenes.json 在实时录制中注入。首个动作立即使用预先生成的注意动作，新的回复、表演编号、权重、关键帧和装饰选项在事件到达后决定。历史仅传本次彩排的公开台词。
- motion.py 从 143 段参数中读指定表演，叠加当次新参数，眼球和头部使用不同跟随速度。使用自然待机 V3 和第九版渲染器。使用合成音频的音量包络驱动张嘴，字幕按文本长度估时。`stage_link.py` 和 `voice_host.py` 负责会话、模型路由、额度监控与语音。默认使用 Fish 的 `voice_note`。
- sketchpad.py 使用预绘矢量轨迹，画笔和注视坐标来自同一个曲线采样。小双可挑选并追加蝴蝶结、手柄或星星。基础黑猫和笔画取自程序，在场景中逐笔显示。
- record.py 先打开本地编码器，再按单调时钟绘制画面，后台请求模型和语音。录制后按相同帧号混入音频。每个场景的 full.mp4 为原速，timeline.json 保存事件和实际回应，trace.json 依次记录帧号、目标、眼球水平和垂直、Turn、AngleX、AngleZ、张口、左眼开度和归一化笔尖位置。portrait.py 复用画室事件和语音，放大同一时刻的独立模型渲染，核对七个通道和目标。
- 此工具只接收本地编写的模拟事件。公开接入前仍需针对真实弹幕、昵称、字幕和礼物做内容检查与身份核验。

## 眼睛开合

从第 7 版开始，表演权重大于零时，舞台直接使用表演中左右眼各自的开度。权重为零时不加载该表演的动作。现场写入的 `EyeLOpen`、`EyeROpen` 仍可分别覆盖，`eyes` 只影响视线跟随。表演切换保留原来的 0.26 秒过渡。

切换和自然眨眼合成后，渲染器按[第 7 版闭眼规则](../REPLAY.md)消除双眼线。该调整只用于本帧输出，不回写关键帧或下一次切换的起点。录制生成的 `renderer.json` 保存渲染版本，`portrait.py` 据此重现原片并逐帧核对。没有这个文件的早期舞台录像按第 6 版核对。


第 8 版按变形后的眼白透明度裁切虹膜，保留眼睑边缘的半透明像素。录制计划结束时，若自然待机正处于眨眼过程，继续原来的时间轴，直到双眼自然开度连续 4 帧达到 0.9，最多补录半秒。此检查仅读取待机轨迹，不会强制睁开小双主动闭上的眼睛。第 7 版旧录像仍可按保存的版本复现。

在前文配置好的 PYTHONPATH 和 OpenGL 显示环境中运行 `BLUE_TEST_GL=1 python -m unittest test_iris_mask`，可用合成透明度色块检查局部遮罩、虹膜颜色和两只眼睛依次绘制时的裁切范围。


第 9 版修正了自然眨眼时外眼角向下悬垂的问题。每只眼睛根据自己的开度调整睫毛外端，方向跟随头部，继续使用原有的视线和开合参数。可通过 `BLUE_TEST_GL=1 python -m unittest test_blue_mesh test_iris_mask test_stage` 复测。

## 说话时接收新事件

`interactive.py` 是独立舞台的可选入口，使用同一套布局、原表情参数和第 9 版网格。仅供本地操作者模拟互动，不能直接转发公开直播间的原始输入。不会连接 B 站、OBS 或主服务。原有的 `record.py` 固定场景入口仍然可用。

离线演示包中有 demo、renderer、params.json 和 room.png。进入解压目录，将自己的 Blue V3 的 Ready 放在该目录下，使用前述依赖环境。以下命令不调用模型或语音服务。

```bash
export STAGE="$PWD/renderer/stage"
export PYTHONPATH="$STAGE:$STAGE/.."
python "$STAGE/interactive.py" --demo demo --out replay-01
```

演示复用之前彩排的公开台词、Helium 动作和语音条音频。demo/events.json 的 frame 和 ready 分别模拟消息到达和回复准备完成的帧，从 0 开始计。它们只用于复测插话时序，不能用于估算模型或语音延迟。

实时输入需要事先按上文配置私有 SSH 舞台。下方命令**会调用 AGY 和 Fish Audio**。画室使用 desktop，杂谈使用 talk。输入内容按可信的模拟消息送入独立舞台。每次请使用新目录。

```bash
python "$STAGE/interactive.py" --manual talk --monitor --out rehearsal-02
```

在同一终端逐行输入，例如下面三行。第一条在说话时就可以输入下一条。

```text
汽水 小双，黑猫要来当你的助播，给它开什么工资？
/gift 月牙 星星礼盒 × 1
/end
```

- 昵称不含空格，最长 8 字。弹幕最长 30 字，模拟礼物名最长 9 字。输入 /end 或 EOF 后，等已接收的回复和笔画结束再保存。手动模式的输入窗口为 180 秒，终端会打印已接收的编号。
- 说话时到达新消息，画面先显示新卡片，再按小双自己设计的注意动作临时移动视线。当前表演的表情、口型、音频和笔画继续。杂谈左侧为弹幕，右侧为礼物。桌面布局把两类事件都放在右上方。下一条回复可以提前准备，语音依次播放，间隔至少 5 帧。后端超时或空音频会记为失败，不写入对话历史。
- 两种入口均可加 --monitor，显示 1600×900 合成画面并实时播放人声。需要本机兼容 OpenGL 窗口和 24 kHz 单声道音频设备。预览负载高时跳过部分显示刷新，仍为录像逐帧渲染。提示音在混音时加入。未加 --monitor 时只生成本地录像。
- full.mp4 是成片。delivery.json 记录接收和播出数量、失败项、预览跳过的刷新次数及语音帧位置。timeline.json 中 reply_to 对应原事件的 id。若有失败，程序在保存录像后以错误状态退出。测试使用 `python -m unittest test_stage test_interactive`。
