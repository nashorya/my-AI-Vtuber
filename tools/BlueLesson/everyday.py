"""An ordinary listening reaction after watching the VTuber excerpts. No speech or stream."""
from course import *
from blue_mesh import MESH_REVISION
from from_observation import reference_review,body_feedback
from trajectory import displacement

def practice():
    home=Path('everyday')
    home.mkdir(exist_ok=True)
    book=read('references/guide.json')
    samples=book['sources']
    previous=None
    model=None
    for n in range(1,13):
        folder=home/str(n)
        folder.mkdir(exist_ok=True)
        ref=Path('references')/samples[(n-1)%len(samples)]
        movie=ref/'source.mp4'
        old=previous/'full.mp4' if previous else movie
        coaching='附件是你看过的主播参考原片。'
        if previous:
            coaching='第一个附件是你上一次完整表演，第二个是看过的主播片段。请看完后调整自己的动作。上一次你给自己的反馈为'+encode(read(previous/'experience.json')['verdict'])
            dx=displacement(old,1,read(previous/'context.json')['seconds'])[0]
            coaching+=body_feedback(previous)
            coaching+=f"""上一版的写入参数 {encode(read(previous/'experience.json')['plan']['50']['keys'])}。实测整个头发上部横向中心相对第一帧的位移，每半秒以像素记录为{dx}。若上次反馈完全没动却实际有位移，说明那些动作在原速画面里不够明显。你原先说只歪一度以内适合真人面捕，那是你的猜测。Blue 的数值和人的角度不相等。你看过的两个片段按脸宽折算，普通半秒内的位移约3至6像素，较明显的反应可以在半秒内移动11至27像素，有时还会更大。可前后高低移动或旋转，不必每半秒都动。AngleX几乎不产生横移，BodyAngleZ从-10到10差约90像素，PositionX从0到0.1差约24像素。注意在两个相邻关键帧之间，整个间隔都在插值，眨眼或闭眼前后如果没有给出睁眼的时间点，眼睛就会慢慢闭上又慢慢打开。"""
        prompt=f"""小双，我们用一段日常直播反应检验你学到的分寸。{coaching} 不要照搬他人的人物造型、身份或具体动作。你给自己写的心得是 {encode(book['answer'])}。
你在读一条观众的弹幕，读到一半才看懂他在开玩笑，忍不住有点想笑，然后把注意力自然移回观众。你没有说话。给你8到10整秒，演一段自然、连贯、可以在直播聊天中真实出现的反应。放松状态也有生命感，主要反应要看得出来且收得回来。别演成夸张表情包，不用手势、道具、字幕、特效或人为运镜。没有台词与口型任务，不要让嘴部代替所有情绪。具体取舍由你自己决定，不要替换成预设动作。
直接写关键帧数值，最多16个，至少3个。首帧0毫秒，各点间隔至少80毫秒，不能超过你选的时长，没写的值延续，末尾没有自动复位。参数[最小、最大、初始、作用] {encode(controls)}。FaceRed/Green/Blue为脸部乘色，1为原色。给自己的情绪浓度选一个0到100的值。JSON以"50"作为此练习的索引，只回JSON：
{{"50":{{"intensity":你选的情绪浓度,"seconds":时长整秒,"framing":"upper或close","intent":"你想试什么，原因","keys":[{{"ms":毫秒数,"参数名":参数值}}]}}}}"""
        prompt+=FACE_NOTE
        for j in range(4):
            role='actor'+(str(j)if j else '')
            plan=send(folder,role,prompt,old,movie if previous else None)
            try:
                time_s,framing=timing(plan,[50],'upper')
                compile_plan(plan,[50],True,time_s)
                if time_s<8:raise ValueError('请至少演8整秒')
                break
            except ValueError as e:prompt+='\n格式修正 '+str(e)
        else:raise ValueError('invalid')
        # Keep a cached render tied to the version that actually made it.
        if not (folder/'full.mp4').exists():
            save(folder/'context.json',dict(hold=True,seconds=time_s,framing=framing,mesh_revision=MESH_REVISION))
        if model is None:model=boot()
        clip=render(model,folder,plan,[50])
        slow_review(clip)
        reply=send(folder,'review',f"""小双，完整回看你刚才的{time_s}秒Live2D表演，第一条是原速无声视频，第二条是全程四倍慢放，仅用来核对短动作。先独立说你从画面里看出了什么，再判断能否作为日常直播中读懂观众玩笑、轻轻一笑再继续看弹幕的自然反应。按你观察的真人驱动的主播在普通聊天时的幅度判断。嘴形变形、像表情包、反应看不懂、回落生硬或全程呆滞时应重练。只能依据你看到的动作，自己决定是否满意。只回JSON {{"seen":是否看清完整录像,"evidence":"原速时间点，哪些地方动了，哪里保持稳定","mouth":"口型是否自然","satisfied":是否满意,"lesson":"你对幅度的判断和下一次怎么调整"}}"""+reference_review(book['answer'])+guide(clip,plan,[50],time_s),clip)
        result=read(folder/'review.json')
        assert result['mp4_sha256']==sha(clip.read_bytes()) and result['slow_sha256']==sha((folder/'slow.mp4').read_bytes())
        assert result['model']=='gemini-helium-low'
        assert reply.get('seen') is True and type(reply.get('satisfied')) is bool
        assert all(not empty(reply.get(k)) for k in ('evidence','lesson','mouth'))
        rec=dict(video=clip.as_posix(),sha256=result['mp4_sha256'],source=ref.name,verdict=reply,plan=plan,actor=role,at=result['at'])
        save(folder/'experience.json',rec)
        print('ordinary',n,reply,flush=True)
        if reply['seen'] is True and reply['satisfied'] is True:
            save(home/'selection.json',rec)
            Path('/workspace/shared/downloads/Blue-Everyday.mp4').write_bytes(clip.read_bytes())
            return
        previous=folder

if __name__=='__main__':practice()
