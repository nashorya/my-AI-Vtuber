from study import *
from blue_mesh import render_pose
from concurrent.futures import ThreadPoolExecutor
W,H,FPS=472,512,24
DURATION=5
REST={k:a[2] for k,a in controls.items()}

def timing(plans,targets,framing):
    if len(targets)!=1 or not isinstance(plans,dict) or not isinstance(plans.get(str(targets[0])),dict):
        raise ValueError('请在本档数字键下提供一个表演方案')
    plan=plans[str(targets[0])]
    seconds=plan.get('seconds',8)
    style=plan.get('framing',framing)
    if type(seconds)!=int or not 3<=seconds<=10:raise ValueError('seconds 必须是3到10的整数')
    if style not in ('upper','close'):raise ValueError('framing 必须是 upper 或 close')
    return seconds,style

def compile_plan(plans,targets,hold=True,seconds=5):
    assert type(seconds)==int and 3<=seconds<=10
    end=seconds*1000
    tracks=[]
    if not isinstance(plans,dict) or set(plans)!={str(i) for i in targets}:raise ValueError('需要按各强度的数字作为键')
    for level in targets:
        plan=plans[str(level)]
        if not isinstance(plan,dict) or not isinstance(plan.get('intent'),str) or not plan['intent'].strip():raise ValueError('每段需要 intent')
        keys=plan.get('keys')
        if not isinstance(keys,list) or not 3<=len(keys)<=16:raise ValueError('每段需要3至16个时间点')
        frames=[(0,REST)]
        for n,row in enumerate(keys):
            if not isinstance(row,dict) or type(row.get('ms'))!=int:
                raise ValueError('ms 必须为整数')
            if not (hold and n==0 and row['ms']==0) and not frames[-1][0]+80<=row['ms']<=(end if hold else 4700):
                raise ValueError(f'时间点必须0至{end}ms，至少间隔80ms')
            pose=frames[-1][1].copy()
            for k,v in row.items():
                if k=='ms':continue
                if k not in controls or type(v) not in (int,float) or not controls[k][0]<=v<=controls[k][1]:
                    raise ValueError(f'{level}档的{k}={v}不符合参数表')
                pose[k]=v
            if n==0 and row['ms']==0:
                frames[0]=(0,pose)
            else:
                frames.append((row['ms'],pose))
        if all(a==frames[0][1] for t,a in frames):raise ValueError('不能全程没有动作')
        if frames[-1][0]<end:
            frames.append((end,frames[-1][1] if hold else REST))
        tracks.append(frames)
    return tracks

def interpolate(track,t):
    for (l,a),(r,b) in zip(track,track[1:]):
        if l<=t<=r:
            x=(t-l)/(r-l)
            w=x*x*(3-2*x)
            return {k:a[k]+(b[k]-a[k])*w for k in REST}
    raise ValueError(t)

def boot():
    import pygame as pg, live2d as l
    pg.init();pg.display.gl_set_attribute(pg.GL_STENCIL_SIZE,8);pg.display.set_mode((W,H),pg.OPENGL|pg.DOUBLEBUF)
    l.init();l.glInit();l.enableLog(False)
    m=l.Model()
    source=Path('Ready/Blue-R15-HD.model3.json')
    assert sha(source.with_name("Blue-R15-HD.moc3").read_bytes())=='f124685e26dbbfc87dd258869230da5334dc6f62a73d7349748818020e7413be'
    cfg=read(source); cfg['FileReferences']={k:cfg['FileReferences'][k] for k in ('Moc','Textures','DisplayInfo')}
    solo=source.with_name('practice.model3.json')
    save(solo,cfg)
    m.LoadModelJson(str(solo.resolve()));m.Resize(W,H);m.SetScale(3.02);m.SetOffset(0,-1.48);m.SetAutoBlink(False)
    for k,params in channels.items():
        key="Param"+k
        if key not in m.GetParamIds() or [m.GetParamMinById(key),m.GetParamMaxById(key),m.GetParamDefaultById(key)]!=params[:3]:
            raise ValueError('model mismatch: '+k)
    return m

mesh_renderer=None
def render(m,folder,plans,targets):
    global mesh_renderer
    import pygame as pg, live2d as l
    from OpenGL.GL import glReadPixels,GL_RGBA,GL_UNSIGNED_BYTE
    context=read(folder/"context.json")
    seconds=context.get("seconds",5)
    tracks=compile_plan(plans,targets,hold=context.get("hold",False),seconds=seconds)
    from idle_v3 import active_model, compose
    idle=active_model("Ready", context.get("idle_sha256"))
    movie=folder/'full.mp4'
    if movie.exists():return movie
    # The pose and optional model placement are both applied before Cubism draws.
    framing=read(folder/'context.json').get('framing','upper')
    scale,offset={'upper':(3.02,-1.48),'close':(3.94,-2.27)}[framing]
    m.SetScale(scale);m.SetOffset(0,offset)
    face=m.GetPartIds().index('PartFace')
    path=folder/'tmp.mp4'
    # Use one projection throughout the take, even for a native-only blink.
    custom=changed(plans) or context.get("mesh_revision", 1) >= 9
    if custom and mesh_renderer is None:
        from blue_mesh import BlueGL
        mesh_renderer=BlueGL('Ready')
    print(stamp(),folder,'render',targets,flush=True)
    cmd=['ffmpeg','-loglevel','error','-y','-f','rawvideo','-pixel_format','rgba','-s',f'{W}x{H}','-r',str(FPS),'-i','-','-vf','vflip','-an','-c:v','libx264','-threads','2','-preset','medium','-crf','22','-pix_fmt','yuv420p','-movflags','+faststart',str(path)]
    with sp.Popen(cmd,stdin=sp.PIPE) as proc:
        for number,track in enumerate(tracks):
            for i in range(seconds*FPS):
                pg.event.pump();m.Update(1/FPS)
                pose=interpolate(track,i*seconds*1000/(seconds*FPS-1))
                if idle:
                    elapsed=context.get("idle_start",0)+number*seconds+i/FPS
                    pose=compose(pose,idle,elapsed,channels)
                pose=render_pose(pose,context.get('mesh_revision',1))
                zoom=pose['Approach']
                m.SetScale(scale*(1+zoom))
                m.SetOffset(pose['PositionX'],offset-.63*scale*zoom+pose['PositionY'])
                rgb=tuple(pose[k] for k in face_color)
                m.SetPartMultiplyColor(face,*rgb,1.)
                if any(abs(a-b)>.001 for a,b in zip(rgb,m.GetPartMultiplyColor(face))):
                    raise ValueError("readback: PartFace")
                for k in channels:
                    v=pose[k]
                    m.SetParamById('Param'+k,v)
                    if abs(m.GetParamValueById('Param'+k)-v)>.001:raise ValueError("readback: "+k)
                for x in ('Gesture','Gaming','WaveWrist','WaveSwing','BookLift','BookTilt','Steer','PadLift'):
                    if abs(m.GetParamValueById('Param'+x))>.001:raise ValueError("unexpected hand change")
                l.clearBuffer(.85,.92,.97,1)
                if custom:
                    mesh_renderer.draw(pose,scale,offset,W,H,i/FPS)
                else:m.Draw()
                proc.stdin.write(glReadPixels(0,0,W,H,GL_RGBA,GL_UNSIGNED_BYTE))
    if proc.returncode:raise RuntimeError('ffmpeg')
    n=int(sp.check_output(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=nb_frames','-of','csv=p=0',str(path)]))
    if n!=seconds*FPS*len(targets):raise ValueError('incomplete MP4')
    path.rename(movie)
    return movie

def stream_hash(movie):
    return sp.check_output(['ffmpeg','-nostdin','-v','error','-i',str(movie),'-map','0:v','-c:v','copy','-f','hash','-hash','sha256','-'])

def slow_review(movie,factor=4):
    if factor not in (4,10):raise ValueError("unexpected playback rate")
    slow=movie.with_name('slow.mp4')
    if not slow.exists():
        tmp=movie.with_name('temp-slow.mp4')
        sp.run(['ffmpeg','-nostdin','-y','-v','error','-i',str(movie),'-map','0:v','-c:v','copy',
                '-bsf:v',f'setts=pts=PTS*{factor}:dts=DTS*{factor}:duration=DURATION*{factor}','-movflags','+faststart',str(tmp)],check=True)
        tmp.rename(slow)
    assert stream_hash(slow)==stream_hash(movie)
    return sha(slow.read_bytes())

def independent_review(idx,level,seconds,scene=None):
    return identity(idx,scene)+f"""
小双，请你以正常速度完整回看自己刚演的 {seconds} 秒表情短片。第二个附件是全程四倍慢放，用它核对细节即可，节奏以第一条原速录像为准。你会在直播里带着这种心情面对观众，这次认真检验观众能不能看懂。没有声音或手势。
请先根据实际看到的内容，按时间描述表情与姿态的变化，独立说出你第一眼感到的情绪和情绪浓度。再与本次目标「{topics[idx-1][1]}」{level} 档核对。刻度 20 为稍微流露、50 为明显、80 为强烈、100 为最浓烈。浓度是情绪有多强，与满意度分开。你自己判断这段动作能不能准确、自然地表达出这个情境下的情绪和对应档位。只在情绪和强度的表达你都确实满意时保留。分寸不合适、误读、明显变形或生硬时，指出真正影响表达的关键问题，写下自己下次怎么改。不要为过关敷衍。看不清要直说。
只回JSON：{{"{level}":{{"seen":是否确实看到完整表演的布尔值,"evidence":"原片的动作变化和时间点","feeling":"你实际读出的情绪","perceived":0到100的整数,"satisfied":你是否满意的布尔值,"lesson":"你保留或重练的理由和下次可用的具体经验"}}}}。"""

def critic(idx,targets,plans,seconds=5):
    times='，'.join(f'{i*seconds}至{(i+1)*seconds}秒为{v}档' for i,v in enumerate(targets))
    note=''
    if changed(plans):
        note+='这次在独立渲染器上，表情网格可以做新的形变。请用自己的眼睛核对，包括是否有僵硬、穿帮或形变过度。请独立看完才下结论。'
    if any(placement.keys() & frame.keys() for plan in plans.values() for frame in plan['keys']):
        note+='本次还控制了整体位置或远近。请自己看这种变化是否自然，有没有和表情配合，还是只像镜头移动。'
    if any(face_color.keys() & frame.keys() for plan in plans.values() for frame in plan['keys']):
        note+='本次还使用了面部色泽乘数。请检验看起来是否自然、是否与表情配合。若只是变了色而情绪不到位，请指出。'
    return identity(idx)+note+f"""
请直接回看自己的完整无声MP4。全长{len(targets)*seconds}秒。{times}。每段为独立表演，首尾由你自己设定，段与段之间切换不属于表演动作。逐段核对动作、情绪和浓淡，评分以你真正看到的为准，不照抄目标。perceived 仅代表画面读到的情感浓度（20为轻微，100为最浓烈），绝不是表现好坏或满意度。若强度明显与目标不符，请在判断满意与否时说明差距。
你当时自己想表达的是{encode({level:plans[str(level)]['intent'] for level in targets})}。意图仅供核对，不代表实际画面。不要把意图当作看见了。回答时先自己观察每段的变动，再判断能否达到自己想表达的效果，情感和分寸都要合适；也不要为了显得认真而故意找茬。
问你自己：如果带着这种心情对观众表达，我看完是否满意？只有你认同这一段传达了想要的感情和强度才算满意。拿不准就说不满意并自己具体调整，切勿敷衍。不要凭空要求模型做不到的肌肉动作。
JSON对象仅使用强度数字的字符串为键，每段值为{{"seen":是否确实看到这段的布尔值,"evidence":"指出这段前后真实画面变化，能看清什么","feeling":"读出的情绪","perceived":0到100的整数,"satisfied":是否满意的布尔值,"lesson":"为何满意或不满意，下次自己要保留或修改的具体经验"}}。请如实写，不能凭目标猜画面。"""

if __name__=='__main__':
    p=Path('01-001')
    plans=read(p/'actor.json')['answer']
    f=render(boot(),p,plans,levels)
    print(ask(p,'review',critic(1,levels,plans),f))
