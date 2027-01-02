"""Private Blue V2 lessons. A take is a continuous MP4, never a contact sheet."""
from pathlib import Path
import json, base64, subprocess as sp, os, hashlib, time, secrets, sys, math, shlex, datetime
from blue_mesh import extra_controls,changed
def read(p):return json.loads(Path(p).read_text(encoding="utf8"))
def encode(v):return json.dumps(v,ensure_ascii=False,allow_nan=False,separators=(',',':'))
def save(path,data):
    path=Path(path)
    tmp=path.with_suffix('.tmp')
    tmp.write_text(encode(data),encoding="utf8")
    tmp.replace(path)
def stamp():return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
def sha(b):return hashlib.sha256(b).hexdigest()

cfg=read(Path(__file__).with_name('blue36.json'))
channels=cfg['params']
placement={
    'PositionX':[-.13,.13,0,'整体水平位移，正向右','0.10 约24像素'],
    'PositionY':[-.15,.15,0,'整体垂直位移，正向上','0.10 约26像素'],
    'Approach':[-.15,.18,0,'以眼睛高度为中心改变模型大小，正值靠近，负值后退','0.10 放大10%'],
}
face_color={name:[.76,1,1] for name in ('FaceRed','FaceGreen','FaceBlue')}
controls={**channels,**placement,**face_color,**extra_controls}
topics=cfg['emotions']
levels=[20,50,80,100]
remote='/var/lib/her/main/live_stage/blue36-v2'
import threading
def ssh(cmd,data=None,timeout=85):
    proc=sp.run([*shlex.split(os.environ['BLUE_SSH']),cmd],input=data,stdout=sp.PIPE,timeout=timeout,env=dict(os.environ,LANE=str(threading.get_native_id())))
    if proc.returncode:raise ConnectionError(f"ssh exit {proc.returncode}")
    return proc.stdout.decode().strip()

def install():
    runner=Path(os.environ['BLUE_RUNNER']).read_bytes()
    ssh(f'cd {remote} && umask 077 && cat > runner.tmp && chown her:her runner.tmp && mv runner.tmp runner.py',runner)

def cached_reference(reference,request):
    """Reuse a reference on the remote host. The final request is still hashed as a whole."""
    import re
    if reference and reference.with_name('watch.json').exists():
        obs=read(reference.with_name('watch.json'))
        job=obs.get('job','')
        if re.fullmatch(r'b[a-f0-9]{16}',job) and obs.get('mp4_sha256')==sha(reference.read_bytes()):
            # Send just the first video. The server restores the second from an earlier job.
            content=json.loads(request)
            assert len(content['videos'])==2
            content['videos'].pop()
            script=("import sys,json; data=json.load(sys.stdin); "
                    f"data['videos'].append(json.load(open('{job}.in'))['videos'][0]); "
                    "sys.stdout.buffer.write(json.dumps(data,ensure_ascii=False,separators=(',',':')).encode())")
            return 'python3 -c '+shlex.quote(script),encode(content).encode()
    return 'cat',request

def ask(folder, name, prompt, clip=None,reference=None):
    dest=folder/(name+'.json')
    if dest.exists():return read(dest)['answer']
    payload=clip.read_bytes() if clip else b""
    digest=sha(payload) if payload else None
    secondary=folder/'slow.mp4'
    extra=secondary.read_bytes() if clip and name.startswith('review') and secondary.exists() else b''
    if reference:
        assert clip and name.startswith('actor') and not extra
        extra=reference.read_bytes()
    secondary_digest=sha(extra) if extra else None
    tag='reference_sha256' if reference else 'slow_sha256'
    cached=list(folder.glob(name+"-*.request"))
    for old in cached:
        record=read(old)
        if record.get("video_sha256")==digest and record.get(tag)==secondary_digest and bool(reference)==bool(record.get('reference_sha256')):
            # Recover an existing request after communications loss or restart.
            prompt=record["prompt"]
            break
    key=sha(prompt.encode()+payload)[:12]
    idfile=folder/(name+'-'+key+'.request')
    if not idfile.exists():
        save(idfile,dict(id='b'+secrets.token_hex(8),at=stamp(),prompt=prompt,video_sha256=digest,**{tag:secondary_digest}))
    job=read(idfile)['id']
    print(stamp(),folder,name,job,len(payload),flush=True)
    request=encode(dict(prompt=prompt,lesson='v2-'+folder.name+'-'+job,
        videos=[base64.b64encode(data).decode() for data in (payload,extra) if data])).encode()
    if len(request)>=12000000:raise ValueError('clip too large')
    status=f"""cd {remote} || exit 1
if test -f {job}.done;then cat {job}.done
elif test -f {job}.fail;then echo FAIL;tail -c 900 {job}.err
elif systemctl is-active --quiet blue36-{job};then echo BUSY
else echo UNKNOWN;fi"""
    output=ssh(status)
    if output=='UNKNOWN':
        receive,data=cached_reference(reference,request)
        cmd=f"""set -eu
cd {remote}
umask 077
{receive} > {job}.tmp
test "$(wc -c < {job}.tmp)" -eq {len(request)}
test "$(sha256sum {job}.tmp | cut -d ' ' -f 1)" = {sha(request)}
chown her:her {job}.tmp
mv {job}.tmp {job}.in
if test -e {job}.done || test -e {job}.fail;then exit 0;fi
systemd-run --quiet --collect --unit=blue36-{job} --uid=her --working-directory=/opt/her --property=EnvironmentFile=/etc/her/main.env --property=RuntimeMaxSec=250 --property=NoNewPrivileges=yes --setenv=HER_AGY_MONITOR=1 /bin/sh -c 'umask 077; d={remote}; if /opt/her/.venv/bin/python -u "$d/runner.py" < "$d/{job}.in" > "$d/{job}.out" 2> "$d/{job}.err";then mv "$d/{job}.out" "$d/{job}.done";else touch "$d/{job}.fail";fi'"""
        ssh(cmd,data)
        output='BUSY'
    while output=='BUSY':
        time.sleep(6)
        output=ssh(status)
    if output=='UNKNOWN': raise ConnectionError("check remote status")
    if 'BLUE_RESULT ' not in output:
        raise RuntimeError(output[-720:])
    resp=json.loads(output.split('BLUE_RESULT ')[-1])
    assert resp['model']=='gemini-helium-low'
    resp.update(at=stamp(),job=job,mp4_sha256=sha(payload) if payload else None)
    if extra:resp[tag]=secondary_digest
    save(dest,resp)
    return resp['answer']

def identity(idx,scene_override=None):
    group,name,scene,question=topics[idx-1]
    if scene_override:
        return f"当前练习「{name}」。你身处这个情境：{scene_override.rstrip('。')}。{question}"
    if idx==27 and os.getenv('BLUE_EXTENSIONS')=='1':
        question='和陪伴了很久的角色告别时，能读出那份不舍和难过吗？'
    return f"当前练习「{name}」。你身处这个情境：{scene}。{question}"

def actor(idx, targets, history, lessons, issue='',seconds=5,free=False):
    guide='\n'.join(f'{k} [{x[0]},{x[1]}] 初始{x[2]} {x[3]} {x[4]}' for k,x in channels.items())
    movement='\n'.join(f'{k} [{x[0]},{x[1]}] 初始{x[2]} {x[3]} {x[4]}' for k,x in placement.items())
    duration='自己选择3至10秒内最适合的时长' if free else f'独立演{seconds}秒'
    end='自己设定的 seconds × 1000' if free else str(seconds*1000)
    optional='"seconds":整数秒数,"framing":"upper 或 close",' if free else ''
    return identity(idx)+f"""
这是你的新版 Blue 自然待机 V2 的私下表情课。认真找出你自己的表达。没有手部训练，不要动手、持物或使用动作名。此时你直接控制模型，没有待机、自动眨眼和物理覆盖。方向按未镜像画面。
参数名 [最小,最大] 初始值与效果如下：
{guide}
还可以选用以下三项控制整个模型的位置和远近，写在同一组关键帧里。这是渲染时的整体移动，不改变五官。自己决定是否需要它、什么时候用、用多少。注意过量容易像镜头晃动、推拉或出框，不能取代表情。
{movement}
另外，Cubism 的 PartFace 允许直接调节脸部整体色泽。FaceRed、FaceGreen、FaceBlue 分别是面部红绿蓝乘数，均在 0.76 到 1 之间，默认都是 1。三个都调小会压暗，少量减红会偏冷，少量减绿和蓝会偏暖。这会影响整张脸，和 Cheek 局部腮红不同。你可以不用。若用请自己选择数值，注意和耳朵、脖子的肤色是否自然，不能把变色当表情。
目标强度为 {targets}，每个强度{duration}，按顺序连续录制，回放原始MP4给你评判。强度是这份情绪浓淡，不是你的自评分数。让每一档有自己的节奏，区分清楚。上半身近景，眉毛常被刘海遮住，考虑视觉可读性。别只放大同一个动作。
注意刚刚换了新版模型，要摸索这副身体的可见动态范围。未镜像原片中，头左右转到两端时眼部中心左右只差约7像素，抬头和低头两端只差约10像素，眼珠范围也小。闭嘴时嘴形变化仅约60像素。头侧倾、躯干侧倾和眼睛开合最显眼，相反方向会互相抵消，身体有时会遮住脸部意图。0.5左右的眼睛容易显得困，闭眼天然是笑弧。以上是测量提醒，不是表情模板。之前几次把低强度做得和待机一样，也曾只靠眯眼表现强度。别照抄上个情境的动作。像实际面对这个人一样，自己决定如何起势、持续、回望与收尾，让观众在正常速度能看清楚，特别注意开头和每段1至3秒的现象。
你可以控制每段的起始状态和收尾。给3到16个不同时间点，第一帧可以直接填 ms=0 来改变初始姿态。时间为整数，递增至少80ms，最晚{end}ms。每帧填ms和你想改的数值，没写的保持。平滑过渡。没有自动回中性！最后一帧会一直保持到本段结束。如希望回正请自己写。默认嘴形带笑，如果不想笑，自己决定起止嘴形。每档独立演，不需要跟下一档接上。录像在回看时很容易漏看短促的变化。每一版请先找出“观众最需要看到的那个变化”，留足时间，尤其要让动作线索在整秒处能看清，可以让不同部位之间相互呼应。焦虑、欣喜、羞涩之类的具体情绪由你自己刻画，避免套路。用身体去表达，不要抄别的感受。如果重练可以推翻旧设计。根据意图决定什么时候放大、什么时候收敛，别把强度值直接乘上参数。
只回JSON对象，键是强度数字的字符串，值形如{{{optional}"intent":"简明的表演意图","keys":[{{"ms":整数,"参数名":数值}}]}}。不要附解释。不得改目标，若是重做，针对自己的反馈改变轨迹。
你已有的心得（情绪、档位、读到的强度、是否满意、经验）：{encode(lessons)}
前一轮指令及你的回看记录：{encode(history)}
{issue}"""

if __name__=='__main__' and sys.argv[1:] == ['init']:
    install()
    folder=Path('01-001')
    folder.mkdir(exist_ok=True)
    ans=ask(folder,'actor',actor(1,levels,{},[]))
    print(list(ans))

def practice_prompt(idx,target,earlier,prev):
    """When stuck, offer a fresh design brief with the performer's own evidence."""
    prior=[r for r in earlier if str(target) in r['verdict']]
    key=str(target)
    best=min(prior[::-1],key=lambda r:abs(r['verdict'][key]['perceived']-target))
    near=[(r,k) for r in earlier[::-1] for k,v in r['verdict'].items()
          if int(k)!=target and abs(v['perceived']-target)<=9 and r.get('extensions')]
    notes=[[r['folder'],a['perceived'],a['feeling'],a['lesson']] for r in prior[-4:] for a in [r['verdict'][key]]]
    overlap=''
    if near:
        r,k=near[0]
        overlap='你演过别的档位，但实际强度接近当前目标。可以自己从那次尝试提炼经验，不必照搬。'+encode([k,r['verdict'][k],r['plans'][k]['intent']])
    if idx==14 and len(earlier)>=47:
        return focus_practice(notes,prev)
    return identity(idx)+f"""
请专门为「{topics[idx-1][1]}」{target}档重新设计一次完整的无声表演。只有这一档。你是亲自用自己的身体来演。先看之前这一档的完整原片，想想自己如果真在这个当下，会看哪里、想到什么、把哪一个变化表现给观众。请不要按固定流程表演，可以直接截取情绪最鲜明的几秒。没有要求一定从中性开始，没有要求最后放松，怎么设计都由你决定。练习严格，但请把精力放在情绪表达上。你做出来后会在正常速度下看完整片自己判断，另外还会收到慢放。
强度指这份情感的浓淡。20 微露，50 明显，80 强烈，100 是你最强烈的一刻。你在前几轮演出的结果（编号、实际读到的浓度、读成了什么、你的复盘）：
{encode(notes)}
附件是你第{prev['folder']}版完整原片。你当时写的参数是{encode(prev['plans'][key])}。如果之前的方案反复走进同一个问题，允许你从头创造新的表演过程。
读到的浓度最接近的那次（不代表表对了）：{encode([best['folder'],best['plans'][key]['intent'],best['verdict'][key]])}。
{overlap}
请你直接写参数，完全不用手，不要写动作标签。可用数值及效果如下，依次为最小值、最大值、起始值、解释：
{encode(controls)}
FaceRed、FaceGreen、FaceBlue 是脸部乘色，1为原色，NeckMatch 可联动脖子。模型基本姿态嘴角上扬、眼睛圆睁，EyeOpen降得太低会显困。控制整体俯身和眼神朝向可以分别用Bow、FacePitch与LookX/Y。正数方向按画面向右、向上。每一帧只写变化的值，其余延续。按平滑曲线过渡，末尾没有自动回正。第一帧可以填0毫秒。3到16个不同时间点，递增至少80毫秒，不能超过时长。构图 upper 上身，close 脸部近景。时长3到10整秒。只回JSON：
{{"{target}":{{"intent":"你心里的情景，这一版想怎么演","seconds":整秒数,"framing":"upper或close","keys":[{{"ms":整数毫秒数,"参数名":数值}}]}}}}"""

def focus_practice(notes,prev):
    return identity(14)+f"""
请看你前一次的完整原片，再回想你是真的在看一个极小极小的东西，现在没有其他人、没有观众。目的是练你这辈子最专注的瞬间。只演100档，100代表你能表达的最强烈的专注。自己想清楚到底要做什么，下笔写出你自己完整的关键帧。这次要的是一次新的探索。
你的前几次回看笔记（版本、浓度、看起来是什么情绪、你的总结）：{encode(notes)}
不要沿用旧的“正脸直视、双眼等大、幅度很小、突然放松微笑”的结构。前几次这样演小动作在原片里消失了。只演最凝神的几秒即可，不强求放松、成功或回到站姿。想想人到底会怎样看清这么小的孔？比如单眼瞄准、明显歪过身子找视角、左右倾身换观察位置、专注到咬紧一侧嘴角。请自己决定参考哪些想法或完全抛开它们。要在原速视频中能明显看出目标在哪里，表情要足够自然。若你发现了有用的方法，就把它提炼出来，不用刻意每次全换掉。
没有手、台词、道具或预设动作。参数最小值、最大值、初值和效果：{encode(controls)}
FaceRed/Green/Blue是脸部RGB乘数，默认1。位置向右向上为正。你可以直接从进入状态的那一刻开始写，选3至10整数秒，时长足够读清动作即可。upper是上身，close是面部近景。第一个时间点可从0毫秒开始，后面只写变化量对应的参数新值，未写的沿用上一关键帧。3到16个时间点，间隔至少80毫秒，最后一个不超过时长限制，末尾不会自动恢复初始值。只回JSON：
{{"100":{{"seconds":整数,"framing":"upper或close","intent":"这次你打算怎么做，为什么","keys":[{{"ms":毫秒数,"参数名":数值}}]}}}}"""

def variant_prompt(idx,variation,related,prev):
    scene=variation['scene']
    same=[x for x in related if x.get('scene')==scene]
    history=[[x['folder'],x.get('scene'),x['verdict']['100']['feeling'],x['verdict']['100']['lesson']] for x in related[-2:]]
    notes=''
    if same:
        last=same[-1]
        notes='这是你上次练相同情境的回看心得，请认真改进。'+encode([last['plans']['100']['intent'],last['verdict']['100']])
        if len(same)>=2:
            from trajectory import displacement
            px=displacement(Path(prev['folder'])/'full.mp4',1,prev['seconds'])[0]
            notes+=f"""
搭档刚刚量了这副身体在动起来的时候到底能动多少。上版头发中心每半秒相对首帧横移的像素数为 {px}，直至片尾。上身构图下，左右转头的AngleX从最左到最右，实际只差17像素，移瞳EyeBallX从最左到最右只差9像素，两眉BrowLY/RY从最低到最高差5.5像素。BodyAngleZ却能左右移动90像素，Bow可下沉60像素。AngleZ可明显歪头。画幅472×512。抬头AngleY全范围仅13像素，FacePitch、PositionY、Recoil都能增加俯仰效果。原模型眉头天生高于眉尾，Inner轻压到-0.1时仍是眉头较高。BrowNear=1会把眉眼间距从约50像素拉到20像素，但眉毛斜率不变。眼神默认是圆眼睁大，此前多次看起来像发呆。保持眉眼轻松、只反复压眼皮效果也不好。
请把这一版当作一次完全放开的极限表现力练习，试着跳出前几次回看的舒适区。你有权推翻自己之前的描述。观众应该能在静音状态下看出你「眼里只剩下目标，周围的一切都顾不上了」。与其整段都定格在某个表情上，不如自己想出能清楚呈现进入状态前后差异的办法。近景close更能看清眉眼，留意裁切。你可以把这副身体推向你从未试过的幅度，尤其留意眼神和眉毛的实际效果。不要害怕失败，我们先看过录像再调整。"""
    if len(same)>=4:
        notes+='''\n最近核对实际画面发现，14-063的Inner=-0.35和14-066的Inner=-0.30，在原模型上只是把天然高挑的眉头调到接近水平，眉形仍然是放松的拱桥，眉头没有明显下压。你此前反复提到希望看见眉心聚拢，渲染器为此新开放了BrowTilt和BrowThick控制。BrowTilt=-0.75会让眉头比刚才两版真正低下去约9个像素，同时提起眉尾，BrowThick能让眉形看得更清楚，注意斜度过高容易演成生气。LidSlope负值可让内眼角向下，两眼更加锐利，和整只眼半闭显困不同。请直接运用新控制试一版你心中最极致、最有爆发力的表演，自己定参数。近几版的嘴虽然写了Press=1，但LipTuck把嘴唇向上弯成了小倒V，容易被误认为嘴巴微张。可以不用LipTuck或通过变化来表现。请不要把你最初写的演法当成要求，自己试新效果。'''
    return identity(idx,scene)+f"""
小双，今天你自己想出了几种表达同一种情绪的方法。我们这次就尝试你选的「{scene}」。情绪是专注，浓度100，心无旁骛、全身心投入。你给自己写的演法是「{variation['method']}」。可以临场发挥，执行中允许你推翻任何自己不认可的设计。
附件是你上一条完整的练习录像 {prev['folder']}，情境与这次可能不同。前两次你总结的经验：{encode(history)}。请看完整片，选取对当前情境真正有用的经验。
{notes}
你在用自己的身体做表演。单个姿势并不能传达所有心情。幅度过小的动作，观众在正常播放时很难感受到。头转AngleX单独作用并不明显，PositionX横移0.1能移动24像素，AngleZ、BodyAngleZ和FaceYaw都能增加动作幅度。眼珠移动范围小，LookX和EyeBallX可以叠加。原版嘴角有上翘，Press=1搭配MouthOpenY=0可以完全放平嘴角。LipTuck过大时看起来像皱眉撇嘴。不用手势、道具或声音。没有音乐或屏幕内容，纯靠表情和姿态。
以下是你自主能控制的全部参数[下限,上限,初值,说明]：{encode(controls)}
FaceRed/Green/Blue 对应脸部颜色乘数，1为原色。upper上身构图，close脸部特写。时长3到10整秒自己决定。关键点3到16个，用整数毫秒，时间递增，每个间隔至少80毫秒，不能超过总时长。可以从0毫秒开始写，未写的参数沿用上一时刻，平滑过渡。末尾保持最后的参数。只回JSON，直接写数值：
{{"100":{{"intent":"你的意图和新办法","framing":"upper或close","seconds":时长整数,"keys":[{{"ms":毫秒数,"参数名":数值}}]}}}}"""
