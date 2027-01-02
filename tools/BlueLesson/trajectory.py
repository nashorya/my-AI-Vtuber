"""Motion telemetry from the entire encoded movie. Never replaces or alters the MP4."""
import numpy as np
import subprocess as sp

def displacement(movie,count,seconds=5):
    frames=24*seconds
    # The upper 140 rows contain the crown of the hair. Track its warm pixel centroid.
    cmd=['ffmpeg','-nostdin','-v','error','-threads','1','-i',str(movie),'-pix_fmt','rgb24','-f','rawvideo','pipe:1']
    with sp.Popen(cmd, stdout=sp.PIPE) as p:
        xs=[]
        for i in range(count):
            raw=p.stdout.read(472*512*3*frames)
            b=np.frombuffer(raw,np.uint8).reshape((frames,512,472,3))[:,:140]
            mask=b[:,:,:,0].astype('int16')-b[:,:,:,2]>20
            area=mask.sum((1,2))
            if not area.all():
                xs.append(None)
                continue
            x=mask.sum(1)@np.arange(472)/area
            xs.append([round(float(v-x[0])) for v in x[::12]]+[round(float(x[-1]-x[0]))])
        if p.stdout.read(1):raise ValueError('unexpected length')
    if p.returncode:raise ValueError("video decode")
    return xs

def guide(movie, plans, targets, seconds=5):
    import json
    samples=displacement(movie,len(targets),seconds)
    result={}
    for k,series in zip(targets,samples):
        plan=plans[str(k)]
        marks={}
        for row in plan['keys']:
            for key in ('EyeBallX','EyeBallY','AngleX','AngleY','AngleZ','BodyAngleZ','EyeLOpen','EyeROpen','Cheek','MouthForm','MouthOpenY'):
                if key in row:
                    marks.setdefault(key,[]).append([row['ms'],row[key]])
        result[str(k)]={'发色中心横移px':series,'写入并读回的参数范围':{key:[min(y for _,y in data),max(y for _,y in data)] for key,data in marks.items()}}
    return """\n以下为自动核对结果，帮助你定位容易漏看的细小动作。每档相对本段第一帧，发色区域在宽472像素视频上每半秒的水平位置变化，正值向右。范围只列设过的关键点。位移不是角度，参数不是视觉证据，实际以原片为准。若数字确实变动但观众难以察觉，要明确区分。\n"""+json.dumps(result,ensure_ascii=False,separators=(',',':'))
