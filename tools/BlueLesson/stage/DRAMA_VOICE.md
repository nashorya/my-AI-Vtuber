# 小双的 Drama 3 情绪语音

## 直播控制台

在 Windows 夜航控制台的「连接设置」中选中「Drama 3 情绪语音」并保存，下次启动主持会话时生效。原有设置默认不勾选。取消勾选即可恢复服务器默认模式。切换只影响这台控制台建立的临时主持进程，聊天语音条、主脑和默认设置都不变。离线音画压测使用预录素材，不调用合成。

直播端把经过校验的 Blue V3 动作编号和混合权重转换为情绪与强度。比如动作库的 07-80 是「愉快」80，权重 0.9 得到强度 0.72。主持和画画使用同一个转换函数。没有表情的台词使用自然语气。动作库里陌生的情绪回到自然语气，单独调用时未知情绪则报错。字幕与记忆只使用原始台词。

## 连续接话

新版控制台启用 Drama 3 时，杂谈、画画和连线共用 Presenter。小双只选台词、表演编号和权重。程序计算强度，语音服务在日常元气目标 70 上叠加情绪变化。70 表示表演意图，不对应固定基频、音量或服务端数值参数。开心、调皮都不会自动要求笑出声。合成仍有自然波动。

每个主持实例各自维护上一句的播放状态。已开口且正在播的台词可供下一句预合成。已播完的台词按播放结束到新合成请求的间隔减弱影响，满 6 秒重置。6 秒是本次试用值。切换节目、场控清空、静音或中断时，原台词失效。未播放的候选、合成失败和过期的台词都不会成为下一句的参考。上下文只传情绪、强度和间隔，不传之前的台词、音频和观众身份。等待期间若台词被撤回，已有的合成请求不会重发。

下一句的目标由本句情绪决定。相邻情绪接近时直接说，差异较大时用起句提示引导过渡。普通惊讶会减少合成文本中的感叹号，保留问句与屏幕原文。每次回复仍只调用一次 Drama 3。服务端只知道上次表演目标，无法保证实际声线一致。程序不会为凑齐一段台词而推迟弹幕回复。

其他客户端需要逐句接话时，可在自己的播放器保存播放回执。下面是使用同一语音实例模拟先后收到两句文本的最小示例。播放器的 play_until_finished 需要在音频实际播完后才返回 True，中断时返回 False。切换会话时清空 previous 和 ended。

```python
import time

async def conversation(voice, incoming, play_until_finished):
    previous, ended = None, None
    async for text, emotion, intensity in incoming:
        context = None
        if previous is not None:
            context = dict(previous, gap_ms=round(1000 * (time.monotonic() - ended)))
        pcm = await voice.synthesize(
            text, emotion, intensity, conversational=True, previous=context
        )
        if await play_until_finished(pcm):
            previous = dict(emotion=emotion, intensity=intensity)
            ended = time.monotonic()
        else:
            previous, ended = None, None
```

已经写好的同一次发言，也可调用 `voice.synthesize_passage(lines, previous=context)`。传入 1 至 6 句，总长最多 120 字。每项含 text、emotion 和 intensity，需要轻笑时才为其中一句开心或调皮台词指定 `chuckle=True`。整段合成允许服务端提前处理句尾。跨弹幕的实时路径只使用当下收到的发言，不会把将来的台词拼进去。

## 原有单句调用（默认兼容模式）

把 `drama_voice.py` 与 `voice_expression.py` 放在同一目录下，使用 Python 3.11 或更新版本和 httpx。凭据和音色 ID 在服务端提供，调用者只传台词、情绪和强度。

```python
import httpx
from drama_voice import DramaVoice

async def example(api_key, voice_id):
    async with httpx.AsyncClient() as client:
        voice = DramaVoice(client, api_key, voice_id)
        pcm = await voice.synthesize("你这么一说，我倒是想起来了。", "开心", 0.78)
        return pcm
```

- 一次传入 1 到 100 个字符的纯文本。输出是无文件头的 24 kHz 单声道 16 位小端 PCM。直播端收齐整句后通过 PCM 或 Opus 发送。`voice_host.py` 在 `synthesize_line` 完成后才用 `pack_voice` 打包。实验中的流式首包指标不代表夜航端到端开口延迟。
- 可使用 Blue 的 36 种情绪或下表的名称。默认情绪为 neutral。指定情绪且省略强度时取 0.6。强度为 0 或自然语气时直接合成原文。
- 其余强度按不超过 0.25、0.50、0.85、1.00 四档选用中文表演指令。强度是封装的输入。Drama 使用方括号里的自然语言指令，API 请求固定使用同一个私有音色和 drama-3 模型。表演指令也占用输入字节。可以用 `plan(text, emotion, intensity)` 预览，字段 text 为原文，spoken 为提交给合成引擎的文本。
- 合成存在随机性。相同请求仍可能产生不同笑声、气声、语速和停顿。若要求逐字一致，建议先用强度 0 试听。可重播已保存的音频以精确复现。
- 服务器可用 HER_STAGE_TTS=drama-3 单独启用。Windows 选择开启时，只对当前主持进程指定模型，并检查服务端是否确认情绪功能。未启用时保留默认 fish 和原有 moss 选择。单次合成失败时无自动切换或重复付费提交。
- 在 stage 目录运行 `python -m unittest test_drama_voice test_voice_continuity test_moss_voice test_stage_link`。控制台设置测试在 harbor_app 目录执行 `python -m unittest test_desk`。

## 原有单句调用的情绪映射

| 情绪 | 中文示例 | 强度 0.78 的表演指令 |
| --- | --- | --- |
| neutral | 平静 普通 自然 悠闲 日常 | 原文 |
| focused | 专注 | 专心梳理，突出重点 |
| gentle | 温柔 轻声 依恋 安心 如释重负 担心又安慰 舍不得又满足 | 像在哄朋友，轻柔又耐心 |
| happy | 开心 愉快 高兴 感激 兴奋 期待 得意 | 忍不住开心地笑了，语调轻快 |
| playful | 调皮 憋笑 俏皮 不服气又佩服 | 憋着笑逗对方，故意停一下 |
| shy | 害羞 尴尬 害羞又开心 嘴硬又心虚 | 脸红又害羞，稍微迟疑，越说越轻 |
| surprised | 惊讶 惊喜 恍然大悟 慌张 | 突然惊喜，开头一顿，后面语速加快 |
| curious | 好奇 困惑 怀疑 紧张又好奇 | 很好奇，期待对方接话 |
| upset | 紧张 担心 委屈 无奈 不满 | 担心又不安，语气犹豫 |
| sad | 难过 想念 失落 悲伤 | 强忍难过，语速放慢，尾音沉下去 |
| angry | 生气 愤怒 | 压着怒气，一字一句地说 |
