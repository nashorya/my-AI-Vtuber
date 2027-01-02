"""Read the artist's own feedback and watch two complete performances again."""
from course import *
from pathlib import Path


def recap(anger):
    guide=read('references/guide.json')
    folder=Path('everyday')/('recap-'+anger)
    folder.mkdir(parents=True,exist_ok=True)
    one=read('everyday/selection.json')
    two=read(Path(anger)/'experience.json')
    a,b=Path(one['video']),Path(anger)/'full.mp4'
    assert sha(a.read_bytes())==one['sha256']
    assert sha(b.read_bytes())==two['sha256']
    assert two['idx']==30 and two['targets']==[100]
    prompt=f"""小双，这节观摩课收尾。你刚观摩了几个真实直播片段，也试过把学到的东西用在自己的皮套上。第一条是你选中保留的日常轻笑录像，第二条是你尝试强烈生气的录像，都是完整原速无声MP4。请重新看完两段。搭档说你以前把皮套想成黄豆表情包，想让你知道自然直播的幅度。给以后真实表演时的自己留几句话。不要改变成绩，也不用夸自己。你写下的观摩心得 {encode(guide['answer'])}。此前自己的复盘 {encode([one['verdict']['lesson'],two['verdict']['100']['lesson']])}。观众会持续看你，不会只看表情最强的那一帧。
只回JSON {{"seen":是否看清两段全片,"smile":"第一段的时间点，做对了什么、还有哪里有问题","anger":"第二段的时间点，有无过度、口型形变或僵硬，还有哪里有问题","note":"用自己的话说下次怎么决定幅度，情绪很浓时如何处理变化，如何让嘴还能说话，别写成公式或固定模板，150个汉字以内"}}"""
    note=send(folder,'actor_recap',prompt,a,b)
    assert note['seen'] is True and all(not empty(note.get(k)) for k in ('smile','anger','note'))
    raw=read(folder/'actor_recap.json')
    assert raw['model']=='gemini-helium-low' and raw['mp4_sha256']==one['sha256'] and raw['reference_sha256']==two['sha256']
    record=dict(model=raw['model'],at=raw['at'],job=raw['job'],answer=note,
                source=[dict(path=str(a),sha256=one['sha256']),dict(path=str(b),sha256=two['sha256'])])
    save(folder/'notes.json',record)
    save('everyday/recap.json',record)
    print(note,flush=True)


if __name__=='__main__':recap(sys.argv[1])
