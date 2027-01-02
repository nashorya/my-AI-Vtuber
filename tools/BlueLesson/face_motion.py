"""Estimate inter-frame movement in face widths over short continuous shots."""
import cv2 as cv
import numpy as np
from pathlib import Path
cv.setNumThreads(1)
def track(path,x,y,width,start=0,stop=None):
    cap=cv.VideoCapture(str(path))
    fps=cap.get(cv.CAP_PROP_FPS)
    if start:cap.set(cv.CAP_PROP_POS_MSEC,1000*start)
    records=[]
    frame=0
    center=np.array([x,y],dtype=float)
    while True:
        ok,im=cap.read()
        if not ok or (stop and frame/fps>=stop-start):break
        epoch=int(2*frame/fps+.01)
        frame+=1
        gray=cv.cvtColor(im,cv.COLOR_BGR2GRAY)
        if not records or records[-1][0]!=epoch:
            if records:
                nxt,valid,err=cv.calcOpticalFlowPyrLK(prev,gray,pts,None,winSize=(19,19),maxLevel=3)
                reverse,rv,er=cv.calcOpticalFlowPyrLK(gray,prev,nxt,None,winSize=(19,19),maxLevel=3)
                mask=(valid[:,0]==1)&(rv[:,0]==1)&(np.linalg.norm(reverse-pts,axis=2)[:,0]<1.8)&(err[:,0]<32)
                if mask.sum()<9:break
                mat,fit=cv.estimateAffinePartial2D(pts[mask],nxt[mask],ransacReprojThreshold=2.5)
                if mat is None or fit.sum()<8 or fit.mean()<.35:break
                scale=np.linalg.norm(mat[0,:2])
                if not .88<scale<1.12:break
                new=mat[:,:2]@center+mat[:,2]
                delta=np.linalg.norm(new-center)/width
                tilt=np.degrees(np.arctan2(mat[1,0],mat[0,0]))
                center=new
                records.append((epoch,delta,tilt,scale,fit.sum()))
                width*=scale
            else:records=[(epoch,0,0,1,0)]
            prev=gray
            mask=np.zeros_like(gray)
            cv.ellipse(mask,tuple(center.astype(int)),(int(.49*width),int(.50*width)),0,0,360,255,-1)
            pts=cv.goodFeaturesToTrack(gray,180,.01,4,mask=mask)
            if pts is None or len(pts)<9:break
    cap.release()
    r=np.asarray(records[1:])
    if len(r)<2:return 'no reliable data'
    return {'intervals':len(r),'motion_per_half_second_pct':np.round(np.percentile(r[:,1]*100,[50,90,100]),1).tolist(),'tilt_change_deg':np.round(np.percentile(abs(r[:,2]),[50,90,100]),1).tolist(),'min_support':int(min(r[:,4])),'max_zoom_pct':round(float(abs(r[:,3]-1).max()*100),1)}
def blue_motion(folder):
 import json
 path=Path(folder)
 c=json.loads((path/'context.json').read_text())
 if c['framing']=='upper':box=(236,153,151)
 else:box=(236,210,197)
 ret=track(path/'full.mp4',*box)
 if not isinstance(ret,dict) or ret['intervals']<c['seconds']*2-2:return None
 return ret

def feedback(folder):
    """Quantify visible movement in the MP4. Do not infer emotion from geometry."""
    stats=blue_motion(folder)
    if not stats:
        return '部分动作遮挡或跳跃，光流追踪不稳，本次只用原片。'
    motion=stats['motion_per_half_second_pct']
    rotation=stats['tilt_change_deg']
    return f"""与参考用同一种光流算法测量了实际视频。你的脸部中心每半秒在水平和垂直方向的合计位移占脸宽（百分数，中位数、九十分位、最大值）{motion}，同时间隔歪头变化（度）{rotation}。样本中星河分别为[1.9,7.1,11.5]、[0.2,0.6,1.4]，塔菲为[3.6,16.7,33.7]、[0.5,1.6,3.7]。很快又收回的动作会漏掉。两个样本都是普通说话场景，取景、头发都会干扰测量，数值只帮你看清身体动作的可见程度。不据此打分。"""
