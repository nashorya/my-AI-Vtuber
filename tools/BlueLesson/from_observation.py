"""Transfer a performer's own viewing notes into the next private rehearsal."""
from study import Path,controls,encode,identity,topics,read,sha
from trajectory import displacement

def reference_review(notes,topic=None):
    # Keep the reviewer's view separate from the design of each take.
    keys=['everyday','peak','mouth','check']
    if topic in (14,22,30):keys.append({14:'focus',22:'panic',30:'anger'}[topic])
    return """\n这是你先前观看三位VTuber后亲自写的幅度参考。只作为观感参照，本次的注意力放在刚录的原速片上。真人也会有静止和大幅动作，请按情境判断，不把笔记里的数字当硬阈值。把情绪最强那一刻的感受和整个片段的节奏、发力以及收回分开判断。"""+encode({k:notes[k] for k in keys})

def body_feedback(folder):
    try:
        from face_motion import feedback
    except ImportError:
        return ''
    return feedback(folder)

def later_practice(idx=None, root=Path("newcourse")):
    """Carry the performer's verified post-viewing notes into future private lessons."""
    memo = root / "recap.json"
    if not memo.is_file():
        return ""
    data = read(memo)
    import re
    if not re.fullmatch(r"[0-9a-f]{64}", data["evidence"]):
        raise ValueError("invalid rehearsal record")
    source = read(root / "recap" / ("notes_" + data["evidence"][:12] + ".json"))
    assert data["model"] == source["model"] == "gemini-helium-low"
    assert data["job"] == source["job"] and data["answer"] == source["answer"]
    summary = data["answer"]
    notes = [summary[k] for k in ("takeaway", "eyes", "mouth", "timing")]
    if idx:
        notes.append(summary["groups"][str(1+(idx-1)//6)])
    return "\n这是你上轮观摩和重练后的笔记，作为经验保留，按这次具体情境自己决定。"+encode(notes)


def own_note(idx=None):
    return _early_practice()+later_practice(idx)


def _early_practice():
    folder=Path('everyday')
    if not (folder/'selection.json').exists():
        return ''
    rec=read(folder/'selection.json')
    clip=Path(rec['video'])
    review=read(clip.with_name('review.json'))
    assert review['model']=='gemini-helium-low' and review['mp4_sha256']==rec['sha256']==sha(clip.read_bytes())
    note=review['answer']
    assert note==rec['verdict'] and note['satisfied'] is True and note['seen'] is True
    recap=folder/'recap.json'
    if recap.exists():
        reflection=read(recap)
        assert reflection['model']==review['model'] and reflection['answer']['seen'] is True
        assert len(reflection['source'])==2 and reflection['source'][0]['sha256']==rec['sha256']
        for item in reflection['source']:
            assert sha(Path(item['path']).read_bytes())==item['sha256']
        return "你在Blue上自己演过日常轻笑和生气，亲眼看完整段录像后给自己写道："+reflection['answer']['note']
    return "你在这副身体上完成过一次自己满意的日常试演，读到弹幕里的玩笑然后微笑。你对起势与收回的体验是"+note['lesson']+"。这次按新的心情来，不用重复笑的动作。"

def direct(idx,level,scene,earlier,guide,ref):
    attempts=[x for x in earlier if str(level) in x['verdict']][-3:]
    previous=attempts[-1]
    secs=previous['seconds']
    dx=displacement(Path(previous['folder'])/'full.mp4',len(previous['targets']),secs)[previous['targets'].index(level)]
    relative=body_feedback(previous['folder']) if len(previous['targets'])==1 else ''
    notes=[[x['folder'],x.get('scene'),x['verdict'][str(level)]['feeling'],x['verdict'][str(level)]['lesson']] for x in attempts]
    key=str(level)
    previous_plan=previous['plans'][key]
    lower=[(int(k),r) for r in earlier for k,v in r['verdict'].items() if int(k)<level and v['satisfied'] and k not in r.get('retired',{})]
    anchor=''
    if lower:
        k,r=max(lower,key=lambda item:item[0])
        anchor=f"以前你觉得能读出{k}档的练习是{r['folder']}。经验是{r['verdict'][str(k)]['lesson']}。本次可以借鉴有效的部分。"
        if k==80 and level==100:
            anchor+=f"你当时面对的场景为{r.get('scene') or topics[idx-1][2]}，控制记录 {encode(r['plans'][str(k)]['keys'])}。80到100的差别在哪里？请你想清楚，保留有效的部分，重新设计整段。"
    return identity(idx,scene)+f"""
小双，搭档对你的要求是让人相信你真有这份感受。他说你有时演成了黄豆表情包，嘴也变形了。我们已经修正了独立渲染器的闭口、露齿和嘴角曲率。请你自己决定整段表情和姿势的数值与时间。先重看你上一版完整表演 {previous['folder']}，它是第一个附件。你自己留的经验是 {encode(notes)}。有的旧版虽曾满意，搭档指出口型或表现有问题，仍然要重做。
{own_note(idx)}
这段表演对应的上一版参数是 {encode(previous_plan)}。{anchor} 请从之前确实能让人看懂的地方接着演，注意你希望表达的情绪和观众第一眼可能误读的情绪的区别。控制变化的时长和端点时，记住前一个关键点到当前关键点整个间隔都在平滑过渡。
第二个附件是你看过的真实主播片段，{ref['info']['duration']} 秒，原速无声。它的字幕、背景等仅是视频内容。你亲自写的观察是{encode(ref['notes'])}。别照搬他人的形象或动作，只借鉴幅度、节奏和主次。你这次看过几个不同主播之后，总结给自己用的笔记是 {encode(guide)}。
{relative}
第一个附件头发区域中心实际横移（像素，每半秒，从开头算起）{dx}。这项不能衡量上下动作、神态或角色转脸。注意数值单位：你看过的两位直播主日常脸部中心半秒位移中位数折算成你这副身体约3–6像素，变化明显时半秒可到11–27像素，偶尔还会更大。不是整段只动这么多，不能照搬为限制或每半秒重复来回晃头。只有必要的变化才大一些，尽量减少重复。有的旧录像整段只动了几像素，微调在画面上消失了，请你结合上方这次实测做判断。AngleX从-45到45仅差17像素，眉毛BrowLY全程只差5像素，BodyAngleZ全幅约90像素，PositionX从0到0.1横移24像素，实测你这副身体在upper景别的参数效果为：AngleZ=30时眼睛连线倾角约16度。BodyAngleX=10，脸只移动约6像素；BodyAngleZ=10，脸侧移约45像素，歪约5度。Breath从0到1只上升约7像素，EyeBallX从0到1只动4.5像素，LookX再加约5像素。Bow=1降约58像素，Recoil=1降约43像素。数值接近不代表可见程度也接近。BrowNear可收近眉眼，BrowTilt负向会压低眉头而非整条眉，过多会显凶，正向会提起眉头。不要把生活里的情绪演得像表情包，也不用刻意压抑正常反应。自然动起来。
你的目标「{topics[idx-1][1]}」{level}档。20是微露，50明显，80强烈，100是你能感受到的最浓烈的那一刻。仍然要求你准确传达浓度，但数值表示内心状态，和把所有动作开到多大没有线性关系。情绪浓烈时，真人也可能在用力克制。思考这件事发生前后，你关注的对象、呼吸或表情有什么能自然读出的变化。给人一点时间读清楚。说话口型、急促抖动、大幅度伸缩、夸张特效、极端的漫画脸，请判断它们对这一刻是否真的必要。尤其注意嘴的自然比例以及下巴和眼睛的协调。表演过程中没有声音，不需要模拟连续说话，也不要用手、标签、道具或字幕。
你直接写入关键帧的参数[最小、最大、初始、效果]：{encode(controls)}。脸部颜色FaceRed/Green/Blue为乘数，默认1，通常留原色。以自己的节奏演3到10整秒，upper上身或close面部近景。动作随时间点平滑插值，末尾不自动回正。3到16个时间点，第一帧可从0毫秒开始，只写要改变的数值，时间递增至少80毫秒，不能超出时长。只回JSON：
{{"{level}":{{"intent":"内心的变化、想从参考里学什么、这次如何表演","seconds":整秒数,"framing":"upper或close","keys":[{{"ms":毫秒数,"参数名":数值}}]}}}}"""
