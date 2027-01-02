"""Blue R15 independent renderer for V2 and V3. Use Cubism Core's public C API for a fresh copy
of each animated ArtMesh, then deform the requested facial meshes before drawing.
No rendered frame or model file is modified.
"""
import ctypes as C
import os
from pathlib import Path
import numpy as np

I=C.c_int
P=C.POINTER
F=C.c_float
B=C.c_ubyte
U=C.c_ushort
V=C.c_void_p
S=C.c_char_p

def aligned(size):
    buf=C.create_string_buffer(size+63)
    return buf,(C.addressof(buf)+63)&~63

def core_path():
    """An installed, licensed Cubism Core can be selected on hosts without exported C symbols."""
    configured=os.environ.get('BLUE_CUBISM_CORE')
    if not configured:
        return None
    path=Path(configured)
    if not path.is_absolute() or not path.is_file():
        raise ValueError('BLUE_CUBISM_CORE must be an absolute local library filename')
    return str(path)

def render_order_api(sdk):
    """Cubism 6 uses a unified array. Blue R15 has only drawable entries."""
    for name in ("RenderOrders", "DrawableRenderOrders"):
        if hasattr(sdk, "csmGet" + name):
            return name
    # DrawableDrawOrders are authoring values, not resolved rendering indices.
    raise RuntimeError(
        "Cubism Core 缺少 csmGetRenderOrders 和 csmGetDrawableRenderOrders，"
        "请检查 BLUE_CUBISM_CORE 指向的 64 位库。"
    )


class Geometry:
    def __init__(self,source):
        core=core_path()
        if core is None:
            from live2d import _live2d
            core=_live2d.__file__
        sdk=self.sdk=C.CDLL(core)
        def bind(name,restype,*args):
            f=getattr(sdk,'csm'+name)
            f.argtypes=args
            f.restype=restype
            return f
        data=Path(source).read_bytes()
        self.raw,p=aligned(len(data))
        C.memmove(p,data,len(data))
        moc=bind('ReviveMocInPlace',V,V,C.c_uint)(p,len(data))
        if not moc:raise ValueError('Cubism.Core could not load .moc3')
        size=bind('GetSizeofModel',C.c_uint,V)(moc)
        self.buf,p=aligned(size)
        model=bind('InitializeModelInPlace',V,V,V,C.c_uint)(moc,p,size)
        if not model:raise ValueError('Cubism.Core could not create model')
        self.model=model
        self.update=bind('UpdateModel',None,V)
        def get(name,t):return bind('Get'+name,t,V)(model)
        def array(name,t,n):return np.ctypeslib.as_array(get(name,P(t)),(n,))
        count=get('ParameterCount',I)
        self.params=array('ParameterValues',F,count)
        ids=get('ParameterIds',P(S))
        self.mapping={ids[i].decode():i for i in range(count)}
        self.drawables=get('DrawableCount',I)
        n=self.drawables
        def meshes(name,t):return get('Drawable'+name,P(t))
        names=meshes('Ids',S)
        self.names=[names[i].decode().removeprefix('ArtMesh') for i in range(n)]
        self.opa=array('DrawableOpacities',F,n)
        self.order=array(render_order_api(sdk),I,n)
        self.flags=array('DrawableConstantFlags',B,n)
        self.parts=array('DrawableParentPartIndices',I,n)
        names=get('PartIds',P(S))
        self.part_names=[names[i].decode() for i in range(get('PartCount',I))]
        def multi(data,count,t,m):
            ptr=meshes(data,P(t))
            nums=meshes(count,I)
            return [np.ctypeslib.as_array(ptr[i],(nums[i]*m,)).reshape(-1,m) if nums[i] else np.empty((0,m)) for i in range(n)]
        self.points=multi('VertexPositions','VertexCounts',F,2)
        self.uv=multi('VertexUvs','VertexCounts',F,2)
        self.indices=multi('Indices','IndexCounts',U,1)
        for ii,vv in zip(self.indices,self.points):
            if ii.size%3 or np.any(ii>=len(vv)):raise ValueError('Cubism index bounds')
        self.masks=multi('Masks','MaskCounts',I,1)
        self.update(self.model)
    def pose(self,pose):
        for k,i in self.mapping.items():
            self.params[i]=pose.get(k.removeprefix('Param'),0.)
        self.update(self.model)
        return {name:self.points[i].copy() for i,name in enumerate(self.names)}

# Values in rest space. Slopes are relative to the eye line, never screen space.
extra_controls={
    'InnerL':[-1,1,0,'角色左眉内侧，负值压低眉头并略提眉尾，正值内高外低'],
    'InnerR':[-1,1,0,'角色右眉内侧，负值压低眉头并略提眉尾，正值内高外低'],
    'LidSlope':[-1,1,0,'两眼开合线的斜率，负值内眼角低、外眼角高，正值内高外低。与眉毛分开'],
    'LidSize':[.9,1.24,1,'眼眶高度输入，超过1更圆更大。第5版最多额外放大约5%'],
    'ClosedArc':[-1,0,0,'完全闭眼时，0为原来笑弧，-0.5接近平，-1反弯'],
    'IrisSize':[.65,1.12,1,'虹膜大小输入，变小会露出更多眼白。第5版会与眼眶大小一起计算'],
    'IrisLight':[.7,1,1,'虹膜和反光亮度。1为原色，调低会显深暗'],
    'LookX':[-1,1,0,'在EyeBallX上额外水平移瞳，负左正右。第5版会减弱同向叠加'],
    'LookY':[-1,1,0,'在EyeBallY上额外垂直移瞳，负下正上'],
    'LipCurve':[-1,1,0,'嘴角曲度，负值可明显下弯，正值上扬，闭嘴或开口均生效'],
    'LipWidth':[.8,2.1,1,'嘴巴宽度输入，与开合和嘴型分开。第5版最多额外放大约16%'],
    'LipHeight':[.55,1.65,1,'嘴巴高度输入，张开时更明显。第5版最多额外放大约11%'],
    'NeckMatch':[0,1,0,'脖子跟随面部乘色的比例，1完全跟随，0不跟随'],
    'FaceYaw':[-1,1,0,'额外横向转脸，负左正右，与小范围 AngleX 可叠加，单向约12像素'],
    'FacePitch':[-1,1,0,'额外俯仰，负值明显低头，正值抬头，与 AngleY 分开'],
    'JawDrop':[0,1,0,'下颌下降，带动下巴和口部，需另写 MouthOpenY 才会开口'],
    'WetEyes':[0,1,0,'下眼睑泪光，随眼睑开合与转头移动。只在想要眼眶含泪时使用'],
    'TearL':[0,1,0,'角色左脸泪滴位置。0无，0.1在眼角，越大越往下流，1到下颌淡出'],
    'TearR':[0,1,0,'角色右脸泪滴位置。单调从0升到1，控制流泪速度，不可倒流'],
    'Bow':[0,1,0,'从胸背前倾俯身，头向下和向前，1会下沉约60像素。与FacePitch分别控制姿势和视线'],
    'Shoulders':[-1,1,0,'双肩的升降。正值耸起，负值垮下，幅度约22像素，头部轻微跟随'],
    'Tremor':[0,1,0,'头颈微颤的振幅，0完全不颤，1每秒约4次、幅度约5像素，自己控制起止和消退，避免持续抖动'],
    'LipTremor':[0,1,0,'唇部轻颤的振幅，0为静止，1约两像素，随时间收放'],
    'Press':[0,1,0,'闭嘴抿成连续线，1为彻底抿紧且消除默认笑弧。LipCurve为0则平直，正上扬负下弯'],
    'Clench':[0,1,0,'咬紧程度。第4版起闭口时仅微露齿，不再分两排画牙。张口时由原生口型接替。'],
    'Converge':[0,1,0,'近距离注视时双眼的内聚程度。加大时视线聚在近处，过量易对眼'],
    'TuftFold':[0,1,0,'呆毛顺下贴近头顶的程度，1几乎贴平，缓慢改变比较自然'],
    'Furrow':[0,1,0,'两眉向眉心收紧，缩短眉眼间距，和Inner的倾角独立，过大会显严厉'],
    'LowerLids':[0,1,0,'下眼皮向上收紧，保留上眼皮和瞳孔高光，和单纯半闭眼不同'],
    'SweatL':[0,1,0,'角色左侧额角一滴细汗，0无，0.1凝聚，数值增加时下滑，1淡出'],
    'SweatR':[0,1,0,'角色右侧额角一滴细汗。分开控制，数值单调从0到1，避免倒流'],
    'OrbitalShade':[0,1,0,'沿眉骨下缘和上眼睑加深浅棕阴影，保留眼白和瞳孔高光，不改变睁眼度'],
    'LipTuck':[0,1,0,'闭口时下唇往里抿紧。第4版起略收窄唇线，与Press可以同时用，张嘴时淡出'],
    'CornerL':[-1,1,0,'单独牵拉角色左嘴角（画面右边），负值下压，正值上挑。张口、咬牙和闭嘴都能用'],
    'CornerR':[-1,1,0,'单独牵拉角色右嘴角（画面左边），负值下压，正值上挑，短时间改变可表现抽动'],
    'Recoil':[0,1,0,'上身向内缩紧，头颈下沉，肩膀相对耸起。1约下沉45像素，请自行控制收缩和松开的时间'],
    'BrowNear':[0,1,0,'将眉骨沿脸部方向移向上睫毛，保持眉形和倾角。近景0.8通常能消去约25像素的眉眼空隙'],
    'LashFlat':[0,1,0,'让上眼睑圆弧变得平直、视野收窄，保留下眼睑和虹膜。和眯眼叠加过多会显困'],
    'BrowTilt':[-1,1,0,'两眉绕各自中心再转动最多约24度。负值使眉头靠近眼睛、眉尾抬高，正值相反，叠加在Inner之上'],
    'ChestPulse':[0,1,0,'独立胸背纵向起伏振幅。1时半身景衣领上下各12像素，头颈略迟约9像素。频率由PulseHz设定。可在憋气时缩紧后短促发力，自己控制起落'],
    'ShoulderPulse':[0,1,0,'双肩局部短促抖动的振幅，最大约6像素，频率由PulseHz控制。由你决定起止与振幅，不抖整张脸'],
    'LipPulse':[0,1,0,'闭口时嘴角轻微起伏，最大每侧约1.5像素，频率由PulseHz控制。与Press合用，不会撑开嘴'],
    'PulseHz':[1,5,3.5,'局部振动的每秒次数，使用ChestPulse、ShoulderPulse或LipPulse才生效。请在振幅为0时定好频率，抖动时不要变频'],
    'ShrugL':[-1,1,0,'单独升降角色左肩外侧（画面右边），不带动头部，1时近景约22像素。配合手写关键帧可让肩头起落。'],
    'ShrugR':[-1,1,0,'单独升降角色右肩外侧（画面左边），不带动头部，1时近景约22像素。'],
    'LipFold':[0,1,0,'独立闭口控制，将上唇两侧向内压出两道浅弯，单处最多2像素，下唇随之出现轻微压痕，配合Puff与Press可看清抿住气时的唇线，张嘴完全淡出'],
    'LipSlant':[-1,1,0,'闭口唇线整体倾角，正数抬起画面右侧嘴角并压低另一侧，1约11度。配合Press使用，张口时淡出。'],
    'Puff':[0,1,0,'独立扩展，两颊轻轻鼓起，1时近景每侧向外约七像素，保持眼睛和唇形，可以配合闭口蓄气再松开'],
    'BrowFlat':[0,1,0,'独立扩展，减小眉线天然的弧度，接近平眉。不能降低眉毛位置，需要自己调BrowNear等'],
    'Turn':[-1,1,0,'独立扩展，带动额发、耳朵和脸部整体向侧面转动，负左正右，最大约22度。眼口形状保持，推荐单独使用，和FaceYaw叠加会减弱'],
    'Nod':[-1,1,0,'独立扩展，俯仰，负值低头正值仰头，最大约15度，与颈肩的前倾和后退分开'],
    'Lean':[-1,1,0,'独立扩展，从腰向画面两侧倾身，负左正右，头肩连动，近景极值约55像素。与BodyAngleZ叠加太多会出框'],
    'BrowVisible':[0,1,0,'独立渲染扩展。只让被刘海挡住的原眉线轻透出来，0沿用原遮挡，1时最多72%可见。'],
    'BrowThick':[0,1,0,'眉弓稍微加粗并加深，眉端更加清晰，保持眼睑和眼神不变'],
}
def changed(plans):
    return sorted({key for plan in plans.values() for kf in plan['keys']
                   for key in extra_controls.keys() & kf.keys() if kf[key]!=extra_controls[key][2]})

# New performances use the current mesh. Saved takes keep their own revision.
MESH_REVISION=9


def render_pose(pose, revision):
    """Resolve the final Blue R15 pose without feeding corrections into the track."""
    result = dict(pose, _revision=revision)
    if revision >= 7:
        # Cubism crossfades two different lash arcs here. Use only the
        # dominant arc, after interpolation, cue blending and idle blinks.
        # At equal opacity prefer the smile. The V3 blink at .351 stays native.
        for key in ("EyeLOpen", "EyeROpen"):
            opening = pose.get(key, 1.)
            if .15 < opening < .35:
                result[key] = .15 if opening <= .25 else .35
    return result


def soft_limit(value, knee, bound):
    """Odd, monotone, C1 response with an exactly linear region."""
    excess=abs(value)-knee
    if excess<=0:return value
    span=bound-knee
    return np.copysign(knee+span*np.tanh(excess/span),value)

def oscillation(raw,t):
    """Sample only actor-driven amplitudes. No emotional labels or preset events."""
    shoulder=raw.get('ShoulderPulse',0.)
    lips=raw.get('LipPulse',0.)
    if not shoulder and not lips:return raw
    p=raw.copy()
    phase=2*np.pi*t*raw.get('PulseHz',3.5)
    if shoulder:
        for side in 'LR':
            start=raw.get('Shrug'+side,0.)
            excursion=shoulder*.28*np.sin(phase)
            p['Shrug'+side]=np.clip(start+excursion,-1.,1.)
    if lips:
        p['LipSlant']=np.clip(raw.get('LipSlant',0.)+.47*lips*np.sin(phase-.42),-1.,1.)
    return p

def facial_response(raw):
    if raw.get('_revision',1)<5:return raw
    p=raw.copy()
    for key,knee,limit in (
        ('LidSlope',.22,.47), ('LowerLids',.31,.61), ('LashFlat',.26,.55),
        ('LidSize',.015,.047), ('IrisSize',.04,.105), ('ClosedArc',.55,.72),
        ('LipWidth',.05,.16), ('LipHeight',.04,.105), ('JawDrop',.2,.46),
        ('CornerL',.12,.33), ('CornerR',.12,.33), ('LipTremor',.25,.46),
    ):
        if key in p:
            rest=extra_controls[key][2]
            p[key]=rest+soft_limit(p[key]-rest,knee,limit)
    for key, natural, extended in (('Turn','AngleX','FaceYaw'), ('Nod','AngleY','FacePitch')):
        value=p.get(key,0.)
        if value*p.get(extended,0.)>0:
            f=min(1.,abs(value)*1.25)
            same=max(0.,p.get(natural,0.)*value/(45 if key=='Turn' else 30))
            p[extended]*=1.-f*(.55+.38*same)
    # An enlarged eye with a shrunken iris exaggerates the visible white much
    # more than either control alone. Limit their ratio, not each eye opening.
    aperture=p.get('LidSize',1.)
    iris=p.get('IrisSize',1.)
    if iris<1 and aperture>1:
        p['IrisSize']=1.-soft_limit(1.-raw['IrisSize'],.04,.105-.80*(aperture-1.))
    # Only attenuate the extra gaze when it adds to an existing native offset.
    # Keep opposite corrections intact so that the eye can still recenter.
    for axis in 'XY':
        key='Look'+axis
        native=p.get('EyeBall'+axis,0.)
        if key in p:
            overlap=abs(native) if native*p[key]>0 else 0.
            headroom=.84-.68*overlap
            p[key]=soft_limit(p[key],headroom*.42,headroom)
    if 'LipCurve' in p:
        curve=p['LipCurve']
        # Closed smiles retain the light native smile. Under jaw tension the
        # closed ribbon and all open mouth layers must share a modest bend.
        p['LipCurve']=soft_limit(curve,.55,.69) if curve>0 else soft_limit(curve,.18,.55)
    return p

def corner_pull(x,values):
    u=np.clip(x,-1.,1.)
    return .0045*u*u*np.where(u>=0,values.get("CornerL",0.),values.get("CornerR",0.))

def mouth_transition(points, pose, axis, up, x0, y0):
    """Blue R15 fades five oral layers in over the closed line at 0..0.15.

    Project the lining in face space, before yaw and pitch. Its center can be
    several pixels below the pressed lip. Both shapes must follow the same
    center while visible, including on the way back to a closed mouth.
    """
    lining = points['FaceDetail3']
    heights = lining @ up - y0
    offset = .5 * (heights.min() + heights.max())
    radius = max(.009, float(np.max(np.abs(lining @ axis - x0))))
    fade = min(1., max(0., pose.get('MouthOpenY', 0.) / .15))
    phase = fade * fade * (3. - 2. * fade)
    return offset, radius, phase


def mouth_bend(x, radius, curve, form):
    # The native smile already lifts the corners. Use a bounded arch with
    # zero slope at each corner so overscan vertices cannot turn into spikes.
    u = np.minimum((x / radius) ** 2, 1.)
    arch = u * (2. - u)
    return .00275 * curve * (1. - .25 * max(0., form)) * (arch - .43)


# Blue R15 has a mirrored 9 x 14 lash grid. The outer five columns carry
# the wing. Heights are in thousandths of a model unit relative to the
# adjoining lash, from its root to its tip. Keep the UV rows ordered as
# the lower skirt folds up so the pointed upper lashes retain their shape.
_LASH_ROWS = np.arange(9, dtype=np.float32)[:, None]
_BLINK_WING = .001 * np.maximum(
    [4.2, 4.85, 5.4, 7., 8.25] - _LASH_ROWS * [1.8, 1.2, .86, .92, .91],
    [-4.1, -1.45, -.45, -.8, -.85] + (8 - _LASH_ROWS) * .4,
).astype(np.float32)


def wing_weight(opening):
    # Only the normal blink uses this mesh. Smile eyes are a separate drawable.
    if opening < .35 or opening >= .82:
        return 0.
    t = min(1., (.82 - opening) / .33)
    return t * t * (3. - 2. * t)


def lash_corner_offset(mesh, side, up, weight):
    """Follow the eyelid in the face's local vertical, never in screen Y."""
    if mesh.shape != (9 * 14, 2):
        raise ValueError("Blue R15 eyelash grid mismatch")
    corrected = mesh.copy()
    grid = corrected.reshape(9, 14, 2)
    if side == 'R':
        grid = grid[:, ::-1]
    # The lash line crosses column 8 between UV rows 1 and 2.
    hinge = .5 * (grid[1, 8] + grid[2, 8])
    wing = grid[:, 9:]
    height = (wing - hinge) @ up
    wing += ((_BLINK_WING - height) * weight)[..., None] * up
    return corrected - mesh


def deform(points,values,t=0.):
    p={k:values.get(k,desc[2]) for k,desc in extra_controls.items()}
    # Track both native eye centers after all native head and torso deformations.
    centers={k:points['Eyewhite'+k].mean(0) for k in 'LR'}
    axis=centers['L']-centers['R']
    axis/=np.linalg.norm(axis)
    up=np.array([-axis[1],axis[0]],dtype=np.float32)
    for side,sign in [('L',1.),('R',-1.)]:
        center=centers[side]
        brow=points['Eyebrow'+side]
        bend=p['Inner'+side]
        x=((brow-brow.mean(0))@axis)*sign
        brow+=np.outer(-x*.55*bend-.005*abs(bend),up)
        brow-=axis*(sign*.002*abs(bend))
        brow-=p['Furrow']*(.005*up+.0025*sign*axis)
        weight_corner = (wing_weight(values.get('Eye'+side+'Open', 1.))
                         if values.get('_revision', 1) >= 9 else 0.)
        if weight_corner:
            # Work before the actor's lid slope and lash flattening. BrowNear
            # still measures the uncorrected lash, preserving the actor's brow.
            wing_delta = lash_corner_offset(points['Eyelash'+side], side, up, weight_corner)
        for name in ['Eyewhite','Eyelash','EyeClose']:
            mesh=points[name+side]
            delta=mesh-center
            x=delta@axis*sign
            y=delta@up
            displacement=-.38*x*p['LidSlope']
            if name=='Eyewhite' and values.get('_revision',1)>=5:
                # Rotating the lower lid along with the lash cuts a diagonal
                # notch in the iris during a sideways glance. Keep its arc.
                lower=np.clip(-y/.007,0.,1.)
                displacement*=1.-.88*lower*lower*(3.-2.*lower)
            if name=='EyeClose':
                displacement+=p['ClosedArc']*.011*(.53-(x/.015)**2)
            else:
                displacement+=y*(p['LidSize']-1)
                if p['LashFlat']:
                    arch=np.maximum(0.,1.-(x/.0165)**2)
                    weight=np.clip((y+.005)/.011,0,1) if name=='Eyewhite' else 1.
                    displacement-=p['LashFlat']*.0048*arch*weight*values.get('Eye'+side+'Open',1.)
                if name=='Eyewhite':
                    displacement+=np.maximum(-y,0)*(.42*p['LowerLids'])
            mesh+=np.outer(displacement,up)
        if p['BrowFlat']:
            # Reduce the arch without scaling the eyebrow or its thickness.
            x=(brow-brow.mean(0))@axis
            span=max(.0001,np.max(np.abs(x)))
            bend=.004*p['BrowFlat']*((x/span)**2-.40)
            brow+=np.outer(bend,up)
        if p['BrowNear']:
            lash_center=(points['Eyelash'+side]@up).mean()
            gap=np.clip((brow@up).mean()-lash_center-.011,0,.023)
            brow-=p['BrowNear']*gap*up
        if p['BrowTilt'] or p['BrowThick']:
            mid=brow.mean(0)
            local=brow-mid
            angle=-sign*np.deg2rad(24.*p['BrowTilt'])
            length=local@axis
            height=(local@up)*(1.+.42*p['BrowThick'])
            c,s=np.cos(angle),np.sin(angle)
            brow[:]=mid+np.outer(c*length-s*height,axis)+np.outer(s*length+c*height,up)
        if weight_corner:
            points['Eyelash'+side] += wing_delta * p['LidSize']
        iris=points['Irides'+side]
        iris+=(iris-iris.mean(0))*(p['IrisSize']-1.)
        iris+=axis*(.0036*p['LookX'])+up*(.0034*p['LookY'])
        if p['Converge']:iris-=axis*(sign*.0029*p['Converge'])
    if p['Puff']:
        center=(centers['L']+centers['R'])*.5
        cheek=points['Face']
        along=(cheek-center)@axis
        depth=(cheek-center)@up
        region=np.clip(1.-((depth+.032)/.024)**2,0.,1.)**2
        strength=np.clip((np.abs(along)-.021)/.023,0.,1.)
        cheek+=np.outer(.0037*p['Puff']*np.sign(along)*strength*region,axis)
    if p['TuftFold']:
        tuft=points['FrontHair2']
        height=tuft@up
        factor=.62 if values.get('_revision',2)>=2 else .82
        tuft-=np.outer((height-height.min())*factor*p['TuftFold'],up)
    # Each visible lip, mouth lining and teeth mesh shares the same local space.
    mouth=points['MouthClose']
    x0=((mouth@axis).min()+(mouth@axis).max())*.5
    y0=mouth.mean(0)@up
    revision = values.get('_revision', 1)
    if revision >= 6:
        offset, radius, phase = mouth_transition(points, values, axis, up, x0, y0)
    for name in ('MouthClose','FaceDetail','FaceDetail2','FaceDetail3','FaceDetail4','FaceDetail5'):
        mesh=points[name]
        x=mesh@axis-x0
        y=mesh@up-y0
        mesh+=np.outer(x*(p['LipWidth']-1),axis)
        if revision >= 6:
            # Move the closed line (and its ribbon) and the five oral meshes
            # together, preserving native opacity, layer order and keyframes.
            closed = name == 'MouthClose'
            local_y = y if closed else y - offset
            height = p['LipHeight'] * (1. if closed else .42 + .58 * phase)
            curve = p['LipCurve']
            if curve >= 0:
                bend = mouth_bend(x, radius, curve, values.get('MouthForm', 0.))
            else:
                bend = curve * .0031 * (np.minimum((x / .009)**2, 1.) - .32)
            bend += .4 * corner_pull(x / .009, p)
            mesh += np.outer(phase * offset + local_y * height - y + bend, up)
        elif revision>=5 and p['LipCurve']<0:
            # Evaluate in rest-space lip coordinates. Geometry outside the
            # corners must not keep bending quadratically (teeth and lining).
            u=np.clip(x/.009,-1.,1.)
            bend=p['LipCurve']*.0031*(u*u-.32)+.4*corner_pull(u,p)
            mesh+=np.outer(y*(p['LipHeight']-1)+bend,up)
        else:
            mesh+=np.outer(y*(p['LipHeight']-1)+p['LipCurve']*.006*((x/.009)**2-.38),up)
            if p['CornerL'] or p['CornerR']:
                gain=.4 if values.get('_revision',1)>=5 else 1.
                mesh+=np.outer(gain*corner_pull(x/.009,p),up)
    yaw,pitch,jaw=p['FaceYaw'],p['FacePitch'],p['JawDrop']
    if yaw or pitch or jaw:
        # Rotate the features around a shallow convex face. Preserve the ear
        # anchors and side contour. The jaw displacement falls off at the neck.
        pivot=(centers['L']+centers['R'])*.5
        for name,mesh in points.items():
            if name.startswith(('Eye','Irides','FaceDetail','Mouth','Nose')):
                x=(mesh-pivot)@axis
                z=np.clip(1-(x/.067)**2,.22,1)
                shift=.0085*yaw*z
                depth=.0075*pitch*z
                if name.startswith(('Mouth','FaceDetail')) and name!='FaceDetail6':
                    depth=depth*.72-.004*jaw
                if name.startswith('Eyebrow'):depth=depth*.72
                mesh+=np.outer(shift,axis)+np.outer(depth,up)
        chin=points['Face']
        x=(chin-pivot)@axis
        y=(chin-pivot)@up
        falloff=np.maximum(0,1-(x/.051)**2)*np.clip((-y-.021)/.039,0,1)
        chin+=np.outer(falloff,.003*yaw*axis+(.002*pitch-.0065*jaw)*up)
    bow,shoulders,shake=p['Bow'],p['Shoulders'],p['Tremor']
    if bow or shoulders or shake:
        phase=2*np.pi*t
        tremble=shake*np.array([.0028*np.sin(phase*4.3)+.0007*np.sin(phase*6.1),.0016*np.sin(phase*3.7)])
        anchor=(centers['L']+centers['R'])*.5
        for name,mesh in points.items():
            if name.startswith(('Objects','Legwear','Bottomwear','Footwear')):continue
            if name in ('Topwear','Neck','Layer') or name.startswith('Handwear'):
                # The lower torso and hands stay anchored. Follow the shoulder seam.
                weight=np.clip((mesh[:,1]-.075)/.15,0,1)
                weight=weight*weight*(3-2*weight)
                mesh[:,1]+=weight*(.014*shoulders-.018*bow)
                mesh+=np.outer(weight,tremble*.34)
            else:
                # Forward shift around the shoulders. Foreshorten the lower face.
                relative=mesh-anchor
                mesh+=.072*bow*relative
                mesh-=np.outer((relative@up)*.115*bow,up)
                mesh+=tremble+np.array([0.,.005*shoulders-.041*bow])
    if p['Recoil']:
        amount=p['Recoil']
        for name,mesh in points.items():
            if name.startswith(('Objects','Legwear','Bottomwear','Footwear')):continue
            if name in ('Topwear','Neck','Layer') or name.startswith('Handwear'):
                w=np.clip((mesh[:,1]-.08)/.145,0,1)
                w=w*w*(3-2*w)
                mesh[:,0]*=1.-.12*amount*w
                mesh[:,1]-=amount*w*(.019-.013*np.clip(np.abs(mesh[:,0])/.055,0,1))
            else:
                mesh[:,1]-=.030*amount
    if p['ShrugL'] or p['ShrugR']:
        # Apply the same continuous deltoid displacement to blouse and sleeve.
        # The neckline, hands and upper torso centre stay anchored.
        for name,mesh in points.items():
            if name!='Topwear' and not name.startswith('Handwear'):continue
            z=np.clip((mesh[:,1]-.125)/.105,0.,1.)
            z*=z*(3.-2.*z)
            lateral=np.clip((np.abs(mesh[:,0])-.017)/.045,0.,1.)
            lateral*=lateral*(3.-2.*lateral)
            activation=np.where(mesh[:,0]>=0,p['ShrugL'],p['ShrugR'])
            mesh[:,1]+=.012*activation*z*lateral
    if p['ChestPulse']:
        # Thoracic excursion around a fixed lower spine. Carry the head as a
        # unit, lagging the collar slightly. Blend down to zero at the waist.
        phase=2*np.pi*t*p['PulseHz']
        chest=.0086*p['ChestPulse']*np.sin(phase)
        skull=.0064*p['ChestPulse']*np.sin(phase-.53)
        for name,mesh in points.items():
            if name.startswith(('Objects','Legwear','Bottomwear','Footwear')):continue
            if name in ('Topwear','Neck','Layer') or name.startswith('Handwear'):
                w=np.clip((mesh[:,1]-.092)/.135,0,1)
                h=np.clip((mesh[:,1]-.229)/.052,0,1)
                mesh[:,1]+=w*w*(3-2*w)*(chest+h*h*(3-2*h)*(skull-chest))
            else:
                mesh[:,1]+=skull
    if p['LipTremor']:
        vibration=p['LipTremor']*.0012*np.sin(t*2*np.pi*4.6)
        for name in ('MouthClose','FaceDetail','FaceDetail2','FaceDetail3','FaceDetail4','FaceDetail5'):
            points[name]+=up*vibration
    return project_head(points,values,t)

def project_head(points, pose, t=0.):
    """Turn the Cubism head around the neck, preserving local feature proportions.

    Eyelids, iris, lashes and their masks share one rigid transform per orbit.
    The oral cavity, lip mesh, teeth and mouth line move as a single group.
    Keep the neck seam and shoulder line attached when the torso leans.
    """
    turn, nod, lean = (pose.get(k,0.) for k in ('Turn','Nod','Lean'))
    if not (turn or nod or lean):
        return points
    left,right = (points['Eyewhite'+side].mean(0) for side in 'LR')
    pivot = (left+right)*.5
    axis = left-right
    axis /= np.linalg.norm(axis)
    up = np.array([-axis[1],axis[0]])
    # The expression can already have native yaw and pitch. Spend only the
    # residual travel when turning farther in the same direction.
    yaw = pose.get('AngleX',0.)/45
    pitch = pose.get('AngleY',0.)/30
    turn *= (1.-.39*max(0.,yaw*turn))*(1.-.91*max(0.,pose.get('FaceYaw',0.)*turn))
    nod *= (1.-.30*max(0.,pitch*nod))*(1.-.77*max(0.,pose.get('FacePitch',0.)*nod))
    # Orthographic projection of the face on a shallow ellipsoid.
    a = np.deg2rad(22.)*turn
    b = np.deg2rad(15.)*nod
    def shift(x,y,z):
        z1 = z*np.cos(a)-x*np.sin(a)
        u = x*(np.cos(a)-1.)+z*np.sin(a)
        v = y*(np.cos(b)-1.)+z1*np.sin(b)
        return u*axis+v*up
    lips=shift(0.,-.036,.031)
    for side,center in (('L',left),('R',right)):
        offset=shift(float((center-pivot)@axis),0.,.020)
        for label in ('Eyebrow','Eyelash','Eyewhite','Irides','EyeClose'):
            points[label+side]+=offset
    for name,mesh in points.items():
        if name=='Nose':mesh+=shift(0.,-.018,.037)
        elif name=='FaceDetail6':mesh+=shift(0.,-.015,.020)
        elif name.startswith(('Mouth','FaceDetail')):mesh+=lips
        elif name=='Face':
            x=(mesh-pivot)@axis
            h=(mesh-pivot)@up
            weight=np.clip(1-(x/.06)**2,0.,1.)*np.clip((-h-.006)/.042,0.,1.)
            mesh+=np.outer(weight,shift(0.,-.052,.023))
            cheek=np.clip(1.-(h/.063)**2,0.,1.)
            mesh+=np.outer(cheek,.0036*turn*axis)
        elif name.startswith('Ears'):mesh-=shift(0.,0.,.012)
        elif name.startswith('FrontHair'):
            depth={'FrontHair':.020,'FrontHair2':.013,'FrontHair3':.009}.get(name,.008)
            mesh+=shift(0.,.025,depth)
        elif name=='BackHair':mesh-=shift(0.,0.,.007)
    # The neck pivots toward the turned side. Keep the hair fastened to the skull.
    if turn:
        lateral=.007*turn*axis
        for name,mesh in points.items():
            if name.startswith(('Objects','Legwear','Bottomwear','Footwear','Handwear')) or name in ('Topwear','Layer'):continue
            if name=='Neck':mesh+=np.outer(np.clip((mesh[:,1]-.25)/.05,0.,1.),lateral)
            else:mesh+=lateral
    if lean:
        anchor=np.array([0.,.145])
        angle=np.deg2rad(-9.)*lean
        co,si=np.cos(angle),np.sin(angle)
        rotation=np.array([[co,si],[-si,co]])
        for name,mesh in points.items():
            if name.startswith(('Objects','Legwear','Bottomwear','Footwear')):continue
            rotated=(mesh-anchor)@rotation+anchor
            if name in ('Topwear','Neck','Layer') or name.startswith('Handwear'):
                weight=np.clip((mesh[:,1]-.105)/.133,0.,1.)
                mesh+=((weight*weight*(3.-2.*weight))[:,None])*(rotated-mesh)
            else:mesh[:]=rotated
    return points

def orbital_shade(g,points,pose):
    strength=pose.get('OrbitalShade',0.)
    if not strength:return
    axis=points['EyewhiteL'].mean(0)-points['EyewhiteR'].mean(0)
    axis/=np.linalg.norm(axis)
    up=np.array([-axis[1],axis[0]])
    g.glDisable(g.GL_TEXTURE_2D)
    for side,sign in [('L',1),('R',-1)]:
        eye=points['Eyewhite'+side]
        center=eye.mean(0)
        height=(eye@up).max()-center@up
        radius=.018
        for y0,y1,a0,a1 in [(-.005,.001,0.,.46),(.001,.012,.46,0.)]:
            g.glBegin(g.GL_TRIANGLE_STRIP)
            for x in np.linspace(-1,1,33):
                arch=1-x*x
                lid=height*(.50+.53*arch)-.38*x*radius*pose.get('LidSlope',0.)
                for offset,alpha in [(y0,a0),(y1,a1)]:
                    pt=center+axis*(sign*x*radius)+up*(lid+offset)
                    g.glColor4f(.50,.245,.235,alpha*strength*arch)
                    g.glVertex2f(*pt)
            g.glEnd()
    g.glEnable(g.GL_TEXTURE_2D)

def lip_weight(pose):
    if pose.get('_revision',2)>=4:
        # Only replace the closed lip. Cubism already fades the open mouth in
        # between 0 and 0.15. A second fade here makes a ghost of both shapes.
        tension=max(pose.get('LipTuck',0.),pose.get('Clench',0.),pose.get('Press',0.),
                    -pose.get('LipCurve',0.),abs(pose.get('LipSlant',0.)),pose.get('LipFold',0.))
        fade=min(1.,tension/.24)
        return fade*fade*(3-2*fade)
    return max(pose.get('LipTuck',0.),pose.get('Clench',0.),pose.get('Press',0.))*max(0.,1.-pose.get('MouthOpenY',0.)*4)

def lip_profile(pose):
    """Half width, bend, and half gap in face coordinates. No doubled teeth."""
    jaw=pose.get('Clench',0.)
    tuck=pose.get('LipTuck',0.)
    width=.00865*(1.+.36*np.tanh((pose.get('LipWidth',1.)-1.)/.52))
    width*=1.-.10*tuck
    bend=.0021*np.tanh(pose.get('LipCurve',0.)*1.3)-.0003*jaw
    gap=(.00072 if pose.get('_revision',1)>=5 else .00118)*jaw*jaw
    return width,bend,gap

def lip_ribbon(g,points,pose,strength):
    # The two lip edges share their corners. The gap only opens at the
    # centre and only at high tension. Feather both silhouettes in the mesh.
    axis=points['EyewhiteL'].mean(0)-points['EyewhiteR'].mean(0)
    axis/=np.linalg.norm(axis)
    up=np.array([-axis[1],axis[0]])
    origin=points['MouthClose'].mean(0)
    slant=pose.get('LipSlant',0.)
    if slant:
        co,si=np.cos(.192*slant),np.sin(.192*slant)
        axis,up=axis*co+up*si,up*co-axis*si
    width,bend,gap=lip_profile(pose)
    xs=np.linspace(-1.,1.,39)
    offset=bend*(xs*xs-.32)+.45*corner_pull(xs,pose)
    fold=pose.get('LipFold',0.)
    if fold:
        offset+=fold*.00078*(np.cos(xs*np.pi*2)-.24)*np.sqrt(np.maximum(0,1.-xs*xs))
    centers=origin+np.outer(xs*width,axis)+np.outer(offset,up)
    taper=np.sqrt(np.maximum(0,1.-xs*xs))
    opening=gap*taper**2
    edge=(.00061+.00013*pose.get('Press',0.))*taper
    ink=(.39,.18,.145)
    blush=(.68,.31,.245)
    ivory=(.98,.90,.82)
    shade=(.81,.63,.53)
    rows=[(opening+edge+.00076,blush,0.),
          (opening+edge*.55,ink,.94),
          (opening,ink,1.)]
    if gap:
        rows.extend([(opening*.78,shade,1.),(-opening*.78,ivory,1.),(-opening,ink,.95)])
    rows.extend([(-opening-edge*.50,ink,.85),(-opening-edge-.00074,blush,0.)])
    if fold:
        # Soft compression crease below a tucked lip. Taper to zero before the corners.
        crease=np.maximum(0.,1.-1.4*xs**2)**2
        rows.extend([(-opening-edge-.0015,blush,fold*.26*crease),
                     (-opening-edge-.0024,blush,0.)])
    for a,b in zip(rows,rows[1:]):
        g.glBegin(g.GL_TRIANGLE_STRIP)
        for i,center in enumerate(centers):
            for dist,color,alpha in (a,b):
                g.glColor4f(*color,strength*(alpha if np.isscalar(alpha) else alpha[i])*min(1.,3*taper[i]))
                g.glVertex2f(*(center+up*dist[i]))
        g.glEnd()

def pressed_lip(g,points,pose,closed_alpha=1.):
    strength=lip_weight(pose)*closed_alpha
    if not strength:return
    g.glDisable(g.GL_TEXTURE_2D)
    if pose.get('_revision',2)>=4:
        lip_ribbon(g,points,pose,strength)
        g.glEnable(g.GL_TEXTURE_2D)
        return
    axis=points['EyewhiteL'].mean(0)-points['EyewhiteR'].mean(0)
    axis/=np.linalg.norm(axis)
    up=np.array([-axis[1],axis[0]])
    center=points['MouthClose'].mean(0)
    jaw=pose.get('Clench',0.)
    tuck=pose.get('LipTuck',0.)*(1-jaw)
    rev=pose.get('_revision',2)
    width=.0092*pose.get('LipWidth',1.)*(1+(.12 if rev<2 else .025)*jaw)
    width*=1-.12*tuck
    bend=pose.get('LipCurve',0.)*.0049
    def strip(top,bottom,c1,c2,alpha=1.):
        g.glBegin(g.GL_TRIANGLE_STRIP)
        for x in np.linspace(-1.,1.,33):
            pt=center+axis*(x*width)+up*(bend*(x*x-.35))
            if rev>=2:pt+=up*(jaw*.0009*(.5-x*x))
            if tuck:pt+=up*(tuck*.00165*(.35-x*x+.18*np.cos(x*np.pi*2)))
            if pose.get("CornerL") or pose.get("CornerR"):pt+=up*corner_pull(x,pose)
            d=(1.-x*x)**.54
            for extent,color in [(top,c1),(bottom,c2)]:
                g.glColor4f(*color,strength*alpha)
                g.glVertex2f(*(pt+up*(d*extent)))
        g.glEnd()
    h=.0034*jaw
    if tuck and rev>=3:
        strip(.0016,-.0019,(.83,.51,.43),(.8,.42,.36),.58*tuck)
    elif tuck:
        strip(.00245,-.0032,(.95,.65,.57),(.91,.44,.39),.46*tuck)
        strip(-.0032,-.0042,(.57,.26,.21),(.76,.36,.32),.58*tuck)
        strip(-.0013,-.0024,(1.,.92,.81),(1.,.82,.71),.75*tuck)
    if rev>=2 and jaw:
        strip(h+.00184,-h-.00158,(.57,.26,.21),(.74,.41,.35),.35*jaw)
    strip(h+.00116,-h-.00106,(.65,.30,.22),(.74,.40,.31),.39)
    strip(h+.00078,-h-.00072,(.42,.18,.14),(.64,.33,.26))
    if jaw:
        strip(h,-h,(.78,.67,.63),(1.,.98,.91),min(1.,jaw*3))
        strip(h*.43,-h*.62,(1.,.99,.94),(1.,.98,.91),min(1.,jaw*3))
        strip(.00045,-.0004,(.68,.44,.39),(.72,.51,.43),jaw*.72)
    g.glEnable(g.GL_TEXTURE_2D)

def moisture(g,points,pose):
    """Translucent meniscus and tear meshes attached to the animated lower lid."""
    wet=pose.get('WetEyes',0.)
    if not (wet or pose.get('TearL') or pose.get('TearR') or pose.get('SweatL') or pose.get('SweatR')):return
    g.glDisable(g.GL_TEXTURE_2D)
    a=points['EyewhiteL'].mean(0)-points['EyewhiteR'].mean(0)
    a/=np.linalg.norm(a)
    up=np.array([-a[1],a[0]])
    def drop(center,rx,ry,color):
        g.glColor4f(*color)
        g.glBegin(g.GL_TRIANGLE_FAN)
        g.glVertex2f(*center)
        for angle in np.linspace(0,2*np.pi,17):
            g.glVertex2f(*(center+a*rx*np.cos(angle)+up*ry*np.sin(angle)))
        g.glEnd()
    for side,sign in [('R',-1.),('L',1.)]:
        travel=pose.get('Tear'+side,0.)
        eye=points['Eyewhite'+side]
        center=eye.mean(0)
        bead=pose.get('Sweat'+side,0.)
        if 0<bead<1:
            intensity=min(1.,bead*8,(1-bead)*6)
            pt=center+sign*.0185*a+(.012-bead*.036)*up
            drop(pt,.00255,.0042,(.41,.56,.64,.59*intensity))
            drop(pt+.0005*up,.00225,.0039,(.83,.94,1.,.91*intensity))
            drop(pt+.0017*up-.0005*a,.0009,.0014,(1.,1.,1.,intensity))
        base=eye@up
        offset=(base.min()-base.mean())*.88
        opening=pose.get('Eye'+side+'Open',1.)
        center=center+up*(offset-.00035+.0006*(1-opening))
        slope=-pose.get('LidSlope',0.)*.36
        if pose.get('_revision',1)>=5:
            # The tear line follows the softened lower lid as the eye opens.
            slope*=1.-.88*np.clip((opening-.35)/.5,0.,1.)
        def lid(t):
            return center+a*(sign*.012*t)+up*(.0032*t*t*opening+slope*.012*t)
        if wet:
            g.glBegin(g.GL_TRIANGLE_STRIP)
            for t in np.linspace(-.82,.97,24):
                pt=lid(t)
                half=(1-t*t)**.6*.0018*wet
                g.glColor4f(.9,.98,1.,.88*wet);g.glVertex2f(*(pt+half*up))
                g.glColor4f(.49,.72,.81,.56*wet);g.glVertex2f(*(pt-half*up))
            g.glEnd()
            drop(lid(.55),.0024*wet,.00165*wet,(1.,1.,1.,.94*wet))
        if 0<travel<1:
            opacity=min(travel*9,(1-travel)*7,1)
            start=lid(.66)
            destination=points['MouthClose'].mean(0)+sign*.021*a-.006*up
            def path(t):
                return start*(1-t)+destination*t+(.002*a*sign+np.array([0,-.003]))*np.sin(t*np.pi)
            g.glBegin(g.GL_TRIANGLE_STRIP)
            for t in np.linspace(0,travel,18):
                pt=path(t)
                g.glColor4f(.51,.82,.94,.42*opacity);g.glVertex2f(*(pt-a*.001))
                g.glColor4f(.93,.99,1.,.78*opacity);g.glVertex2f(*(pt+a*.001))
            g.glEnd()
            pt=path(travel)
            drop(pt,.0023,.0034,(.55,.81,.95,.65*opacity))
            drop(pt-.00065*a+.0008*up,.00085,.0017,(1,1,1,.96*opacity))
    g.glEnable(g.GL_TEXTURE_2D)

class IrisMask:
    """Filter the moving eye-white's alpha in model space, independently per eye."""

    SIZE = 256

    def __init__(self, g):
        self.texture = g.glGenTextures(1)
        self.fbo = g.glGenFramebuffers(1)
        previous = g.glGetIntegerv(g.GL_DRAW_FRAMEBUFFER_BINDING)
        g.glActiveTexture(g.GL_TEXTURE1)
        try:
            target = g.GL_TEXTURE_2D
            g.glBindTexture(target, self.texture)
            g.glTexImage2D(target, 0, g.GL_RGBA8, self.SIZE, self.SIZE, 0,
                           g.GL_RGBA, g.GL_UNSIGNED_BYTE, None)
            for axis in (g.GL_TEXTURE_WRAP_S, g.GL_TEXTURE_WRAP_T):
                g.glTexParameteri(target, axis, g.GL_CLAMP_TO_EDGE)
            g.glTexParameteri(target, g.GL_TEXTURE_MAG_FILTER, g.GL_LINEAR)
            g.glTexParameteri(target, g.GL_TEXTURE_MIN_FILTER, g.GL_LINEAR_MIPMAP_LINEAR)
            g.glBindFramebuffer(g.GL_DRAW_FRAMEBUFFER, self.fbo)
            g.glFramebufferTexture2D(g.GL_DRAW_FRAMEBUFFER, g.GL_COLOR_ATTACHMENT0,
                                     target, self.texture, 0)
            if g.glCheckFramebufferStatus(g.GL_DRAW_FRAMEBUFFER) != g.GL_FRAMEBUFFER_COMPLETE:
                raise RuntimeError("Blue iris mask framebuffer is incomplete")
        finally:
            g.glBindFramebuffer(g.GL_DRAW_FRAMEBUFFER, previous)
            g.glActiveTexture(g.GL_TEXTURE0)

    def draw(self, g, emit, mask, iris, white_points, iris_points):
        # Square bounds keep a nearly closed eye from stretching the filter.
        # The transparent border also masks the iris when looking sideways.
        low, high = white_points.min(0), white_points.max(0)
        span = max(float(max(high - low)) * 1.2, 1.e-6)
        origin = (low + high - span) * .5
        x, y = origin
        previous = g.glGetIntegerv(g.GL_DRAW_FRAMEBUFFER_BINDING)
        g.glPushAttrib(g.GL_VIEWPORT_BIT | g.GL_COLOR_BUFFER_BIT | g.GL_CURRENT_BIT |
                       g.GL_ENABLE_BIT)
        g.glMatrixMode(g.GL_PROJECTION)
        g.glPushMatrix()
        g.glLoadIdentity()
        g.glOrtho(x, x + span, y, y + span, -1., 1.)
        g.glMatrixMode(g.GL_MODELVIEW)
        g.glPushMatrix()
        g.glLoadIdentity()
        try:
            g.glBindFramebuffer(g.GL_DRAW_FRAMEBUFFER, self.fbo)
            g.glViewport(0, 0, self.SIZE, self.SIZE)
            g.glDisable(g.GL_SCISSOR_TEST)
            g.glDisable(g.GL_ALPHA_TEST)
            g.glDisable(g.GL_STENCIL_TEST)
            g.glDisable(g.GL_BLEND)
            g.glClearColor(1., 1., 1., 0.)
            g.glClear(g.GL_COLOR_BUFFER_BIT)
            g.glColorMask(False, False, False, True)
            g.glColor4f(1., 1., 1., 1.)
            emit(mask)
        finally:
            g.glBindFramebuffer(g.GL_DRAW_FRAMEBUFFER, previous)
            g.glPopMatrix()
            g.glMatrixMode(g.GL_PROJECTION)
            g.glPopMatrix()
            g.glMatrixMode(g.GL_MODELVIEW)
            g.glPopAttrib()

        # Modulate the atlas with (1, 1, 1, coverage). The texture coordinates
        # use the actual deformed vertices, including gaze, tilt and head turns.
        g.glActiveTexture(g.GL_TEXTURE1)
        g.glBindTexture(g.GL_TEXTURE_2D, self.texture)
        g.glGenerateMipmap(g.GL_TEXTURE_2D)
        g.glTexEnvi(g.GL_TEXTURE_ENV, g.GL_TEXTURE_ENV_MODE, g.GL_MODULATE)
        g.glEnable(g.GL_TEXTURE_2D)
        g.glClientActiveTexture(g.GL_TEXTURE1)
        g.glEnableClientState(g.GL_TEXTURE_COORD_ARRAY)
        uv = np.ascontiguousarray((iris_points - origin) / span, dtype=np.float32)
        g.glTexCoordPointer(2, g.GL_FLOAT, 0, uv)
        g.glClientActiveTexture(g.GL_TEXTURE0)
        g.glActiveTexture(g.GL_TEXTURE0)
        try:
            emit(iris)
        finally:
            g.glClientActiveTexture(g.GL_TEXTURE1)
            g.glDisableClientState(g.GL_TEXTURE_COORD_ARRAY)
            g.glClientActiveTexture(g.GL_TEXTURE0)
            g.glActiveTexture(g.GL_TEXTURE1)
            g.glDisable(g.GL_TEXTURE_2D)
            g.glActiveTexture(g.GL_TEXTURE0)


class BlueGL:
    """The R15 uses one texture, normal blending and two single-artmesh iris masks."""
    def __init__(self,root):
        import pygame as pg
        from OpenGL import GL as gl
        self.iris_mask = None
        self.model=Geometry(Path(root)/'Blue-R15-HD.moc3')
        assert all(self.model.flags==4)
        assert gl.glGetIntegerv(gl.GL_STENCIL_BITS)>=1
        surface=pg.image.load(str(Path(root)/'Blue-R15-HD.8192/texture_00.png'))
        self.texture=gl.glGenTextures(1)
        gl.glActiveTexture(gl.GL_TEXTURE0)
        target=gl.GL_TEXTURE_2D
        gl.glBindTexture(target,self.texture)
        gl.glTexImage2D(target,0,gl.GL_RGBA,*surface.get_size(),0,gl.GL_RGBA,gl.GL_UNSIGNED_BYTE,pg.image.tobytes(surface,'RGBA',True))
        gl.glTexParameteri(target,gl.GL_TEXTURE_MAG_FILTER,gl.GL_LINEAR)
        gl.glTexParameteri(target,gl.GL_TEXTURE_MIN_FILTER,gl.GL_LINEAR_MIPMAP_LINEAR)
        gl.glGenerateMipmap(target)

    def draw(self,pose,scale,offset,width,height,t=0.):
        from OpenGL import GL as g
        q=self.model
        native=q.pose(pose)
        pose=facial_response(oscillation(pose,t))
        points=deform(native,pose,t)
        basecolor=[pose.get('Face'+s,1.) for s in ('Red','Green','Blue')]
        for k,i in q.mapping.items():
            if abs(q.params[i]-pose.get(k[5:],0.))>.001:raise ValueError(k)
        g.glPushAttrib(g.GL_ALL_ATTRIB_BITS)
        g.glPushClientAttrib(g.GL_CLIENT_VERTEX_ARRAY_BIT)
        g.glUseProgram(0)
        for attr in range(g.glGetIntegerv(g.GL_MAX_VERTEX_ATTRIBS)):g.glDisableVertexAttribArray(attr)
        g.glBindBuffer(g.GL_ARRAY_BUFFER,0);g.glBindBuffer(g.GL_ELEMENT_ARRAY_BUFFER,0)
        g.glMatrixMode(g.GL_PROJECTION);g.glPushMatrix();g.glLoadIdentity()
        g.glMatrixMode(g.GL_MODELVIEW);g.glPushMatrix();g.glLoadIdentity()
        z=pose.get('Approach',0.)
        g.glTranslatef(pose.get('PositionX',0.),offset-.63*scale*z+pose.get('PositionY',0.),0)
        size=2.*scale*(1.+z)
        g.glScalef(size,size*width/height,1)
        g.glViewport(0,0,width,height)
        g.glActiveTexture(g.GL_TEXTURE0);g.glClientActiveTexture(g.GL_TEXTURE0)
        g.glEnable(g.GL_TEXTURE_2D);g.glBindTexture(g.GL_TEXTURE_2D,self.texture)
        g.glTexEnvi(g.GL_TEXTURE_ENV,g.GL_TEXTURE_ENV_MODE,g.GL_MODULATE)
        g.glDisable(g.GL_CULL_FACE);g.glDisable(g.GL_DEPTH_TEST)
        g.glEnable(g.GL_BLEND);g.glBlendFunc(g.GL_SRC_ALPHA,g.GL_ONE_MINUS_SRC_ALPHA)
        g.glEnableClientState(g.GL_VERTEX_ARRAY);g.glEnableClientState(g.GL_TEXTURE_COORD_ARRAY)
        def emit(i):
            assert i>=0
            g.glVertexPointer(2,g.GL_FLOAT,0,points[q.names[i]])
            g.glTexCoordPointer(2,g.GL_FLOAT,0,q.uv[i].copy())
            g.glDrawElements(g.GL_TRIANGLES,q.indices[i].size,g.GL_UNSIGNED_INT,q.indices[i].ravel().astype(np.uint32))
        for i in q.order.argsort():
            if q.names[i]=='EyewhiteL':orbital_shade(g,points,pose)
            if q.names[i]=='FrontHair3':
                closed=q.opa[q.names.index('MouthClose')] if pose.get('_revision',2)>=4 else 1.
                pressed_lip(g,points,pose,closed)
                moisture(g,points,pose)
            if q.opa[i]<.0001:continue
            mask=q.masks[i].flatten()
            soft_mask = len(mask) == 1 and pose.get('_revision', 1) >= 8
            if len(mask) and not soft_mask:
                g.glEnable(g.GL_STENCIL_TEST);g.glStencilMask(0xff)
                g.glClearStencil(0);g.glClear(g.GL_STENCIL_BUFFER_BIT)
                g.glStencilFunc(g.GL_ALWAYS,1,0xff);g.glStencilOp(g.GL_KEEP,g.GL_KEEP,g.GL_REPLACE)
                g.glEnable(g.GL_ALPHA_TEST);g.glAlphaFunc(g.GL_GREATER,.32)
                g.glColorMask(False,False,False,False);g.glColor4f(1,1,1,1)
                for j in mask:emit(j)
                g.glDisable(g.GL_ALPHA_TEST);g.glColorMask(True,True,True,True)
                g.glStencilFunc(g.GL_EQUAL,1,0xff);g.glStencilOp(g.GL_KEEP,g.GL_KEEP,g.GL_KEEP)
            rgb=basecolor if q.part_names[q.parts[i]]=='PartFace' else [1,1,1]
            if q.names[i]=='Neck':rgb=[1+(c-1)*pose.get('NeckMatch',0.) for c in basecolor]
            if q.names[i].startswith('Irides'):rgb=[c*pose.get('IrisLight',1.) for c in rgb]
            if q.names[i].startswith('Eyebrow') and pose.get('BrowThick'):
                rgb=[c*(1.-pose['BrowThick']*.34) for c in rgb]
            alpha=q.opa[i]
            if q.names[i]=='FrontHair2' and pose.get('_revision',2)>=2:
                alpha*=1-np.clip((pose.get('TuftFold',0.)-.40)/.54,0,1)
            if q.names[i]=='MouthClose':alpha*=1-lip_weight(pose)
            g.glColor4f(*rgb,alpha)
            if soft_mask:
                if self.iris_mask is None:
                    self.iris_mask = IrisMask(g)
                j = int(mask[0])
                self.iris_mask.draw(g, emit, j, i, points[q.names[j]], points[q.names[i]])
            elif (pose.get('_revision', 1) >= 9 and q.names[i] in ('EyelashL', 'EyelashR')
                  and wing_weight(pose.get('Eye'+q.names[i][-1]+'Open', 1.))):
                # Coarser mip levels bleed adjacent atlas art into the folded tip.
                g.glTexParameterf(g.GL_TEXTURE_2D, g.GL_TEXTURE_MAX_LOD, 3.25)
                try:
                    emit(i)
                finally:
                    g.glTexParameterf(g.GL_TEXTURE_2D, g.GL_TEXTURE_MAX_LOD, 1000.)
            else:
                emit(i)
                if len(mask):g.glDisable(g.GL_STENCIL_TEST)
        # Only the portion hidden by opaque bangs is eligible for a light overlay.
        # Preserve the model's actual brow texture, shape, motion and visible parts.
        visible=pose.get('BrowVisible',0.)
        if visible>0:
            g.glEnable(g.GL_STENCIL_TEST)
            g.glStencilMask(0xff)
            g.glClearStencil(0)
            g.glClear(g.GL_STENCIL_BUFFER_BIT)
            g.glStencilFunc(g.GL_ALWAYS,1,0xff)
            g.glStencilOp(g.GL_KEEP,g.GL_KEEP,g.GL_REPLACE)
            g.glEnable(g.GL_ALPHA_TEST)
            g.glAlphaFunc(g.GL_GREATER,.5)
            g.glColorMask(False,False,False,False)
            g.glColor4f(1,1,1,1)
            for i,name in enumerate(q.names):
                if name.startswith('FrontHair') and q.opa[i]>.5:
                    emit(i)
            g.glDisable(g.GL_ALPHA_TEST)
            g.glColorMask(True,True,True,True)
            g.glStencilFunc(g.GL_EQUAL,1,0xff)
            g.glStencilOp(g.GL_KEEP,g.GL_KEEP,g.GL_KEEP)
            for side in 'LR':
                i=q.names.index('Eyebrow'+side)
                tint=1.-pose.get('BrowThick',0.)*.34
                g.glColor4f(tint,tint,tint,.72*visible*q.opa[i])
                emit(i)
            g.glDisable(g.GL_STENCIL_TEST)
        g.glPopMatrix();g.glMatrixMode(g.GL_PROJECTION);g.glPopMatrix()
        g.glPopClientAttrib();g.glPopAttrib()
