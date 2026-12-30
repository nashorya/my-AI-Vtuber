# 小双的情绪语音

当短时主持进程选用 `HER_STAGE_TTS=moss` 时，Blue V3 主持和画画共用 `moss_voice.py`。未指定语音提供方时沿用 Fish `voice_note`。私有音色只需配置一次。舞台使用已有表演的情绪，以及动作库强度除以 100 再乘本次权重得到的语音强度。直播模型沿用原来的动作决策，不必给每句话手写停顿。旧客户端没有情绪数据时使用中性表达。

## 从程序调用

下面的调用适用于异步 HTTP 客户端。请把 `moss_voice.py` 和 `voice_expression.py` 放在同一目录下。直接调用需要 Python 3.11 以上、httpx 和 FFmpeg。一个客户端可以供多次合成复用。

```python
import httpx
from moss_voice import MossVoice

async def example():
    async with httpx.AsyncClient() as client:
        voice = MossVoice.from_env(client)
        return await voice.synthesize(text="你看窗外，刚才还在下雨呢。", emotion="开心", intensity=0.7)
```

- 输入为单句纯文本，最多 100 字符。强度为 0 到 1，默认 0.6。强度 0 时使用中性表达。
- 可直接用 Blue 的 36 种中文情绪。代码把它们归为 11 组，分别是 neutral、focused、gentle、happy、playful、shy、surprised、curious、upset、sad、angry。中文混合情绪也有对应关系。
- 语气由本地适配器控制。它根据分句标点、句末语气、语速和均衡调整表达。不会把情绪标签、动作名或强度读出来。强度代表参数变化幅度，主观听感可能没有严格的线性关系。
- `moss-tts-2.0-pro-preview` 接收语言、音色 ID 和待合成文本，使用 PCM 流式接口。当前舞台收齐单句后转换成 24 kHz、单声道、16 位有符号小端 PCM，再交给现有的 PCM 或 Opus 传输。最长 30 秒。不承诺首包即可播放。
- 若要只看请求准备结果，可调用 `plan(text, emotion, intensity, bank=VoiceBank("local-placeholder"))`。不要记录包含真实音色 ID 的请求正文。

## 舞台配置

直播端启动时，服务器从原先的 /etc/her/main.env 和可选的 /etc/her/stage-voice.env 读取设置。未配置时使用原来的 Fish。只有显式设置 HER_STAGE_TTS=moss 才会启用 MOSS。密钥和音色 ID 留在服务器，客户端不给出任何密钥。

| 变量 | 用途 |
|---|---|
| HER_STAGE_TTS | fish 或 moss |
| MOSS_API_KEY | 同一账户的 API 凭据 |
| MOSS_VOICE_ID | 选择私有音色「小双·自然杂谈 V3」 |
| MOSS_VOICE_ID_SOFT | 可选，温柔和难过对应的轻声音色 |
| MOSS_VOICE_ID_SHY | 可选，害羞对应的参考音色 |
| MOSS_VOICE_ID_HAPPY | 可选，愉快、调皮和惊讶对应的参考音色。活泼 V2 在本次测试中偏尖，建议留空 |

建议先仅配置 V3。可选的情绪音色只在强度达到 0.55 时启用。没有设置时使用相同的 V3，保留情绪控制。启动时选择了 MOSS 却缺少必要配置时会停止并报错。计费请求失败不会自动换模型或再次提交。正式切换前需在服务器独立彩排验证授权、网络和延迟。回退时把 HER_STAGE_TTS 设为 fish 并重开舞台会话，聊天服务不受影响。

## 验收范围

在 stage 目录运行 `python -m unittest test_moss_voice test_stage_link` 可验证映射、请求、PCM 处理、双编码和 SSH 助手。MOSS 试听使用账号内的 MCP 授权合成，HTTP 流和 Windows 播放链路用真实音频回放测试。Windows 真机和服务器长期 API 凭据尚未联调。
