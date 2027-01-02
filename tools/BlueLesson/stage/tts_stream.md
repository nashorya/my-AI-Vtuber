# 小双的流式语音出口

这一层把一整句或多句组成的一次发言交给 Drama 3。模型可以听到上下文，播放端可以在后面部分仍在合成时收到第一块音频。单段调用 `synthesize_stream`，一段包含多个情绪时调用 `synthesize_passage_stream`。原有的 `synthesize` 和 `synthesize_passage` 等流结束后返回完整字节，沿用原来的调用方式。默认语音渠道由主持服务选择。

## 交给播放端

```python
from contextlib import aclosing

async def forward(voice, text, write_pcm, *, emotion, intensity, previous=None):
    stream = voice.synthesize_stream(
        text, emotion, intensity, conversational=True, previous=previous
    )
    async with aclosing(stream):
        async for pcm in stream:
            await write_pcm(pcm)
```

每块是单声道、24 kHz、16 位小端 PCM，最多 4096 字节。按 `len(pcm) // 2` 累加样本计数，不能假定一次网络读取正好包含一帧。一次会话内要连续消费同一条语音。一次迭代成功结束后才可确认生成完整，只有播放器的实际回执可以确认本机播完。发生异常或取消时，丢弃当前句未播放的部分，不得从头重播。上一句的衔接参数仍只使用已开口的情绪、强度和时间间隔。

Fish 云端沿用已配置的私有音色和单请求策略。首次数据到达后先检查是否误收 WAV 等容器，把跨 HTTP 分块的半个采样留到下一块。可选的 `on_first` 是同步无参回调，仅表示可以向下游发送首块 PCM。这一时刻可能还没有可听见的声音。

## 可选的本机 L4 工作进程

准备已安装 `faster-drama3==0.1.0`、libsamplerate 和已下载 Drama 3 Q4_K 的 Linux CUDA 工作机。使用原试听包解压后的私有 `recipe` 目录，其中 `refs.json` 有参考语音的校验值和转写，`refs` 子目录包含 `v3.wav`、`playful.wav`、`hushed.wav`。可选参考按下表命名，均为同一角色的原声片段。存在于清单中的条目均核对转写格式、音频格式和哈希，损坏的参考会阻止启动。参考文件仅在工作机读取，切勿放进代码仓库或 Windows 公开安装包。

```python
from tts_l4 import open_l4

async def run_worker(private_recipe_directory, serve_requests):
    # 在 GPU 工作进程准备阶段执行一次。加载模型及注册参考是同步操作。
    with open_l4(private_recipe_directory) as voice:
        # 工作机自己的异步服务负责调用。所有预热样本都丢弃。
        warmup = await voice.prewarm()
        await serve_requests(voice)
```

`serve_requests` 表示调用方的服务循环。此适配器不申请 GPU、分配实例或开放端口。一个进程只加载一个解码会话，服务端应逐句调度并让已经取消的会话先释放。每种参考组合只预热一次。旧音库保留三组或五组，完整音库预热十一组。缺少部分可选参考时仅预热实际存在的组合。再次调用 `prewarm()` 返回已有计时结果。

### 小双如何决定语气

- 选用 Colab L4 时，默认沿用 Blue 表情对应的情绪，强度为表情强度乘以表演权重。选择日常或者强度为零时使用自然说话的基线。
- 小双可在一次发言中返回两到三步 `voice_arc`，比如先惊讶、再俏皮。每步仅允许情绪和 0 到 1 的强度。语音任务只发一份正文，整体合成和流式接收。转折时间由模型理解，没有逐字对齐保证。非法字段会使整段转折回退到表情方案。上一句已经开始播放时，下一句参考上一句的收尾情绪。
- 每次合成固定第一段为日常 V3。日常或强度低于 0.25 时只用 V3。其余场景按主情绪选一段附加原声。多步转折取强度最高的一步，同强度取最早的一步，其他情绪保留在表演提示里。全句最多两段参考，不会自动加笑声。
- 不改变原有云端 Fish 和 MOSS 的调用。主持服务的模型选择不变。现场只在 Colab L4 模式向主持模型提供 `voice_arc` 说明。

| 主情绪 | 第二段参考 | 旧音库缺少此项时 |
|---|---|---|
| 俏皮 / 好奇 | `playful.wav` / `hushed.wav` | 必需 |
| 开心 / 惊讶 | `bright.wav` / `startled.wav` | 仅 V3 |
| 害羞 / 委屈 / 难过 | `shy.wav` / `upset.wav` / `sad.wav` | 轻声 |
| 温柔 | `gentle.wav` | 轻声 |
| 专注 | `focused.wav` | 仅 V3 |
| 生气 | `firm.wav`（严肃提醒） | 仅 V3 |

例如，委屈 0.55 → 开心 0.78 → 害羞 0.56 使用 V3 和明快。若末段害羞提到 0.83，则改用 V3 和害羞。两种情况都只合成一次。

```json
{"text":"等一下，我才画了一个圆。你们怎么就认出来是土豆了？","voice_arc":[{"emotion":"惊讶","intensity":0.54},{"emotion":"俏皮","intensity":0.8}]}
```

| 表演 | 强度示例 | 参考顺序 | 温度 | top_p | 收藏依据 |
|---|---|---|---:|---:|---|
| 日常 | 默认 | V3 | 0.70 | 0.70 | 小鸟 A |
| 俏皮 | 0.60 | V3、俏皮 | 0.70 | 0.70 | 兔子 D、土豆 N1 |
| 俏皮 | 0.80 | V3、俏皮 | 0.85 | 0.82 | 兔子 S1 |
| 好奇 | 0.60 | V3、轻声 | 0.85 | 0.82 | 云朵 S1 |
| 好奇 | 0.90 | V3、轻声 | 1.04 | 0.94 | 小鸟 O1 |

这些是保留的采样设置，其他强度在设定点之间插值。默认种子 17，top_k 为 30。强度影响提示、参考和采样，无法保证音高或主观感受随强度线性变化。

## 复测

在 `tools/BlueLesson/stage` 下执行。回放只需 Python 与 libsamplerate，不加载模型。

```bash
python -m unittest test_tts_stream test_tts_l4 test_drama_voice
python tts_replay.py /path/to/unpacked-lab --favorites /path/to/XS-L4-Favorites.json
```

回放器读取 `wav` 和 `timing` 子目录，或直接读取包含合成 WAV 与同名 JSON 的工作目录。按原始回调边界投喂，不等待实时时间。它对比逐块输出与整段高质量重采样，检查收藏配置，测量本机线程交接和重采样的开销。该数字排除了 GPU 推理、网络和推流，不代表观众端延迟。


## Colab 开播前的只读检查

在保存了本人登录的云电脑上，使用安装 google-colab-cli 的 Python 执行 `python -I colab_preflight.py`。脚本仅请求账户用量、当前运行时列表与公共 API 运行时列表。它不会启动、重试申请、连接或删除实例，也不会修改 API 设置。余额与费率属于整个账户。

命令退出码 0 只代表完成盘点，不能作为启动直播的授权或就绪信号。资格字段 `l4_eligible` 无法验证机器是否有库存。即便发现 L4，状态也只到 `L4_ASSIGNED_UNVERIFIED`。还要在对应机器上核实实际卡型、模型加载、预热回执和到 Windows 的音频通路。若状态为 `CHECK_ACCOUNT`，请先检查各列表是否一致和是否仍在计费，尤其不要在一次申请超时后盲目发起第二次申请。若公共 API 返回 `SERVICE_DISABLED`，这只说明该调用路径目前不能用，隧道路径需分别判断。

## 2026-12-31 分配故障记录

安装的 google-colab-cli 0.8.1 通过旧的 /tun/m/assign 分配运行时。此前多次在约 30 秒后收到 HTTP 503 页面，客户端等待上限放到 48 秒后仍然出现。网页曾经拿到 L4。只读检查能正常读取余额、资格和实例，不能仅凭 503 认定账号掉线或 GPU 已经分完。服务器何时有库存无法由这些日志推知。

- [官方仓库的 L4 同类报告](https://github.com/googlecolab/google-colab-cli/issues/282) 描述了命令行失败而网页成功。
- [分配超时后仍生成计费实例的报告](https://github.com/googlecolab/google-colab-cli/issues/398) 说明再次申请前必须对账。不能因 503 就标记为“没有机器”。
- [对账补丁](https://github.com/googlecolab/google-colab-cli/pull/399) 和 [公开 API 迁移](https://github.com/googlecolab/google-colab-cli/pull/260) 在检查时仍为打开的 PR。原默认项目读取 v1beta/runtimes 返回 HTTP 403 SERVICE_DISABLED。指定已启用 Colab API 的配额项目后，运行时列表与异步创建均已实测成功。

自主开播前保留现有用户授权和空闲检查。需要 L4 时，先记下已存在的实例，再申请一次。响应不确定时核对新增实例、申请标识和实际卡型，归属不明时不要重复申请或删除。只有模型及本次启用的所有参考组合均预热成功，Windows 能播放测试包并回传实际采样数，才能报告语音就绪。未确认时推迟开播。结束后只释放本任务所创建的实例并复核费率。诊断脚本仍然只读。选择 [按场借卡](COLAB.md) 后，工作站通过控制器申请、预热及归还。已经验证 Linux 接收语音及正常归还，尚缺 Windows 播放回执。

## 夜航实际播放链路

服务端与桌面端都声明 PCM V2 后，已勾选 Drama 3 的整次发言可以边生成边传输。通过原有 SSH 连接发送分块，每块都有采样偏移。播放端保持单调的语音编号，遇到间隙保留位置，取消后丢弃迟到包。声卡时间线上 24000 个采样对应 1 秒。结束包只报总点数，播放确认还须等消费完毕。老应用、MOSS、Opus、监听和单独连线模式保留原兼容路径。

- first_pcm_s 由短时进程记录，first_packet_s 和 first_audible_packet_s 由客户端收到数据时记录。
- first_sound 表示主持时钟观察到播放器已消费首个过阈值采样。played_samples 记录已经完整消费的点数。本机播放确认无法证明推流平台已经交付。
- 口型按已消费采样的能量更新。供应商未提供字级时间戳，字幕按句长和播放进度近似分段。
