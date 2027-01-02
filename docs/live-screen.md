# 像素直播间 · 画面接入说明

**2027-01-02　像素直播间已接入。** 默认画面由 `web_scene/pixel/` 提供，用 `XS_STAGE_SKIN=night` 换回夜航画面。每帧新增 `program`。头像榜单和正在看的头像经同一条 `feed` 以 `{"board":{"tiers":…,"look":…}}` 单独发送，只在变化时发，排在新画面之前，不需要 `ack`。`look` 是已获准、尚未定档的缩略图。公开场默认启用这张内置榜单，不另开端口。`call` 仍未接线，因为启用连线时不走这个页面。`web_scene/pixel/` 由 my-ai-wife 的 `live-ui/export_live.py` 导出，不在本仓库直接修改。

给 Claude 的交接。本文记录桌面程序已经送出的数据和仍缺的字段。只涉及画面输入，沿用工作站原有主持、授权、语音和 OBS 流程。页面不控制开播、分档审批、邀请或 PK。

**先用 [合成样例](live-screen.examples.json) 回放。** 文件有三个数组，逐个取元素。文件外层只用于测试，不出现在网络上。`feedUi` 是从实际画面帧取出的显示字段，`tierState` 是独立头像榜单的公开响应，`proposed` 是还没接入传输的节目和连线状态草案。样例中的图像是 4×4 纯色测试块。

| 要显示的内容 | 当前可读位置 | 以什么为准 |
| --- | --- | --- |
| 换节目 | 浏览器帧 `scene`、`title`、`notice` | 只能可靠区分两种布局。精确节目名只在 `Program.scene` 中 |
| 台词 | `caption` 与音频播放回执 | 当前可听到的那一段。空串立即清除 |
| 弹幕、礼物 | `chat`、`gift` | 当前可见列表和单个礼物提示，每帧替换 |
| 画笔 | `paths`、`progress`、`round`、`timer` | 屏幕坐标与当前进度。猜中时停在半笔也有效 |
| 头像、分档、撤回 | `sheet` 和可选榜单 `GET /state` | 桌面预览与榜单各自更新。榜单按 `id` 做差异比较 |
| 连线、PK | `pk_stage.Desk.snapshot()` | 目前仅存在于 Python 进程。此模式不会启用现有浏览器源 |

## 1　现有传输

代码路径相对 [tools/BlueLesson/stage](../tools/BlueLesson/stage)。[studio.py](../tools/BlueLesson/stage/studio.py) 在公开模式、无连线适配器且未打开 monitor 时，才会按 `XS_HARBOR=1` 创建 `WebActor`。其他路径可能直接输出合成视频帧。服务端的 `/ws/live-stage`、`/v2`、`/v3` 和工作站接口不提供这份浏览器数据。离线开发使用样例即可，不用开播。

1. [web_scene/live.py](../tools/BlueLesson/stage/web_scene/live.py) 在 `127.0.0.1` 动态端口创建本场专用路径。OBS 打开 `WebActor.url`，末尾保留斜杠。页面在原路径下连接 `feed`（WebSocket），同源读取 `mesh` 和 `atlas.webp`。保留同源检查。不要记录、发布或硬编码本场 URL，也不要开第二个连接抢走音频队列。
2. 服务器先发一帧 JSON 文本。初始化完音频和首帧后，页面发送裸文本 `ready`。具备流式语音能力时紧接着发 `pcm2`。握手等待分别为 18 秒、0.5 秒。保留 [web_scene/live.js](../tools/BlueLesson/stage/web_scene/live.js) 的音频和回执逻辑。
3. 后续每个画面帧完成绘制后发一次 `ack`。发送端只保留最新画面，等待上帧确认时仍可发送音频。首帧和下一帧可能相同。`ack` 不代表播音完成。勿因内容相同跳过回执。
4. **按快照替换**，不要把每个字段当作新增事件。收到裸文本 `clear` 清除旧画板、图片、字幕、弹幕和礼物。连接断开时停止旧音频、丢弃旧画面并重新初始化。`verify` 和 `done` 仅供本地校准。

## 2　换节目、台词、弹幕和礼物

每帧均为 UTF-8 JSON 对象。例如以下字段来自一帧杂谈，省略模型几何数据。

```json
{"scene":"talk","chat":[["示例甲","先画耳朵吗"]],"gift":["示例乙","星星 × 2"],"caption":"先给你们画一笔。","progress":0,"clock":"20:00","notice":"","poll":""}
```

- `scene` 只有 `talk` 和 `draw`。前者覆盖杂谈、告别及暂停提示，后者覆盖画画、头像等桌面内容。桌面帧有 `title`。画画切到头像可能仍是 `draw`。切换时清掉消失的字段，特别是 `sheet` 和 `paths`。`notice` 非空优先显示暂停或恢复提示，不能据此认定已换节目或已下播。`clock` 是本地时钟。四节目模式不用旧 `poll`。
- `caption` 是 `studio.Screen.frame` 计算的当前字幕片段，会连续重复，也会回到空字符串。直接更新同一处文字，不拼接、不按接收时间另设倒计时，不读取模型待播放的整段台词。
- `chat` 为零至三条 `[显示名,正文]`，按展示顺序排列。可能保留小双正在回应的旧条目。`gift` 为 `null` 或 `[显示名,礼物文案]`。杂谈单独显示最近一份礼物，不到 7 秒，名字和内容分别最多 15、23 个字符。桌面布局把礼物加入 `chat`。礼物和大航海经上游转换后可能都表现为“名称 × 数量”。
- 没有逐条事件 ID、金额或可靠的礼物类型标记。重复快照不能触发重复动画或累计消费。相同正文也可能来自不同事件。所有外部字符串只作为纯文本处理。
- 完整帧还有 `xy`、`accents`、`layers`、`tr`，用于 Blue V3。前两项分别为 Base64 编码的 Int16 顶点和 Float32 扩展数据。复用 [geometry.py](../tools/BlueLesson/stage/web_scene/geometry.py) 与 [webgl.js](../tools/BlueLesson/stage/web_scene/webgl.js)。离线 UI 样例省略了这些字段，不能当成完整模型帧直接传给 `avatar.draw`。

## 3　画笔与停笔

```json
{"scene":"draw","title":"你画我猜","paths":[["#233958",[[100,60],[500,420]]],["#e99f36",[[500,420],[900,60]]]],"progress":0.52,"round":"第 1 / 10 笔","timer":"00:30"}
```

`paths` 是全部笔迹数组，每笔为 `[颜色,点列]`。坐标系 1000×600，左上角为原点，向右、向下递增。程序已把原始的线、曲线和椭圆展开为折线。保持宽高比，按实际路径长度显示第 `i` 笔（从零开始）的 `clamp(progress - i, 0, 1)`。上例第一笔画到 52%，第二笔不可见。后续尚未显示的点不能提前画出。

撤销、清屏、换题都按新数组替换，允许长度和进度回退。猜中或超时后，`progress` 冻结，`timer` 变成答案文本，`round` 变成结果。禁止按旧计时器补完剩余笔画。`timer` 始终按字符串显示，不能用于决定口播。

`sheet` 存在时是整张桌面画板的 JPEG Base64 裸串，需加 `data:image/jpeg;base64,`。它可能包含已审核的头像。没有新 `sheet` 或收到清屏指令时撤掉旧图，异步图片解码完成前再核对版本，防止撤回后重新出现。

## 4　头像分档与撤回

[程序](../tools/BlueLesson/stage/program.py) 处理报名、审批、打分和撤回。[tier_screen.py](../tools/BlueLesson/stage/tier_screen.py) 在启用 `--tier-screen` 时另开本机服务，未指定端口时使用 17653。由该服务同源页面读 `GET /state`，浏览器主场景与它的端口不同。若要由一个页面接收，需后台转发公开快照。不要绕过同源校验、读取 `/private`、发送控制请求或自行抓头像。

```json
{"rev":"000000000000000a","visible":true,"stage":true,"items":[{"id":"sample-card-a","tier":"顶级","image":"data:image/webp;base64,…"}]}
```

上例图像为缩写。样例文件里有可解码的纯色 WebP。`id` 是本场随机卡片标识，不包含用户身份。`tier` 仅可取 `夯`、`顶级`、`人上人`、`NPC`、`拉完了`。`image` 是已去元数据、最长边不超过 256 像素的缩略图。`stage` 表示舞台管理分档，`visible` 决定能否显示。

```json
{"rev":"000000000000000b","visible":true,"stage":true,"items":[]}
```

第二次快照里缺失的卡片立即删除，不播放保留头像的淡出动画。相同 `id` 改档则移动，同档换图则更新。`visible=false`、换出节目、断线时清空可见内容和引用。`rev` 是不透明的版本串，不按大小排序。串行轮询，可带 `X-Tier-Revision` 请求头，`204` 表示没变。请求失败后先隐藏，再无条件拉取最新状态。

观众发“撤回”“取消报名”“不评了”会触发后端撤回。不能从弹幕文字推断删除哪张卡，不能要求显示名唯一。`取消画画` 针对画稿。榜单只包含已分档项目，审批中的原图不可发给页面。

## 5　连线和 PK

**当前限制**　[pk_stage.py](../tools/BlueLesson/stage/pk_stage.py) 的 `Desk.snapshot()` 提供进程内状态。启用连线适配器时 `studio.py` 走另一条合成路径，当前 `feed` 不发送连线 JSON。模型提出的 `link` 请求、`State.view()` 中的可操作选项和邀请对象都不可作为已接通的证据。

**供 Claude 联调的草案**　建议后续由后台在显示快照上补两个字段，示例可先在本地直接喂给画面。下面的 `program` 已经接线，`call` 尚未接线。没有字段时保持原布局，不显示假的连线或分数。

```jsonl
{"program":"talk","call":{"phase":"linked","audioReady":true}}
{"program":"talk","call":{"phase":"battle","audioReady":true}}
{"program":"talk","call":{"phase":"linked","audioReady":true}}
{"program":"talk","call":null}
```

- `program` 取 `Program.scene`，四节目模式下有 `talk`、`draw`、`portrait`、`outro`。连线和 PK 是杂谈中的两种状态，休息由 `notice` 表达。不要用标题、台词或 OBS 目标场景推断节目。
- `call` 为空时撤掉连线层。`phase` 来自已确认的状态。`audioReady` 由 `Desk.media_ready()` 判断收到新鲜声包且累计不少于 4800 个样本，只表示本地收音就绪。无需等待对方视频。没有比分、倒计时或录音 URL。
- 这份草案只传状态。远端声音由媒体通道处理，画面不能再播放一份或把混音回送给对方。不能把平台 UID、候选名单、会话 ID、原始语音或私聊交给画面。

| 进程内 phase | 画面语义 |
| --- | --- |
| `idle` | 没有通话，收起连线层 |
| `incoming` / `outgoing` | 收到邀请 / 等待接听，不提前展示对方身份 |
| `joining` | 等连接确认 |
| `linked` | 正在连线，可进入 PK，也可由 PK 回来继续说话 |
| `ending` | 等待进入或结束 PK 的回执，保持上次确认的状态，不宣布胜负 |
| `battle` | PK 已确认，保留连线声音 |
| `leaving` / `closed` | 正在挂断 / 已结束，移除对端内容 |
| `fault` 或取不到快照 | 隐藏不确定的状态，不宣布成功或失败结果 |

本地模拟可能直接从 `linked` 转 `battle` 再转回 `linked`。[平台适配器](../tools/BlueLesson/stage/pk_bridge.py) 会等回执。画面按最新状态渲染，即使中间帧被丢弃也能还原。

## 6　音频同步与回执

保留单一音频消费者。二进制消息和 JSON 文本共用 WebSocket。旧音频为偶数字节的 24 kHz 单声道有符号小端 PCM16，空包停止旧语音。流式包以 ASCII `XSP2` 开始，总长为奇数，其后为 `op:u8`、`id:u32le`。不能只用头四字节判断流式包。

| op | 其余字段 | 含义 |
| --- | --- | --- |
| 8 | 无 | 开始一条新语音，旧 ID 不得抢回播放 |
| 9 | `offset:u32le, bytes:u32le, pcm:bytes` | 从第 offset 个样本起追加 bytes 个字节 |
| 10 | `totalSamples:u32le` | 合成结束，等待实际播放完成 |
| 11 | 无 | 取消指定语音 |

页面按实际播放回传裸文本 `STUDIO_VOICE <id> <status> <tick> <played>`。`tick` 为音频时钟秒数乘 24 后向下取整，`played` 是该条实际播放的样本数。状态有 `start`、`progress`、`buffering`、`played`、`cancelled`、`timeout`、`error`。只有播完才报 `played`。卡顿时可丢旧画面，不丢音频包，不用字幕时间假装播完。

## 7　离线验收

1. 读取 `feedUi`，第一帧有字幕、弹幕和礼物。重复同帧不能多出一条弹幕。第二帧保留弹幕并清空旧字幕与礼物。
2. 第三帧切桌面，礼物出现在弹幕区。第四帧猜中时半笔冻结。第五帧暂停，旧画纸不可见。
3. 读取 `tierState`，先上榜再撤回，模拟延迟解码也不能让头像重新出现。
4. 单独读取 `proposed`，依次验证收到邀请、接通、PK、返回连线、挂断。以上只验证模拟数据，不代表平台已接通。

回归代码见 [test_screen_contract.py](../tools/BlueLesson/stage/test_screen_contract.py)、[test_tier_screen.py](../tools/BlueLesson/stage/test_tier_screen.py)、[test_pk.py](../tools/BlueLesson/stage/test_pk.py) 和 [test_live_pcm.js](../tools/BlueLesson/stage/web_scene/test_live_pcm.js)。不需要真实账号或开播。
