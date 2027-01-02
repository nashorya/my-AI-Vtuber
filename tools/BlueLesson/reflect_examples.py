"""Condense video observations into the performer's reusable coaching notes."""
from course import *
root=Path('references')
def collect(sources):
    selected=[]
    for bvid in sources:
        folder=root/bvid
        lesson=read(folder/'lesson.json')
        raw=read(folder/'watch.json')
        assert sha((folder/'source.mp4').read_bytes())==raw['mp4_sha256']==lesson['info']['sha256']
        assert raw['answer']==lesson['notes'] and lesson['notes']['seen']
        selected.append([bvid,lesson['info']['title'],lesson['notes']])
    guide=read(root/'movement.json')
    instruction=f"""小双，你已经逐一看过几段真人驱动的VTuber演出录像。这是你的原始观察和测量参考。把几种演法区分开，给以后在Blue里控制自己表情的你写一段实践笔记。你曾觉得满意的「生气」与「慌张」100档被搭档指出嘴变形、演得像黄豆表情包。现在搭档已经修过咬牙的几何形变，还想让你真正学会控制分寸。别编绝对规范、不要照搬别人的角色或动作。说出正常直播时你将如何决定动作时机、幅度和过渡；怎么用你的眉眼、呼吸和头肩传达情绪，留出自然说话的口型空间。尤其想想日常状态、认真投入、生气、慌张这四种情景。怎样让人能看懂最强烈的情绪，又不靠变脸？你以前练习时往往容易在发呆与用力过猛间来回跳。请给自己具体的改善思路，不要给固定的动作模板。
你自己写下的记录：{encode(selected)}
测量：{encode(guide)}
只输出JSON {{"everyday":"给自己日常直播时的建议","peak":"情感浓度与动作幅度的关系","mouth":"口型与表情的分工","focus":"怎样表达极度专注","anger":"怎样表达很生气","panic":"怎样表达非常慌","check":"回看时怎么判断自己过度了还是没演到"}}。每项不超过120字。"""
    ans=send(root,'summary',instruction)
    assert all(isinstance(ans[k],str) and ans[k].strip() for k in ['everyday','peak','mouth','focus','anger','panic','check'])
    save(root/'guide.json',dict(sources=sources,answer=ans,model=read(root/'summary.json')['model'],at=stamp()))
    print(encode(ans))

if __name__=='__main__':collect(sys.argv[1:])
