# 两仓直播源码交接与测试记录

分支均为 `codex/live-stage-handoff`。这是一份源码快照。没有合并到 `main` 或 `prod`，没有更新服务、安装包或真实直播间。

- [my-ai-wife 主持与心跳](https://github.com/nashorya/my-ai-wife/tree/codex/live-stage-handoff/main/src/her) 提供 `live_station.py`、`live_invite.py`、`live_program/` 和兼容接口，底稿来自云端 `bd7fd44`。未带入未提交的购物、日常查证和其他非舞台改动。
- [my-AI-Vtuber 工作站](../tools/BlueLesson/stage) 的底稿来自云端 `bca576b`。包含 C#、Blue 独立渲染、主持、语音、OBS 以及旧画面源码。历史工作区提交号只标识来源，GitHub 以本分支提交为准。
- **像素直播间画面由 Claude 接入**。[画面消息说明](live-screen.md) 和 [可回放 JSON](live-screen.examples.json) 区分现有数据与提议字段。这里没有新增页面。旧版设计、截图结论和验收表仅供追溯，不能代替像素版联调。

## 本轮核验

在独立工作区运行。桌面测试使用 Linux、Xvfb、本地 Blue 素材和当前分支编译的 C# 进程。两仓 Python 代码取自本分支。未开启真实房间或申请 GPU。

| 范围 | 结果 | 证据边界 |
| --- | --- | --- |
| 主服务 `test_live_station.py`、`test_live_stage.py`、`day/test_heartbeat.py` | 129 通过 | 包含邀请和自主主持两条集成用例。真实心跳、调度、回环 WebSocket、C# 工作站及本地渲染。模型、语音由测试替身提供 |
| 工作站 `stage/test_*.py` | 353 通过，另 3 条画面协议测试通过 | 覆盖主持编排、画画、跨场接话、节奏、音频时钟、过载、OBS 与弹幕回执、连线及 PK、L4 生命周期。包含真实本地进程和媒体测试，外部平台由模拟服务代替 |
| `test_stage_memory` | 8 通过 | 在主服务环境单独运行，隔离数据库和合成身份。未访问生产记忆 |
| 旧控制台 `harbor_app/test_desk.py` | 7 通过，1 跳过 | 跳过 Windows 专有 DPAPI 加解密。已检查身份未配置时拒绝连接 |
| C# `BlueStageTests`、`StageDuplexTests`、`StageFeedTests`、`StageStationTests` | 38 通过 | 测试进程运行于 Linux。Rehearsal 的 linux-x64 和 win-x64 构建通过。旧控制台入口另用 Windows 桌面引用做编译检查 |
| 音频专项 | 329 个时钟断言通过，Chromium PCM 脚本通过 | 真实浏览器 AudioContext 播放合成声包，覆盖缓冲、断流、取消、回执和旧协议兼容 |

以上 538 个测试通过，1 个跳过。时钟断言和浏览器脚本另计。两条心跳集成用例需要在测试前设置 `BLUE_TEST_KIT`、`BLUE_RELAY_EXE`、`HER_STAGE_PYTHON`，否则 pytest 会跳过。声画联测需要本地授权素材和可用的图形环境。

## 哪些结果不能外推

- 心跳择时、空闲判断、单场授权、归还和接管只做了本地或模拟验证。没有在用户 Windows 上走通“线上心跳到公开下播”全程。
- 真实弹幕和推流曾由旧版单场程序使用过。本轮以模拟 OpenBLive、OBS 和平台回执测试。真实礼物、高并发、网络中断后的观众端效果和生产记忆写回未验收。
- 连线邀请、接听、拒绝、转 PK、结束 PK 后继续聊和挂断均为离线双端或适配器测试。没有连接真人主播。没有用真实平台验证比分、连麦声音和延迟。
- 这次 L4 只用了模拟分配、故障注入和声包回放。以往实际借还及语音测量单列在 [COLAB.md](../tools/BlueLesson/stage/COLAB.md)。本次未复测真实库存、计费或首包延迟。
- 画面样例验证的是序列化格式。节目精确状态、连线与 PK 还缺到浏览器的传输。像素版客户端及音画同步需要完成接线后另验。

## 分支脱敏与本机准备

本分支不带密钥、账号会话、真实观众名单或头像、现场弹幕原文、运行记录、私有音频、Blue 模型或浏览器贴图、模型权重和安装包。旧回归案例保留时间差与控制顺序，使用合成互动。历史文档中的旧版包名不能当作已包含的文件。

旧启动器改为读取本机 `STAGE_BILI_ROOM_ID` 和 `STAGE_BILI_OWNER_UID`，两项均为正整数。未配置时阻止连房流程。它们是本地预期身份，平台核对、工作站授权和单场确认仍须通过。SSH 目标改为本机 OpenSSH 别名 `my-ai-wife`。这些是本分支源码的设置，没有改任何已安装的客户端。用样例开发画面不需要这些配置。
