using System.Text.Json;

// Only the separately armed public station may deliver a one-show endpoint.
// Neither server/key nor the operator's original service leaves this process.
internal sealed partial class ObsRecorder
{
    private string? pushServer, pushKey;
    public bool AwaitingAir => pushServer!=null;
    private JsonElement? savedService;
    private bool streamOwned, streamReleased, streamLost;
    private long sentBytes, sentFrames;
    private DateTime lastProgress;

    public async Task ReceiveEndpoint(CancellationToken ct)
    {
        if(Environment.GetEnvironmentVariable("HER_AIR_ARMED")!="one-show")
            throw new InvalidOperationException("公开场次未授权");
        using var limit=CancellationTokenSource.CreateLinkedTokenSource(ct);
        limit.CancelAfter(TimeSpan.FromSeconds(6));
        // Exact-length framing keeps the following PCM pipe byte-aligned.
        using var pipe=Console.OpenStandardInput();
        var length=new byte[2];
        await pipe.ReadExactlyAsync(length,limit.Token);
        int count=length[0]*256+length[1];
        if(count<8 || count>8192) throw new InvalidDataException("开播数据无效");
        var bytes=new byte[count];
        await pipe.ReadExactlyAsync(bytes,limit.Token);
        try
        {
            var data=JsonSerializer.Deserialize<string[]>(bytes);
            if(data is not {Length:2} ||
               !Uri.TryCreate(data[0],UriKind.Absolute,out var server) ||
               server.Scheme is not ("rtmp" or "rtmps") || server.UserInfo!="" ||
               !new[]{".bilibili.com",".bilivideo.com",".acgvideo.com"}.Any(s=>server.IdnHost.EndsWith(s,StringComparison.OrdinalIgnoreCase)) ||
               string.IsNullOrWhiteSpace(data[1]) || data.Any(x=>x.Any(char.IsControl)))
                throw new InvalidDataException();
            pushServer=data[0]; pushKey=data[1];
        }
        catch(Exception) { throw new InvalidDataException("平台推流地址校验失败"); }
        finally { Array.Clear(bytes); }
    }

    private async Task<bool> OurEndpoint()
    {
        var service=await Call(Request.GetStreamServiceSettings);
        var settings=service.GetProperty("streamServiceSettings");
        return service.GetProperty("streamServiceType").GetString()=="rtmp_custom" &&
            settings.TryGetProperty("server",out var server) && server.GetString()==pushServer &&
            settings.TryGetProperty("key",out var key) && key.GetString()==pushKey;
    }

    public async Task BeginBroadcastIfArmed(CancellationToken ct)
    {
        if(pushServer==null) return;
        await CheckProgram();
        if(!ownsRecording) throw new IOException("录制未启动");
        var original=await Call(Request.GetStreamServiceSettings);
        await CheckOff();
        ct.ThrowIfCancellationRequested();
        savedService=original.Clone();
        await Call(Request.SetStreamServiceSettings,new {streamServiceType="rtmp_custom",
            streamServiceSettings=new {server=pushServer,key=pushKey,use_auth=false}});
        if(!await OurEndpoint()) throw new IOException("推流服务配置不匹配");
        await CheckOff();
        ct.ThrowIfCancellationRequested();
        await Call(Request.StartStream);
        streamOwned=true;
        for(int i=0;i<50;++i)
        {
            await Task.Delay(250,ct);
            var state=await Call(Request.GetStreamStatus);
            if(streamLost)
            {
                Console.WriteLine("STUDIO_STREAM_STOPPED_BEFORE_READY");
                throw new IOException("OBS 在确认首批推流数据前已停止");
            }
            if(state.GetProperty("outputActive").GetBoolean() &&
               !state.GetProperty("outputReconnecting").GetBoolean() &&
               state.GetProperty("outputBytes").GetInt64()>0 && state.GetProperty("outputTotalFrames").GetInt64()>0)
            {
                lastProgress=DateTime.UtcNow;
                await CheckOff();
                Console.WriteLine("STUDIO_ON_AIR");
                return;
            }
        }
        throw new TimeoutException("推流未确认");
    }

    private async Task VerifyStream(JsonElement status)
    {
        if(streamLost || !status.GetProperty("outputActive").GetBoolean() ||
            status.GetProperty("outputReconnecting").GetBoolean() || !await OurEndpoint() || streamLost)
            throw new IOException("本场推流失联或接管");
        var bytes=status.GetProperty("outputBytes").GetInt64();
        var frames=status.GetProperty("outputTotalFrames").GetInt64();
        if(bytes<sentBytes || frames<sentFrames)
        {
            streamLost=true;
            throw new IOException("推流计数重置");
        }
        if(bytes>sentBytes && frames>sentFrames)
        {
            sentBytes=bytes; sentFrames=frames; lastProgress=DateTime.UtcNow;
        }
        if(DateTime.UtcNow-lastProgress>TimeSpan.FromSeconds(8))
            throw new IOException("推流数据停滞");
    }

    public async Task EndBroadcastIfOwned()
    {
        if(savedService==null || streamReleased) return;
        streamReleased=true;
        try
        {
            var status=await Call(Request.GetStreamStatus);
            if(!await OurEndpoint()) throw new IOException("推流配置已改变，请人工检查");
            if(status.GetProperty("outputActive").GetBoolean() || status.GetProperty("outputReconnecting").GetBoolean())
            {
                if(status.GetProperty("outputBytes").GetInt64()<sentBytes ||
                   status.GetProperty("outputTotalFrames").GetInt64()<sentFrames) streamLost=true;
                if(!streamOwned || streamLost) throw new IOException("本场归属不明，请人工检查");
                streamOwned=false;
                await Call(Request.StopStream);
                for(int i=0;i<60;++i)
                {
                    await Task.Delay(200);
                    var state=await Call(Request.GetStreamStatus);
                    if(!state.GetProperty("outputActive").GetBoolean() && !state.GetProperty("outputReconnecting").GetBoolean())break;
                }
            }
            streamOwned=false;
            await CheckOff();
            if(!await OurEndpoint()) throw new IOException("推流配置已接管");
            if((await Call(Request.GetProfileList)).GetProperty("currentProfileName").GetString()!="Show") throw new IOException("配置已切换，请人工检查");
            var saved=savedService.Value;
            await Call(Request.SetStreamServiceSettings,new {
                streamServiceType=saved.GetProperty("streamServiceType").GetString(),
                streamServiceSettings=saved.GetProperty("streamServiceSettings")});
            Console.WriteLine("STUDIO_OFF_AIR");
        }
        finally { streamOwned=false; pushKey=null; pushServer=null; }
    }
}
