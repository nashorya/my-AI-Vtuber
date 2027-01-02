using System.Net.WebSockets;
using System.Text.Json;

namespace AIVTuber.Core.LiveStream;

public sealed partial class LiveStageClient
{
    public async Task DrawAsync(Uri url,string token,Action<string> log,Func<StageCue,Task> begin,
        Action<byte[]> feed,Action end,Action<string,string,string,int> notice,
        Func<Task<(long Ms,long Bytes)>> finish,CancellationToken stop,bool blueAvatar=false)
    {
        if(url.Scheme!="ws" || !url.IsLoopback || url.UserInfo!="" || url.Query!="" || token.Length<32)
            throw new ArgumentException("实时画室需要本机 SSH 隧道");
        using var life=CancellationTokenSource.CreateLinkedTokenSource(stop);
        using var ws=new ClientWebSocket();
        using var gate=new SemaphoreSlim(1);
        var ct=life.Token;
        if(blueAvatar) ws.Options.SetRequestHeader("X-Her-Avatar","blue-r15");
        ws.Options.SetRequestHeader("Authorization","Bearer "+token);
        ws.Options.KeepAliveInterval=TimeSpan.FromSeconds(8);
        ws.Options.KeepAliveTimeout=TimeSpan.FromSeconds(15);
        async Task Write(object data)
        {
            await gate.WaitAsync(ct);
            try { await Send(ws,data,ct); } finally {gate.Release();}
        }
        life.CancelAfter(TimeSpan.FromSeconds(15));
        await ws.ConnectAsync(url,ct);
        var ready=await ReadJson(ws,ct);
        if(Kind(ready)!="ready" || ready.GetProperty("version").GetInt32()!=3 ||
            ready.GetProperty("rate").GetInt32()!=24000)throw new InvalidDataException("需要实时画室 v3");
        string session=ready.GetProperty("session").GetString()!;
        await Write(new {type="hello",mode="drawing",session,recording=true});
        bool metadata=ready.TryGetProperty("event_metadata",out var flag) && flag.ValueKind==JsonValueKind.True;
        var inbox=new DrawingInbox();
        _drawing=inbox;
        int round=0;
        while(_latest.Reader.TryRead(out _)){}
        _online=true;
        using var posting=CancellationTokenSource.CreateLinkedTokenSource(ct);
        async Task Comments()
        {
            try
            {
                while(true)
                {
                    var (d,current)=await inbox.Next(posting.Token);
                    if(current!=Volatile.Read(ref round)) continue;
                    if(metadata)
                        await Write(new {type="comment",session,round=current,username=d.Username,
                            content=d.Content,source=d.Source,uid=d.Uid,event_id=d.EventId});
                    else await Write(new {type="comment",session,round=current,username=d.Username,content=d.Content});
                }
            }
            catch(OperationCanceledException) when(posting.IsCancellationRequested){}
            catch {life.Cancel();throw;}
        }
        async Task Report(Task playback,string id)
        {
            try
            {
                await playback.WaitAsync(ct);
                await Write(new {type="played",session,id});
                log("PLAYED");
            }
            catch {life.Cancel();throw;}
        }
        var sender=Comments();
        Task report=Task.CompletedTask;
        Task? voice=null;
        var ids=new HashSet<string>();
        StageCue? last=null;
        var json=new JsonSerializerOptions{PropertyNameCaseInsensitive=true};
        try
        {
            log("CONNECTED "+ready.GetProperty("tts").GetString()+" "+ready.GetProperty("model").GetString());
            while(true)
            {
                life.CancelAfter(TimeSpan.FromSeconds(90));
                var frame=await Read(ws,ct);
                if(frame.Type==WebSocketMessageType.Binary && voice!=null){feed(frame.Data);continue;}
                if(frame.Type!=WebSocketMessageType.Text)throw new InvalidDataException();
                var m=JsonSerializer.Deserialize<JsonElement>(frame.Data);
                if(m.GetProperty("session").GetString()!=session)throw new InvalidDataException("会话不符");
                switch(Kind(m))
                {
                    case "reaction":
                        string comment=m.GetProperty("content").GetString()!,effect=m.GetProperty("action").GetString()!;
                        log($"REACT {effect}");
                        notice(comment,effect,m.GetProperty("ornament").GetString()!,m.GetProperty("round").GetInt32());
                        break;
                    case "speech" when voice==null:
                        await report;
                        var cue=m.Deserialize<StageCue>(json)!;
                        if(string.IsNullOrEmpty(cue.Id)||!ids.Add(cue.Id)||ids.Count>30||cue.Text is not {Length:>0 and <=90}
                           || cue.Strokes is <0 or >10 || cue.Round<round || cue.Round>2 ||
                           cue.Phase is not ("intro" or "draw" or "reply" or "reveal" or "outro") ||
                           (cue.Phase!="intro" && cue.Subject is not ("cat" or "whale" or "rabbit")))
                            throw new InvalidDataException("节目指令无效");
                        Volatile.Write(ref round,cue.Round);
                        Volatile.Write(ref inbox.Round,cue.Round);
                        last=cue;
                        log($"CUE {round} {cue.Phase} {cue.Strokes} {cue.Subject} {m.GetProperty("origin").GetString()}");
                        voice=begin(cue);
                        break;
                    case "end" when voice!=null && m.GetProperty("id").GetString()==last?.Id:
                        end();
                        report=Report(voice,last!.Id);
                        voice=null;
                        break;
                    case "finish_recording" when voice==null && last?.Phase=="outro":
                        await report;
                        _online=false;
                        posting.Cancel();
                        await sender;
                        if(m.GetProperty("count").GetInt32()!=ids.Count)throw new InvalidDataException();
                        var result=await finish();
                        await Write(new {type="recorded",session,count=ids.Count,media_ms=result.Ms,file_bytes=result.Bytes,streaming=false});
                        var done=await ReadJson(ws,ct);
                        if(Kind(done)!="finished"||done.GetProperty("session").GetString()!=session ||
                            done.GetProperty("count").GetInt32()!=ids.Count)throw new InvalidDataException();
                        log($"CONFIRMED {ids.Count} {result.Ms}ms");
                        return;
                    default:throw new InvalidDataException("实时消息顺序错误");
                }
            }
        }
        finally
        {
            _online=false;
            _drawing=null;
            life.Cancel();
            try {await Task.WhenAll(sender,report);}catch(OperationCanceledException){}
        }
    }
}
