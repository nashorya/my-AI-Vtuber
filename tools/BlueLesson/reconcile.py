"""Return original footage to the performer for disambiguation. Retain both decisions."""
from course import *
def recheck(row,targets):
    folder=Path(row["folder"])
    seconds=row.get('seconds',5)
    movie=folder/row["video"]
    assert sha(movie.read_bytes())==row["sha256"]
    timeline="，".join(f"{i*seconds}到{(i+1)*seconds}秒是{lv}档" for i,lv in enumerate(row['targets']))
    prior={k:row["verdict"][k] for k in map(str,targets)}
    q=identity(row["idx"],row.get("scene"))+f"""
你之前说满意，但 perceived 数值和目标有差距，所以回看原始完整无声录像，独立确认一下。时间顺序：{timeline}。只复核 {targets} 档。
请区分这两件事。perceived 是画面里读到的情绪浓度，比如轻轻流露可能只有20，最浓烈是100；它绝不是满意度或演得好不好。satisfied 则表示你确实对目标情绪及该档浓淡的传达都满意。看完这段真实录像，自己决定保留原判断还是重练，说明理由。不要迁就上次的判断，既不要为了结束而敷衍，也不必故意找错。
你前次的回看记录：{encode(prior)}
只按以下JSON返回：键为需要复核的强度数字字符串，值为{{"seen":是否真的清楚看到该段的布尔值,"evidence":"动作过程证据","feeling":"实际读到的情绪","perceived":0至100的整数,"satisfied":布尔值,"lesson":"解释上次强度和满意的含义，给出这次明确决定和下一次的可用经验"}}。"""
    answer=checked(send(folder,'confirm',q,movie),targets)
    raw=read(folder/'confirm.json')
    assert raw['mp4_sha256']==row['sha256']
    save(folder/'confirmed.json',dict(verdict=answer,at=raw['at'],job=raw['job']))
    print(stamp(),folder,'confirmed',[(k,v['perceived'],v['satisfied']) for k,v in answer.items()])
def main():
    todo=[]
    for ref in sorted(Path('.').glob('??-*/experience.json')):
        row=read(ref)
        levels=[int(k) for k,v in row['verdict'].items() if v['satisfied'] and abs(v['perceived']-int(k))>15]
        if levels and not ref.with_name('confirmed.json').exists():
            todo.append((row,levels))
    with ThreadPoolExecutor(2) as pool:
        jobs=[pool.submit(recheck,r,t) for r,t in todo]
        for j in jobs:j.result()
    snapshot()
if __name__=='__main__':main()
