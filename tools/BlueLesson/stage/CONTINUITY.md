# 小双的海边画室 · 掉线、回访和复盘

## 离线复现

先按 README.md 配齐 Python、FFmpeg、显卡和字体。还需要 websockets。示例使用本地房间、测试身份和模拟推理。先释放 127.0.0.1 的 12450 端口。每次使用新的目录，避免与另一个工作站录制共用同一套素材目录。

```powershell
$env:PYTHONUTF8 = "1"
$env:PYTHONPATH = "$PWD\renderer\stage;$PWD\renderer;$PWD"
python renderer\stage\continuity_check.py --out continuity01 --demo demo --previous previous-review --attention attention.json --exe .\win-x64\Rehearsal.exe
```

- 测试使用旧录像里裁出的动作，模拟复盘提出一次视线调整。只把经过筛选的提示带到下一场提纲和台词生成。不会调用真实模型或联网到直播间。
- 模拟两次模型连接错误和一次合成超时，随后一次探测失败、一次探测成功。C# 事件程序在模拟房间收到一条新弹幕并交给 Python。触发回访提示，使用一条历史口播验证播放、口型和结束回执。最后有一段测试音，仅用于验证收尾。公开演示片段已去掉此测试音。
- 生成 take/full.mp4、diagnostics.json、report.json、recap.json、performances.json 和 review 目录。复盘测试仅用临时身份库，退出时销毁。
- results/continuity 中有 PCM 和 Opus 两次本机演练数据。程序中的模型耗时、合成耗时、账单和额度是测试值。音频编解码、实际帧数和节目内相对时间取自本机。此前整场 OBS 数据放在 results 根目录。

## 恢复边界

前两次暂时错误分别等待 2 秒和 4 秒。连续三次故障且最后一次是临时连接或服务故障时切换到独立的待机画面，冻结节目时钟并清空待播互动。待机期间仍响应本地键盘和撤回请求。等待 3 秒开始检查通道，失败后再分别等待 6 秒和 12 秒。探测只检查工作进程和预期模型标识，不生成台词或声音。确认可达后重新选择当下互动。实际模型和合成服务的可用性仍要以下一次新请求为准。

每场最多自动恢复两轮。三次检查均失败后交回场控。接管、手动暂停、静音、冻结、清空或结束优先，迟到的结果不能解开人工控制。明确的认证、余额和限流错误禁止继续请求，进入本地收尾。日常心跳与工作站之间另有独立的超时停止规则，详见 STATION.md。

默认只显示字幕。可选的 --transition-note 指向本机已核对的短语音目录。intermission.py 的 --prepare 可单独使用原 voice_note 合成一句“等我一下，马上回来。”，需要配置 BLUE_SSH，会实际产生一次合成费用。彩排过程不会自动准备这句，也不会因故障另发一次合成请求。音轨必须为同一语音模型、24 kHz 单声道、最长三秒。与逐句预审模式互斥。未提供真实语音缓存。

## 公开参与记录

--visits 需要 --events、正确的 HER_ROOM 和本机的专用记录目录。仅由受信任的公开场次记录器创建，此包没有真实观众数据。Visits.archive 接收通过 AirCheck 的当前场次和明确同意的账号集合。平台端证据采集尚待外部联调。彩排入口无权创建公开参与记录。

匹配依据为当前房间和平台 UID，禁止按昵称推测。只给主持人“可以欢迎回来”的提示。档案用本地随机密钥作带密钥摘要，不保留明文账号、头像、聊天和昵称。密钥与数据库需放在受保护的本机目录。30 天后不再匹配，打开档案时清除过期行。本人发“忘记我”删除本房间关联，接管和暂停期间也生效，不会改写已经录好的视频。

## 复盘和传输

--follow-up 指向上次原始复盘目录。只读取原 AGY 模型已经审阅、明确标为 revise 且对应视频摘要一致的记录。最多三条建议，只允许眼睛、嘴型、视线、强度、节奏和身体六类。不会透传原始文字、自动改模型、改权重或触发训练。测试反馈不会进入真实主持。

默认 PCM。--voice-transport opus 只改变语音从工作进程到渲染器的传输，仍走 Fish 的 voice_note。服务器用 FFmpeg 编为 Opus 48 kbps，工作站解回 24 kHz 单声道并检查样本数。服务器编码失败时退回同一次合成的 PCM。解码失败不重复合成。当前仍然等整句话传完，音频字节数不包括 JSON、SSH 等开销。

station-host 从工作站本机环境读取可选项，服务端邀请不能覆盖。HER_STAGE_REVIEWS、HER_STAGE_VISITS、HER_STAGE_NOTE 必须是绝对目录。HER_STAGE_VOICE_TRANSPORT 默认 pcm，可选 opus。HER_STAGE_VOICE_CHARS 为合成字数上限，HER_STAGE_MODEL_LIMIT 格式如 USD 0.50，HER_STAGE_WEEKLY_RESERVE 和 HER_STAGE_FIVE_HOUR_RESERVE 为额度保留百分比。未配置时沿用原有行为。独立运行请使用命令行对应选项。
