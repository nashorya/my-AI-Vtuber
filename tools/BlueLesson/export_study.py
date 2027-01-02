"""Verify per-clip lineage and emit an offline browser plus raw notes."""
from course import *
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED
import csv,io

def control_table():
    table=io.StringIO()
    rows=csv.writer(table)
    rows.writerow(['类别','关键帧名称','原模型 ID','最小值','最大值','初始值','作用','补充说明'])
    for group,group_controls in [('原模型',channels),('舞台',placement),
                                 ('脸部乘色',face_color),('独立渲染器扩展',extra_controls)]:
        for name,desc in group_controls.items():
            model_id='Param'+name if group_controls is channels else ''
            if group_controls is face_color:
                model_id='PartFace'
                desc=[*desc,'面部'+dict(FaceRed='红',FaceGreen='绿',FaceBlue='蓝')[name]+'色乘数，1 为原色，降低数值会减弱该颜色。']
            rows.writerow([group,name,model_id,*desc, *([''] if len(desc)==4 else [])])
    return table.getvalue().encode('utf-8-sig')

def audit(rec,decode=False):
    root=Path(rec['folder'])
    plans=read(root/(rec['plan_source']+'.json'))
    feedback=read(root/(rec['review_source']+'.json'))
    assert rec['model']==plans['model']==feedback['model']=='gemini-helium-low'
    assert rec['plans']==plans['answer'] and rec.get('initial_verdict',rec['verdict'])==feedback['answer']
    compile_plan(rec['plans'],rec['targets'],hold=rec.get('hold',False),seconds=rec.get('seconds',5))
    assert changed(rec['plans'])==rec.get('extensions',[])
    checked(rec['verdict'],rec['targets'])
    movie=root/rec['video']
    assert rec['sha256']==feedback['mp4_sha256']==sha(movie.read_bytes())
    if rec.get('replay'):
        assert plans['mp4_sha256']==sha((Path(rec['replay'])/'full.mp4').read_bytes())
    if rec.get('reference'):
        assert plans['reference_sha256']==sha((Path(rec['reference'])/'full.mp4').read_bytes())
    if rec.get('example'):
        ref=rec['example']
        assert plans['reference_sha256']==ref['sha256']==sha((Path('references')/ref['bvid']/'source.mp4').read_bytes())
    if rec.get('slow_sha256'):
        slow=root/'slow.mp4'
        assert rec['slow_sha256']==feedback['slow_sha256']==sha(slow.read_bytes())
        if decode:assert stream_hash(slow)==stream_hash(movie)
    if 'recheck' in rec:
        check=read(root/'confirm.json')
        assert check['model']==rec['model'] and check['mp4_sha256']==rec['sha256']
        assert check['answer']==rec['recheck']['verdict']
        assert rec['verdict']=={**feedback['answer'],**check['answer']}
    if decode:
        n=int(sp.check_output(['ffprobe','-v','error','-count_frames','-select_streams','v:0','-show_entries','stream=nb_read_frames','-of','csv=p=0',str(movie)]))
        assert n==rec.get("seconds",5)*FPS*len(rec['targets'])
    return movie

def make(output,decode=False):
    entries=results()
    records=progress(entries)
    output=Path(output)
    temp=output.with_suffix('.tmp')
    lines=io.StringIO()
    csvw=csv.writer(lines)
    csvw.writerow(['情绪','强度','尝试','回看自评','满意','感受','意图','回看证据','心得','原片','开始秒','结束秒','回看时间 UTC','渲染方式','扩展参数','练习情境'])
    prev={}
    selected={}
    with ZipFile(temp,'w',ZIP_DEFLATED) as z:
        template=Path(__file__).with_name('watch_template.html').read_text(encoding='utf8')
        data=encode(dict(topics=topics,records=entries,best=records,extended=extra_controls)).replace('<','\\u003c')
        z.writestr('index.html',template.replace('__DATA__',data))
        z.writestr('journal.jsonl',''.join(encode(x)+'\n' for x in entries))
        z.writestr('accepted.json',encode(records))
        z.writestr('controls.csv',control_table())
        if Path('references/guide.json').exists():
            for path in Path('references').rglob('*.json'):
                if path.name in ('lesson.json','guide.json','source.json','summary.json','watch.json','movement.json','supplemental.json'):
                    z.write(path)
        if Path('everyday/lessons.json').exists():
            daily=read('everyday/lessons.json')
            for item in daily['takes']:
                path=Path(item['video'])
                assert sha(path.read_bytes())==item['sha256']
                z.write(path,compress_type=ZIP_STORED)
                z.write(path.with_name('experience.json'))
            z.write('everyday/lessons.json')
            if Path('everyday/recap.json').exists():z.write('everyday/recap.json')
            z.write('everyday/accepted-params.json')
        for name in ('replay.py','perform.py','study.py','blue_mesh.py','blue36.json','REPLAY.md'):
            z.write(Path(__file__).with_name(name),'renderer/'+name)
        z.writestr('controls.json',encode(dict(cubism=channels,placement=placement,PartFaceMultiplyColor=face_color,extensions=extra_controls,rest=REST,
            fps=FPS,size=[W,H],interpolation='smoothstep',prefix='Param',
            framing=dict(upper=[3.02,-1.48],close=[3.94,-2.27]),pivot=.63)))
        for note in sorted(Path('reflection').glob('*/notes.json')):
            raw=note.with_name('think.json')
            assert read(raw)['mp4_sha256']==sha((Path(read(note)['source'])/'full.mp4').read_bytes())
            assert read(note)['answer']==read(raw)['answer']
            z.write(note)
            z.write(raw)
        for x in entries:
            movie=audit(x,decode)
            folder=Path(x['folder'])
            if x.get('retired'):z.write(folder/'retired.json')
            z.write(movie,compress_type=ZIP_STORED)
            if x.get('slow_sha256'):z.write(folder/'slow.mp4',compress_type=ZIP_STORED)
            if (folder/'observation.json').exists():
                assert read(folder/'observation.json')['mp4_sha256']==x['sha256']
                z.write(folder/'observation.json')
            for file in [folder/'experience.json',folder/(x['plan_source']+'.json'),folder/(x['review_source']+'.json')]:
                z.write(file)
            if 'recheck' in x:
                z.write(folder/'confirmed.json')
                z.write(folder/'confirm.json')
            for j,k in enumerate(x['targets']):
                key=(x['idx'],k)
                if x.get('rerendered_from'):
                    parent=read(Path(x['rerendered_from'])/'experience.json')
                    assert parent['plans']==x['plans'] and parent['targets']==x['targets']
                    assert x['mesh_revision']>parent.get('mesh_revision',1)
                    assert parent['sha256']!=x['sha256']
                elif key in prev:
                    assert prev[key]!=x['plans'][str(k)]['keys']
                a=x['verdict'][str(k)]
                prev[key]=x['plans'][str(k)]['keys']
                code=f"{x['idx']:02d}-{k}"
                used=changed({str(k):x['plans'][str(k)]})
                if records.get(code)==x['folder']:
                    assert a['satisfied'] and a['seen'] and code not in selected
                    seconds=x.get('seconds',5)
                    selected[code]=dict(emotion=x['emotion'],intensity=k,video=movie.as_posix(),
                        sha256=x['sha256'],start_ms=j*seconds*1000,duration_ms=seconds*1000,
                        framing=x.get('framing','upper'),hold=x.get('hold',False),
                        scene=x.get('scene',topics[x['idx']-1][2]),extensions=used,mesh_revision=x.get('mesh_revision',1),plan=x['plans'][str(k)],verdict=a)
                review_time=x['recheck']['at'] if str(k) in x.get('recheck',{}).get('verdict',{}) else x['at']
                status='撤下，'+x['retired'][str(k)] if str(k) in x.get('retired',{}) else '满意' if a['satisfied'] else '待调整'
                row=[x['emotion'],k,int(x['folder'].split('-')[-1]),a['perceived'],status,
                    a['feeling'],x['plans'][str(k)]['intent'],a['evidence'],a['lesson'],movie.as_posix(),j*x.get("seconds",5),(j+1)*x.get("seconds",5),review_time]
                row+=['独立渲染器扩展' if used else '原版网格',', '.join(used),x.get('scene',topics[x['idx']-1][2])]
                csvw.writerow([("'"+v) if isinstance(v,str) and v.strip().startswith(('=', '+', '-', '@')) else v for v in row])
        assert selected.keys()==records.keys()
        z.writestr('accepted-params.json',encode(selected))
        z.writestr('extensions-only.json',encode({k:r for k,r in selected.items() if r['extensions']}))
        z.writestr('experience.csv',lines.getvalue().encode('utf-8-sig'))
        z.writestr('使用说明.txt',"""解压整个文件夹，双击 index.html 即可按情绪、强度或轮次看完整原片。静音是有意的，练习不含手势与道具。
experience.csv 可用 Excel 查看每次的逐档经验。journal.jsonl 保留各轮的参数、原始自评和复核记录。若有复核，以 verdict 为最终判断，initial_verdict 为第一次判断。
accepted-params.json 只含小双回看后明确满意的版本。每一项都包含来源视频、起始毫秒、持续毫秒、表演意图、参数和自评。动作时间从这档开始计算。
extensions-only.json 单独列出选中的扩展动作。extensions 是每档实际使用的扩展参数。依赖独立渲染器，VTS 原版模型无法直接复现。原版网格标志仅表示没用这些面部扩展，其他舞台位置与颜色控制也需播放端支持。
reflection 文件夹里有小双对难练情绪的复盘，部分轮次还附同一条视频的四倍慢放，编号文件夹中的 full.mp4 始终是发给她的完整原片。
controls.csv 可用 Excel 查阅参数、上下限、初值和效果。controls.json 中 cubism 内的名称加 Param 前缀即可对应模型参数。placement 中三项只控制渲染器内的整体位置与远近。
FaceRed、FaceGreen、FaceBlue 对应 Cubism 的 PartFace 颜色乘数，透明度固定为 1，原始颜色为 [1,1,1]。不涉及修改贴图。
每段从 rest 起步，未指定的值沿用上一帧。关键帧间用 smoothstep 插值。hold 为真时保持末帧到结束，为假时插值回初始姿态。每段首帧与尾帧分别取 0 与 duration_ms。
framing 对应基础缩放 s 与垂直偏移 y。每帧缩放为 s × (1 + Approach)，横移为 PositionX，纵移为 y − 0.63 × s × Approach + PositionY。
本文件夹只存练习材料，不包含原始模型和直播程序。""".encode('utf-8-sig'))
    with ZipFile(temp) as z:assert z.testzip() is None
    temp.replace(output)
    print('audited',len(entries),'takes,',len(records),'satisfied,',len(prev),'covered,',output,output.stat().st_size)
def extension_pack(source,output):
    """A small offline edition. Keep complete original MP4s, never cut or retime them."""
    with ZipFile(source) as original:
        picks=json.loads(original.read('extensions-only.json'))
        best={key:Path(entry['video']).parent.name for key,entry in picks.items()}
        if not best:raise ValueError("no selected extensions")
        chosen=set(best.values())
        rows=[json.loads(raw) for raw in original.read('journal.jsonl').splitlines()]
        subset=[r for r in rows if r['folder'] in chosen]
        assert len(subset)==len(chosen)
        data=encode(dict(topics=topics,records=subset,best=best,extended=extra_controls,extensionsOnly=True)).replace('<','\\u003c')
        template=Path(__file__).with_name('watch_template.html').read_text(encoding='utf8')
        temp=Path(output).with_suffix('.tmp')
        with ZipFile(temp,'w',ZIP_DEFLATED) as out:
            out.writestr('index.html',template.replace('__DATA__',data))
            out.writestr('accepted-params.json',encode(picks))
            out.writestr('journal.jsonl',''.join(encode(x)+'\n' for x in subset))
            for name in original.namelist():
                if (name.split('/')[0] in chosen or name.startswith('renderer/')
                    or name in ('controls.csv','controls.json','extensions-only.json')):
                    out.writestr(name,original.read(name),compress_type=ZIP_STORED if name.endswith('.mp4') else ZIP_DEFLATED)
        with ZipFile(temp) as z:
            assert z.testzip() is None
            for row in picks.values():assert sha(z.read(row['video']))==row['sha256']
        temp.replace(output)
        print('verified',len(picks),'extended expressions',output)

if __name__=='__main__':
    make(sys.argv[1],'--decode' in sys.argv)
    if '--extensions-zip' in sys.argv:
        extension_pack(sys.argv[1],sys.argv[sys.argv.index('--extensions-zip')+1])
