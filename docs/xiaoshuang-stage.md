# 小双的十笔画室 · Windows x64

> 旧版 Windows 互动与彩排包。使用 Blue V3 独立渲染、公开记忆或单场开播请看[当前直播入口](live-modules.md)。

解压到可写的新目录。请保留原来的配置和素材备份。这个版本只支持本地彩排，不会创建 B 站直播、设置推流密钥或启动推流。

| 想做什么 | 入口 | 需要什么 |
| --- | --- | --- |
| 使用原来的独立模式 | 双击 `AIVTuber.exe` | 原有配置。无需连接小双或 OBS |
| 和小双实时互动 | 运行下面的启动命令，去掉 `-Rehearse` | Windows OpenSSH、本机音频设备。可选 OpenBLive |
| 自动录制一场 | 运行下面的完整命令 | Windows OpenSSH、OBS、FFmpeg 和中文字体。无需登录 B 站 |

## 使用 Blue-R15-HD 8K 皮套

Windows x64 完整包有三个入口。先将整个压缩包解压到可写目录。保留自己的模型和配置备份。

1. 在 VTube Studio 打开模型文件夹。把包里 `model/Blue-R15-HD` 整个目录复制到 `Live2DModels` 下。如有同名目录，请用新目录名保留两个版本。请保留内部的文件名。重启 VTS，选择带有 `XS_` 表情的 Blue-R15-HD，初次导入时选择自动设置。关闭摄像头、自动眨眼和其他接管口型的插件。
2. 在 VTS 插件设置中开启 API，默认本机端口为 8001。双击 `Test-Blue.cmd`，首次在 VTS 确认 AIVTuber 授权。此步骤只连接本机，不需要 SSH、OBS 或模型额度。它会控制模型约 12 秒，并读回嘴、眼睛、脸颊、头部和手势参数。出现 BLUE PASS 表示回读通过。若显示 FAIL，检查下面的映射。
3. 双击 `Chat-Blue.cmd` 连接服务器和小双实时互动。可以手动发测试弹幕。动作由服务器随口播选择，开场、揭晓等固定句也有默认动作。若 VTS 不可用，会提示错误。需要下文提到的 Windows OpenSSH 登录权限。
4. 要录十笔画室，先按下方配置 OBS 的 Show 和 Rehearsal。**使用 Blue 时，在 Xiaoshuang 场景中只保留一个名为 VTS-Blue 的游戏捕获源**。模式选捕获特定窗口，指定 VTube Studio.exe，开启允许透明度，关闭捕获音频。在 VTS 选择透明背景，隐藏界面。确保 OBS 预览里皮套可见，放在右侧约 x=820 至 1270、y=95 至 600 之内。然后双击 `Record-Blue.cmd`。程序会在捕获源下方插入画板，结束后移除画板，保留捕获源。出现 CONFIRMED 后在 OBS 的录像目录查看录像。

### 表情和手部动作

口型使用 MouthOpen → ParamMouthOpenY，范围 0 到 1。左右眼使用 EyeOpenLeft、EyeOpenRight → ParamEyeLOpen、ParamEyeROpen。头部使用 FaceAngleX、Y、Z → ParamAngleX、Y、Z。下巴卡住时检查当前是否还启用了原版表情或全身动作。切换模型前请先关闭舞台。如异常退出有残留，可在 VTS 清除表情或重新加载模型。

不配置热键也可以举手、捧书、拿手柄。要有动态挥手、翻动书本和转动手柄的效果，在这个模型的热键设置里新建三个「播放动画」动作，分别选择 `XS_WaveHands.motion3.json`、`XS_ReadHands.motion3.json` 和 `XS_GameHands.motion3.json`，关闭循环，允许打断。程序从 VTS 自动匹配文件和热键 ID。重新运行测试会显示识别的热键个数。命中动画热键后，自检还会读回手腕摆幅、书本倾角和手柄转向的变化。未绑定热键的动作只检测姿势。

录制时单独给皮套加了约 1000 毫秒的延迟，用于补偿画板音视频在 OBS 里的缓冲。Windows 设备的实际延迟可能不同。可在 PowerShell 里先设 `$env:HER_VTS_DELAY_MS='1000'` 再执行 `.\Record-Blue.cmd`，范围为 0 到 1800。嘴型偏早时增大，偏晚时减小。单独互动不加这个延迟。修改了 VTS 端口时可运行 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Start-Xiaoshuang.ps1 -Vts -VtsPort 8002`，离线自检用 `-TestVts`，录制再加 `-Rehearse`。

原来的 `AIVTuber.exe` 仍可独立运行。下文不带 `-Vts` 的命令保留 PNG 模式，录制时请使用空场景。

## 使用 PNG 录一场

1. 安装 [OBS Studio](https://obsproject.com/download) 和带 libx264 的 [FFmpeg](https://ffmpeg.org/download.html)。确保 PowerShell 能执行 `ffmpeg.exe -version`。启动 OBS，在工具菜单打开 WebSocket 服务器并启用密码，默认端口 4455。
2. 在 OBS 新建名为 `Show` 的配置文件和名为 `Rehearsal` 的空场景集合，集合中只保留一个名为 `Xiaoshuang` 的空场景。在这个配置下禁用全局音频设备，包括桌面和麦克风。画布和输出设为 1280×720、24 fps，选本地 MKV 录制和音轨 1。关闭推流和录制，关闭 OpenBLive 自动联动。不要在使用中的场景里测试。
3. 确认 Windows 能用 OpenSSH 登录部署了舞台的服务器。首次连接在终端核对主机指纹。请用 `-Server` 指定已配置的本机 SSH 别名，下例用 `my-ai-wife`。私钥留在 SSH 配置中。
4. 在解压目录的 PowerShell 中执行下方命令，按提示输入本机 OBS WebSocket 密码。保持窗口打开直到显示“节目结束”。此操作消耗小双的模型和语音额度。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Start-Xiaoshuang.ps1 -Rehearse -Server my-ai-wife
```

## 现场怎么互动

启动器检查 OBS、画板和音频输入。OBS 先开始录像，然后小双接通服务器，边说边画。FFmpeg 仅在本机把逐帧画面与实时语音送给 OBS，不预先生成视频，不会启动 OBS 推流。录制保留全部等待时间。按 Ctrl+C 可以结束彩排。

**默认不造弹幕。** 在第 1 题或第 2 题画起来后，在启动脚本的终端输入文字并回车。弹幕也可以来自下文的 OpenBLive。两种来源只取一种。旧参数 `-NoGuess` 仍可传入，新版一律不会自动抢答。可尝试以下写法。

- 「给它加个蝴蝶结，像去面试的经理！」或「加点星星，像在开深夜电台」。画面会先加装饰，她听完当前一句再接话。
- 第一题揭晓后试试「下一题想看兔子」。第二题默认鲸鱼，也能点兔子。第二题是点画时，观众已知道题目，仍可抢答。
- 答案使用文字关键词判断，猜中会跳过余下提示。复杂否定、谐音和反话可能误判。

画板使用内置的矢量笔画与形象图层。开场、判题和兜底语句由程序控制，模型根据当前进度与弹幕即兴说话。一句播出期间只准备下一步可能用到的文字。新弹幕优先，旧提示可以作废。没有观众也能完成两局。短时间密集消息会合并，不能保证每条都单独回复。

**OBS 成片**在 OBS 配置的录制目录，可用“文件 → 显示录像”打开。终端会显示录像路径，最后出现 CONFIRMED 表示服务器已收到回执。回执在服务器数据目录的 `live_stage/recordings/`，包含媒体时长、段数、文件大小和推流状态。若机器或 OBS 崩溃，先检查录像和场景，确认后再清理本次留下的 `Show-` 媒体源。

若修改 OBS 端口，在启动前设置 `$env:HER_OBS_PORT='4455'` 为实际值。也可设 `HER_STAGE_FONT` 指向中文字体文件，字体集合用 `HER_STAGE_FONT_INDEX` 指定序号。

## 双向互动和弹幕

不带 `-Rehearse` 启动时，小双主动开场，空场约 35 秒后继续说话。语音播放中也能收弹幕。控制台可以直接输测试消息。停止请关闭窗口。这个入口不录制，也不启动 OBS。弹幕和语音独立于日常私聊、购物和手机控制。

可选装 [OpenBLive Studio v0.3.1](https://github.com/mozi1924/openblive/releases/tag/v0.3.1)。将外部服务限于本机 `127.0.0.1:12450/ws`，设置认证令牌，关闭回环免认证和 OBS 联动。在本机设定 `HER_OPENBLIVE_TOKEN`，不要粘贴到聊天或写入源码。互动模式从 `config.json` 的 `bilibili.room_id` 读取房间号。启动 OpenBLive 的弹幕监听后再启动小双。选择 OpenBLive 后不会同时启动旧弹幕桥。未设令牌时，沿用原来的 `bilibili.enable` 和房间配置。

**实时彩排接入 OpenBLive** 时，在启动脚本前设置 `HER_OPENBLIVE_TOKEN` 和 `HER_ROOM`（纯数字房间号），先手动打开该软件的弹幕监听。小双仅发送 `session.get` 并读实时事件，不请求开播，不改标题或推流设置。房间不匹配会拒绝连接。在空闲房间未必能收到消息。要用键盘测试，请取消本终端中的令牌设置。真实账号和 Windows 声卡未在云端实测。

## 服务端

启动器通过 SSH 把服务端的回环端口转到本机 18706，随机生成单次会话凭据。服务器按需启动 `/usr/local/bin/her-live-stage`，最多 4 小时，只接受一个客户端。脚本结束会关闭进程。独立舞台不带日常私聊、支付、手机或电脑操作工具。

主仓 `prod@1086c0e` 的 `live_stage_host.py` 将 `live_interaction` 与 `live_drawing` 指定为 AGY `gemini-helium-low`。互动用 `/ws/live-stage/v2`，画室用 `/ws/live-stage/v3`，最早的 `/ws/live-stage` 路由仍保留。`StageVoice` 使用 Fish 的 `voice_note` 配置，转为 24 kHz 单声道 PCM。核对音色应查实际合成调用，握手中的用途名可能沿用旧值。
