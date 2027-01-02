"""Acting journal. Ask Helium to revisit its previous attempts before the next take."""
from course import *

def reflect(idx):
    rows=[r for r in results() if r['idx']==idx]
    done=progress(rows)
    missed=[lv for lv in levels if f'{idx:02}-{lv}' not in done]
    if not missed:return
    k=str(max(missed))
    best=max((r for r in rows if k in r['verdict']),key=lambda r:r['verdict'][k]['perceived'])
    digest=[]
    for x in rows:
        for l,a in x['verdict'].items():
            if l==k or a['satisfied']:
                digest.append([x['folder'],l,x['plans'][l]['intent'][:85],a['feeling'],a['perceived'],a['satisfied'],a['lesson'][:120]])
    seconds=best.get('seconds',5)
    prompt=identity(idx)+f"""
现在先停下来给自己做一次表演复盘。附件是你给 {k} 档读到浓度最高的一次尝试的完整原片 {best['folder']}，按 {best['targets']} 档顺序各演了 {seconds} 秒。你还没满意的是 {missed}。
你当前能用的参数与原生范围：{encode(controls)}。没有手部训练。FaceRed、FaceGreen、FaceBlue 是面部整体乘色，1为原色。PositionY 和 Approach 上移或靠近时为正。眼球水平全程范围约5像素，抬低头两端在眼部只差约10像素，眉毛只有竖向移动、部分被刘海遮挡。每次可自己选3–10秒和构图。
这是你的尝试（文件名、预期档、意图、真实感受、读到的情绪浓度、满意、心得）：{encode(digest)}
请看完这段完整原片，结合历史找出一直在打转的尝试和浪费的动作。不要重新判分。要演出你会真的用的自然动作，保留严格但符合这个情境的判断，不要迎合搭档。先自己想象在这个情境里你心里说出的话、看到的情况和下一秒真实反应，再找最必要的几个可见动作。用全新的实验，避免在同两组失败表情之间循环。每个待练档提出你自己独创的一种表演方法，不要照旧套路微调。并且指出是否遇到模型本身的表达限制、哪些控制对你确实有帮助。
只回JSON，格式 {{"observation":"原片里你看到的关键证据","repeat":"最应停止重复的做法及原因","experiments":{{"档位数字":"你心里说的话和你决定如何演，哪些参数怎样配合，想让观众看到什么变化"}},"limits":"你的身体哪些地方影响表达，假如有机会补充控制，哪些真的需要？"}}。这里只是指导自己下一轮，不会改变打分，不要写参数模板或敷衍。
"""
    folder=Path('reflection')/str(idx)
    folder.mkdir(parents=True,exist_ok=True)
    clip=Path(best['folder'])/'full.mp4'
    note=send(folder,'think',prompt,clip)
    assert read(folder/'think.json')['mp4_sha256']==best['sha256']
    save(folder/'notes.json',dict(source=best['folder'],targets=missed,answer=note,at=stamp()))
    print(idx,best['emotion'],note['limits'])
if __name__=='__main__':
    for i in map(int,sys.argv[1:]):reflect(i)
