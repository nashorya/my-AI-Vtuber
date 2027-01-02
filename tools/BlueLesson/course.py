"""Resumable, private Helium/Cubism course. Completion requires explicit satisfaction."""
from perform import *
from trajectory import guide
from blue_mesh import MESH_REVISION

FACE_NOTE = """
搭档觉得旧版慌张、惊讶和生气有时把眼睛与嘴拉得过头，日常轻笑的幅度比较正常。保留 Blue 的原有五官比例。不要把扩眼、缩瞳、额外移瞳和眼睑倾斜同时顶满，也不要把嘴宽、嘴高、下颌和嘴角牵拉同时开大。第5版独立渲染器中，扩展值是控制输入，超过自然幅度后逐渐减弱。眼眶最多额外放大约5%，眼眶张得越大，虹膜可缩小的幅度越小。嘴宽最多额外增加约16%，嘴高约11%。原生开合、头肩动作和时序仍然由你选择，回看时以实际画面为准。
"""
import fcntl,traceback,threading
from collections import defaultdict
from concurrent.futures import as_completed
lock=threading.Lock()
gl=ThreadPoolExecutor(1)
rig=None
def draw(*args):
    global rig
    if rig is None:rig=boot()
    return render(rig,*args)
def results():
    out=[]
    for f in sorted(Path('.').glob('??-*/experience.json')):
        item=read(f)
        if f.with_name('retired.json').exists():
            item['retired']=read(f.with_name('retired.json'))
        confirm=f.with_name('confirmed.json')
        if confirm.exists():
            item['initial_verdict']=item['verdict'].copy()
            item['recheck']=read(confirm)
            item['verdict'].update(item['recheck']['verdict'])
        out.append(item)
    return out
def progress(entries):
    done={}
    for rec in entries:
        for level,row in rec['verdict'].items():
            if row['satisfied'] and str(level) not in rec.get('retired',{}):
                done[f"{rec['idx']:02}-{level}"]=rec['folder']
    return done

def empty(note):
    return not isinstance(note,str) or not note.strip()
def checked(ans,targets):
    if not isinstance(ans,dict) or set(ans)!={str(x) for x in targets}:raise ValueError('档位不完整')
    for k in ans:
        a=ans[k]
        if not isinstance(a,dict) or a.get('seen') is not True:raise ValueError('有片段未看清，请重新看完整录像')
        if any(empty(a.get(v)) for v in ['evidence','lesson','feeling']) or type(a.get('satisfied'))!=bool or type(a.get('perceived'))!=int or not 0<=a['perceived']<=100:raise ValueError('请检查回看数据、布尔值或强度')
    return ans

def snapshot():
    entries=results();done=progress(entries)
    state={'updated':stamp(),'total':144,'rechecks':sum(len(r.get('recheck',{}).get('verdict',{})) for r in entries),'satisfied':len(done),'reviewed':sum(len(e['verdict']) for e in entries),
           'covered':len({(e['idx'],k) for e in entries for k in e['verdict']}),'takes':len(entries),'best':done}
    save('progress.json',state)
    dest=Path("journal.jsonl")
    tmp=dest.with_suffix('.tmp')
    tmp.write_text(''.join(encode(x)+'\n' for x in entries))
    tmp.replace(dest)
    print(stamp(),'completed',len(done),'of 144; takes',len(entries),'reviewed',state['reviewed'],flush=True)
    return state

def send(folder,role,text,clip=None,reference=None):
    # A transient transport error must never trigger a new generation if the job finished.
    for n in range(12):
        try:
            return ask(folder,role,text,clip,reference)
        except (ConnectionError,sp.TimeoutExpired) as error:
            print(stamp(),'reconnect',folder,role,str(error)[:80],flush=True)
            time.sleep(min(3+n,15))
        except RuntimeError as err:
            if 'FAIL' not in str(err):raise
            print(stamp(),'remote problem',folder,role,str(err)[-210:],flush=True)
            key=sha(text.encode()+(clip.read_bytes() if clip else b""))[:12]
            req=folder/(role+'-'+key+'.request')
            if req.exists():req.rename(req.with_suffix('.'+read(req)['id']+'.failed'))
            if 'quota' in str(err).lower() or 'exhaust' in str(err).lower():
                Path("limit").touch()
                raise
            if n>=2:raise
            time.sleep(10)
    raise ConnectionError("unavailable")

def next_priority(idx,entries):
    # Rotate through difficult topics too, even if one already has many takes.
    history=[row for row in entries if row['idx']==idx]
    if len(history)<12:
        return (-1 if idx==3 and len(history)<2 else len(history), '',idx)
    return (12, max(r['at'] for r in history),idx)

def prioritize(targets,related):
    if len(related)<12:return targets
    return [min(targets,key=lambda k:sum(k in x['targets'] for x in related))]

def adjacent_reference(previous,related,target):
    """Use another complete, self-approved take to calibrate the intensity."""
    options=[(r,int(k)) for r in related if r['folder']!=previous['folder']
             for k,v in r['verdict'].items() if v['satisfied'] and int(k)<target]
    if not options:return None,''
    ref,k=max(options,key=lambda item:item[1])
    source=Path(ref['folder'])/'full.mp4'
    assert sha(source.read_bytes())==ref['sha256']
    duration=ref.get('seconds',5)
    start=ref['targets'].index(k)*duration
    return source,f"""
另给你一个自己曾经满意的表演作为参照。第一条附件是需要重练的原片，第二条附件是你以前的完整录像 {ref['folder']}，其中 {start}–{start+duration} 秒是你满意的 {k} 档。景别 {ref.get('framing','upper')}，当时你怎么做的和你看到的效果：{encode([ref['plans'][str(k)],ref['verdict'][str(k)]])}。
请亲眼看完第二条，回想自己当时怎么做到的。先找出让人立刻读懂这种情绪的部分。试试以你满意的版本为出发点，延续它最传神的变化，再想一个明显的区别，让人能看出这是 {target} 档。强度的变化也可以体现在动作过程、停顿与反差上。不要把情绪演成另一种。具体动作、时间和参数仍由你自己决定，只生成这次的 {target} 档。"""

def lesson(idx):
    with lock:
        entries=results()
    related=[x for x in entries if x['idx']==idx]
    done=progress(related)
    targets=[v for v in levels if f"{idx:02}-{v}" not in done]
    if not targets:return
    folder=Path(f"{idx:02}-{len(related)+1:03}")
    folder.mkdir(exist_ok=True)
    context=folder/'context.json'
    if not context.exists():
        targets=prioritize(targets,related)
        previous={}
        if related:
            for v in targets:
                key=str(v)
                r=next(x for x in related[::-1] if key in x['verdict'])
                previous[key]={'演出':r['plans'][key],'反馈':r['verdict'][key]}
        notes=[]
        for x in (related[-5:] if related else sorted(entries,key=lambda e:e['at'])[-2:]):
            for k,a in x['verdict'].items():
                if related and int(k) not in targets and not a['satisfied']:continue
                notes.append([x['emotion'],k,a['perceived'],a['satisfied'],a['lesson']])
        framing='close' if related and len(related)%3!=0 else 'upper'
        # Keep her own successes from this emotion as references for nearby intensities.
        anchors=[]
        for item in related:
            for k,v in item['verdict'].items():
                if v['satisfied']:
                    anchors.append([k,item['plans'][k]['intent'],v['lesson']])
        replay=next((x['folder'] for x in reversed(related) if set(targets)<=set(x['targets'])),None)
        save(context,dict(previous=previous,notes=notes[-10:],targets=targets,anchors=anchors,framing=framing,hold=True,seconds=8,replay=replay,free=len(related)>=12,mesh_revision=MESH_REVISION))
    c=read(context)
    assert c['targets'] and set(c['targets'])<=set(targets)
    targets=c['targets']
    free=c.get('free',False)
    seconds=c.get('seconds',5)
    issue=''
    if related:
        prev=next((x for x in related if x['folder']==c.get('replay')),related[-1])
        issue='上轮录像测量，仅供定位问题，和实际视觉效果有差距。'+guide(Path(prev['folder'])/'full.mp4',prev['plans'],prev['targets'],prev.get('seconds',5))
    if related:
        if free:
            issue+='\n这次只专练这一个强度。你可以自主选择表演时长 seconds（3到10的整数）和构图 framing（upper 上身或 close 面部近景）。不要拘泥于以往的8秒，考虑真实直播时这份情绪自然持续多久，留够时间让人看清，避免为了填时间而僵住或重复。上次这档的基础景别是'+prev.get('framing','upper')+'。'
        else:
            issue += '\n这次的基础构图是'+('脸和肩膀的近景，更便于读眉眼和嘴角。' if c.get('framing')=='close' else '上身景别，能看出身体起伏。')
        issue += '你对这个情境已满意的档位和经验：'+encode(c.get('anchors',[]))
        issue += f'\n这是第{len(related)+1}次尝试。依据以往反馈，想出新的表演策略。辨别哪项做到了但看不清、哪项太过头、哪项演成另一种感情，具体调整主导情绪的动作及时间顺序。如果需要情绪转折，留足时间让前后状态都被看到。不要简单重复同样组合。先感受自己要表达的心情，给出能在这副身体实现的意图。'
    if len(related)>=4:
        # An action-by-action history lets Helium notice when it is repeating a failed idea.
        replay={}
        for level in targets:
            key=str(level)
            replay[key]=[{'你想演':x['plans'][key]['intent'],'读成了':x['verdict'][key]['feeling'],'读到的浓度':x['verdict'][key]['perceived']} for x in related if key in x['verdict'] and x!=prev][-3:]
        issue += '\n你更早的几次尝试：'+encode(replay)
        if seconds==8 and not free:
            issue+='\n现在每档有完整8秒，可以把动作安排成连续的反应过程，给自己留够清晰的起因、转变和落点，尤其要注意后面几秒。避免用重复摇摆填时间。'
        best={}
        for num in targets:
            k=str(num)
            near=min((x for x in related if k in x['verdict']),key=lambda x:abs(x['verdict'][k]['perceived']-num))
            if near!=prev:
                best[k]=[near['plans'][k]['intent'],near['verdict'][k]['feeling'],near['verdict'][k]['lesson']]
        issue+='\n过去强度最接近的经验（可能仍表错情，自行决定能借鉴什么）：'+encode(best)
        issue += """
请你自己换一种表演思路做实验。反复改眉毛、瞳孔或 Y 角度未必看得见。刘海遮住了大部分眉毛；负嘴形到极限也没有哭泣的形状；不能直接命令向下弯的闭眼或出眼泪。
想象真实场景里，哪一个瞬间让你产生这种感觉？用心情改变前后的反差、动作顺序、突然停住、收回或第二次反应等时间线索来传达。自己决定哪些有用，不要拘泥于示例。不必从开始就把脸固定在最强表情。每档的 intent 简要说清你要检验的新办法，避免承诺这套模型做不到的夸张变形。保留足够长的关键阶段，尤其是想让人读到的变化前和变化后，100ms 的瞬间容易看不见。即便很轻的情绪也要让观众看见那一刻的不同。
"""
    original=None
    if c.get('replay'):
        assert c['replay']==prev['folder']
        original=Path(c['replay'])/'full.mp4'
        assert sha(original.read_bytes())==prev['sha256']
        duration=prev.get('seconds',5)
        times='，'.join(f'{i*duration}到{(i+1)*duration}秒为{lv}档' for i,lv in enumerate(prev['targets']))
        issue+='\n附上你上次完整的原始录像。'+times+'。请亲眼结合上次录像与参数来调整下一版。自己检验上次提出的解决办法有没有可行性。如果看见某种表演反复失败，探索新办法。用精简的稀疏关键帧，只写改变的值，未变的值会沿用。'
        group=topics[idx-1][0]
        others=[(r,k,a) for r in entries if r['idx']!=idx and topics[r['idx']-1][0]==group
                for k,a in r['verdict'].items() if a['satisfied'] and int(k) in targets]
        references=[[r['emotion'],k,a['lesson']] for r,k,a in sorted(others,key=lambda t:t[0]['at'])[-3:]]
        if references:
            issue+='\n同一组情绪的其他练习里，你亲自总结过这些经验。注意区分情绪之间的差别，自己决定哪些可以迁移：'+encode(references)
        if free:
            borrowed=[]
            for r in sorted(entries,key=lambda r:r['at'],reverse=True):
                if r['idx']==idx:continue
                for k,v in r['verdict'].items():
                    if not v['satisfied'] and topics[idx-1][1] in v['feeling']+v['lesson']:
                        borrowed.append([r['emotion'],v['feeling'],v['lesson']])
                if len(borrowed)>=2:break
            if borrowed:
                issue+='\n以下是你练别的情感时提到当前情绪的例子，可能意外演出了当前的感受，也可能只是提到了它。你自己判断哪些能借鉴：'+encode(borrowed[:2])
            for earlier in related:
                detail=Path(earlier['folder'])/'observation.json'
                if detail.exists():
                    extra=read(detail)
                    assert extra['model']==earlier['model'] and extra['mp4_sha256']==earlier['sha256']
                    issue+='\n你对'+earlier['folder']+'的补充复看经验：'+encode(extra['answer'])
    extended=os.getenv('BLUE_EXTENSIONS')=='1'
    if extended:
        issue=issue.replace('不能直接命令向下弯的闭眼或出眼泪。','扩展后可用 ClosedArc、WetEyes、TearL 和 TearR 表达这些细节。')
        critique=Path('reflection')/str(idx)/'notes.json'
        if critique.exists() and not prev.get('extensions'):
            critique=read(critique)['answer']
            issue+='\n你自己看过多版困难表演后写下的复盘：'+encode(critique)
        issue+='\n重要更新：搭档按你的需求开放了独立渲染器的实时面部网格扩展，你现在可以直接控制以下参数。旧笔记里做不到的表情现在可以尝试，原版的限制只适用于原参数。所有新控制都独立，按你的意愿直接写进同一组关键帧，未指定继承上个关键点，注意及时复位。\n'
        issue+='\n'.join(f'{k} [{v[0]},{v[1]}] 初始{v[2]} {v[3]}' for k,v in extra_controls.items())
        issue+='\n这些附加控制能直接改变眉头和眼睑倾角、闭眼弧线、虹膜大小、嘴角等，动作随头转动，作用于原始网格。请根据你自己的判断决定哪些有帮助，尝试用它们处理此前的问题，注意表演细节的自然度和情绪转换，避免所有参数一起拉到极限。与以前所有练习一样，无需手势。'
        issue+='\nFaceYaw 和 FacePitch 可以放大原 AngleX 和 AngleY。嘴部横向控制输入可至2.1，竖向到1.65，另有独立的下颌控制。现在还能控制泪光和沿脸颊流下的泪滴。close 景别下，如果大幅偏头或位置变化容易裁掉头发。'
        issue+='\n以前多次回看指出：中后段的微动几乎看不出来，太多时间花在定格、静止、近似重复的动作。现新增俯身 Bow、沉肩和提肩 Shoulders、微颤振幅 Tremor、LipTremor，默认全关闭，由你选择。实测 Bow 从0到1头部垂下约60像素，肩膀随之沉下来，远比单独低头明显。请按自己的感受决定动作幅度和停顿长短。若反复微调没有效果，勇敢做实质改变。请不要过分依赖文字里对以前版本的评价，要看上一段片子的真实感受，自己做出取舍。'
        issue+='\n另外 Press=1 搭配闭口可消除默认笑弧，此时 LipCurve 为0即抿紧平嘴。Clench 是可见的咬紧牙关，TuftFold 能压低呆毛，Converge 能看近处。旧笔记中缺少某种参数的说法请以最新参数表为准。如果过去的提议只在两种失败的方法间来回反复，请自己构思完全不同的动作过程。'
        issue+='\n你提出的问题已调整：TuftFold=1时呆毛贴下后会完全隐入头发，解决发缝压皱。咬牙嘴形收窄并加了阴影。新增 Furrow 收紧眉间、LowerLids 抬下眼睑和 SweatL/R 额角细汗。只用适合这段表演的控制。'
    new_scene=None
    variation=None
    workshop=Path('reflection')/(str(idx)+'-v2')/'notes.json'
    if extended and free and targets==[100] and workshop.exists():
        thoughts=read(workshop)['answer']
        new_scene=thoughts['scene']
        alternatives=workshop.parent.parent/(str(idx)+'-scenes')/'notes.json'
        if alternatives.exists():
            options=read(alternatives)['answer']['options']
            variation=min(options,key=lambda a:sum(x.get('scene')==a['scene'] for x in related))
            new_scene=variation['scene']
            # Revisit the original setting where she already found a convincing 80.
            if idx==14 and any(x.get('example') for x in related) and len(related)%3!=0:
                new_scene=topics[idx-1][2]
                variation=None
    example=None
    book=Path('references/guide.json')
    if extended and free and book.exists() and original:
        from from_observation import direct
        learned=read(book)
        choices=list(learned['sources'])
        supplemental=book.with_name('supplemental.json')
        if supplemental.exists():
            examples=read(supplemental)
            chosen=[item for item in examples if item not in choices and examples[item]['usable']]
            if chosen:
                choices=chosen+choices

        ref_id=min(choices,key=lambda key:sum(r.get('example',{}).get('bvid')==key for r in related))
        ref_folder=book.parent/ref_id
        example=read(ref_folder/'lesson.json')
        assert example['notes']['seen'] and example['info']['sha256']==sha((ref_folder/'source.mp4').read_bytes())
    for try_no in range(5):
        reference=None
        role='actor'+(str(try_no) if try_no else '')
        if example:
            reference=ref_folder/'source.mp4'
            prompt=direct(idx,targets[0],new_scene,related,learned['answer'],example)
            if try_no:prompt+='\n上次格式需要修正：'+issue.split('上一次输出格式需要修正：')[-1]
        elif variation:
            prompt=variant_prompt(idx,variation,related,prev)
            if try_no:prompt+='\n'+issue.split('上一次输出格式需要修正：')[-1]
        elif extended and free and original and len(related)>=30 and not try_no:
            prompt=practice_prompt(idx,targets[0],related,prev)
            if not new_scene:
                reference,brief=adjacent_reference(prev,related,targets[0])
                prompt+=brief
        else:
            prompt=actor(idx,targets,c['previous'],c['notes'],issue,seconds,free)
        if new_scene and not variation and not example:
            prompt=prompt.replace(identity(idx),identity(idx,new_scene))
            prompt+='\n这次按你自己在复盘时选的情境表演，仍只用面部和身体，不用手或道具。你之前列出的控制需求已经加入，OrbitalShade 眼周阴影、LipTuck 下唇内抿、CornerL/R 单侧嘴角、Recoil 上身内缩下沉。用参数表里的范围，自行挑选。'
            if not prev.get('scene'):
                prompt+='\n这是你复盘时想试的动作。'+thoughts['experiments']['100']
            if idx==14:
                prompt+='\n渲染反馈：14-042确实闭口了，下唇高光容易看成口缝，现已修正。14-042中眉毛离上睫毛仍约50像素，眼睑是很圆的拱形，虹膜下缘已被下眼皮截掉。现在可以用BrowNear直接大幅缩短眉眼间距，用LashFlat减小上睫毛的拱起。这两项与原有压眉、闭眼区分开。有的版本太依赖直视加上定格，额外的AngleX小范围来回时脸部位移很小。请想象自己真实的动作，自己决定表现方式，不必再沿用之前的动作路线或五秒时长。'
        if extended and c.get('mesh_revision',1)>=5:
            prompt+=FACE_NOTE
        plans=send(folder,role,prompt,original,reference)
        try:
            if free:seconds,framing=timing(plans,targets,c['framing'])
            compile_plan(plans,targets,hold=c.get("hold",False),seconds=seconds)
            if not extended and changed(plans):raise ValueError('未启用独立渲染器扩展')
            if any(plans[k]['keys']==x['plans'][k]['keys'] for x in related for k in plans if k in x['plans']):raise ValueError('新动作必须有所改变')
            if free:
                c.update(seconds=seconds,framing=framing)
                save(context,c)
            break
        except ValueError as e:
            issue+='\n上一次输出格式需要修正：'+str(e)
            print(stamp(),folder,str(e),flush=True)
    else:raise RuntimeError("invalid plans")
    movie=gl.submit(draw,folder,plans,targets).result()
    issue=''
    if free:
        slow_digest=slow_review(movie)
        issue=f'\n附件一是完整的正常速度原片，长{seconds}秒。附件二是同一条视频的全程四倍慢放，长{seconds*4}秒，所有帧都和第一条相同。请用慢放核对被漏看的短促动作、表情变化和节奏细节，时间点按原速写。以正常速度观看时真实传达的情绪和浓度为判断依据，慢放的停顿不能当作实际的停顿。'
    evidence=guide(movie,plans,targets,seconds)
    for try_no in range(4):
        view='review'+(str(try_no) if try_no else '')
        recall=''
        if related:
            recall='\n这是你重新调试后的表演。这是上次你自己指出想修正的地方：'+encode({k:v['反馈']['lesson'] for k,v in c['previous'].items()})
            recall+='。请留意这次实际变化，不能仅凭调整过就给通过。请把你最终对情感识别、分寸和自然度是否满意说清楚，用你自己的标准，写下新学到的心得。'
        if len(related)>=4:
            recall+='\n这次允许自己彻底改变表演方法。先看这次全片实际呈现的时间过程，判断是否在这个具体情境里看出了你要的情感和分寸，组合表情应有两层情感。不要把上次提到的某个特定动作当成唯一办法。不能因为试过很多次就勉强满意。若仍不合适，请自己提出下一次在现有参数范围内实际做得到的新方法，不能再要求无法实现的变形。'
        if free:
            # Score the current motion on its own merits. Earlier diagnoses, parameter
            # choices and measurements are for design, never substitutes for watching.
            prompt=independent_review(idx,targets[0],seconds,new_scene)
            if example:
                prompt+='\n搭档希望你按自然的VTuber直播表现来检验。请同时检查嘴型、动作幅度、起落与节奏是否自然。不能靠堆满参数或强行夸张来冲强度，也不要把情绪强度要求放低。若像夸张表情包、口型变形或看不出足够的情感，请如实指出并提出改法。'
                from from_observation import reference_review
                prompt+=reference_review(learned['answer'],idx)
                prompt+=evidence+'\n这些测量只用于核对哪些动作渲染出来却看不清，避免误报零位移。请独立判断原速下观众能读到的表情和节奏，不可用参数代替看见。'
            if try_no:prompt+='\n'+issue
        else:
            prompt=critic(idx,targets,plans,seconds)+evidence+recall+issue
        ans=send(folder,view,prompt,movie)
        try:
            verdict=checked(ans,targets)
            break
        except ValueError as e:
            issue+='\n上次未能确认看到完整视频：'+str(e)
    else:raise RuntimeError('incomplete review')
    digest=sha(movie.read_bytes())
    assert digest==read(folder/(view+'.json'))['mp4_sha256']
    record=dict(at=stamp(),idx=idx,emotion=topics[idx-1][1],folder=folder.name,model="gemini-helium-low",plan_source=role,review_source=view,
                video='full.mp4',seconds=seconds,hold=c.get('hold',False),framing=c.get('framing','upper'),sha256=digest,targets=targets,plans=plans,verdict=verdict)
    if new_scene:record['scene']=new_scene
    if original:
        assert read(folder/(role+'.json'))['mp4_sha256']==prev['sha256']
        record['replay']=prev['folder']
    if reference:
        assert read(folder/(role+'.json'))['reference_sha256']==sha(reference.read_bytes())
        if example:record['example']=example['info']
        else:record['reference']=reference.parent.name
    record['extensions']=changed(plans)
    record['mesh_revision']=c.get('mesh_revision',1)
    if free:
        assert read(folder/(view+'.json'))['slow_sha256']==slow_digest
        record['slow_sha256']=slow_digest
    uncertain=[int(k) for k,v in verdict.items() if v['satisfied'] and abs(v['perceived']-int(k))>15]
    if uncertain:
        from reconcile import recheck
        recheck(record,uncertain)
    with lock:
        save(folder/'experience.json',record)
        latest={**verdict,**(read(folder/'confirmed.json')['verdict'] if uncertain else {})}
        print(stamp(),folder,record['emotion'],[(k,v['perceived'],v['satisfied']) for k,v in latest.items()],flush=True)
        snapshot()
    # Remote original replies already logged by her. Save per-take plans and reflections as one portable record too.
    try:
        ssh(f'cd {remote} && umask 077 && cat > {folder.name}.tmp && chown her:her {folder.name}.tmp && mv {folder.name}.tmp {folder.name}.json',encode(record).encode())
    except Exception:pass

def run():
    lst=Path('.course.lock').open('a')
    fcntl.flock(lst,fcntl.LOCK_EX|fcntl.LOCK_NB)
    workers=int(os.getenv("BLUE_WORKERS","2"))
    with ThreadPoolExecutor(workers) as pool:
        futures={}
        snapshot()
        penalties=defaultdict(float)
        while True:
            if Path('stop').exists() or Path('limit').exists():break
            with lock:
                entries=results()
            done=progress(entries)
            if len(done)==144:break
            notyet=[i for i in range(1,37) if any(f"{i:02}-{k}" not in done for k in levels)]
            active=set(futures.values())
            available=[i for i in notyet if i not in active and penalties[i]<time.monotonic()]
            # Rework an early lesson to calibrate, then prioritize full coverage.
            available.sort(key=lambda i:next_priority(i,entries))
            while len(futures)<workers and available:
                i=available.pop(0)
                futures[pool.submit(lesson,i)]=i
            time.sleep(1)
            for f in list(futures):
                if f.done():
                    idx=futures.pop(f)
                    try:f.result()
                    except Exception:
                        traceback.print_exc()
                        penalties[idx]=time.monotonic()+120
    gl.shutdown()
    snapshot()
if __name__=='__main__':run()
