using System.Text.RegularExpressions;

// Browser sources can run scripts. Only allow this run's random loopback page.
// The page has no OBS permissions and its audio goes to the dedicated mixer.
internal sealed partial class ObsRecorder
{
    private string? harborUrl;

    public async Task AttachHarbor(string url)
    {
        if(!Regex.IsMatch(url,@"\Ahttp://127\.0\.0\.1:[0-9]{4,5}/[a-f0-9]{48}/\z") ||
            !Uri.TryCreate(url,UriKind.Absolute,out var uri) || uri.Port<1024)
            throw new InvalidDataException("夜港本机地址无效");
        await Check();
        var created=await Call(Request.CreateInput,new {
            sceneName=Scene,inputName=source,inputKind="browser_source",
            inputSettings=new {url,is_local_file=false,width=1280,height=720,
                fps_custom=true,fps=24,reroute_audio=true,shutdown=false,
                restart_when_active=false,webpage_control_level=0,css=""},
            sceneItemEnabled=true});
        attached=true;
        harborUrl=url;
        if(created.TryGetProperty("inputUuid",out var uuid)) liveUuid=uuid.GetString();
        liveItem=created.GetProperty("sceneItemId").GetInt32();
    }

    private async Task CheckHarbor()
    {
        var data=await Call(Request.GetInputSettings,new {inputName=source});
        var s=data.GetProperty("inputSettings");
        if(data.GetProperty("inputKind").GetString()!="browser_source" ||
            s.GetProperty("url").GetString()!=harborUrl ||
            s.TryGetProperty("is_local_file",out var local) && local.GetBoolean() ||
            !s.GetProperty("reroute_audio").GetBoolean() ||
            s.GetProperty("width").GetInt32()!=1280 || s.GetProperty("height").GetInt32()!=720)
            throw new IOException("夜港节目源被更改");
    }

    public async Task RunHarbor(string url,CancellationToken stop)
    {
        using var watch=CancellationTokenSource.CreateLinkedTokenSource(stop);
        using var input=Console.OpenStandardInput();
        var b=new byte[1];
        bool drain=false;
        Task? monitor=null;

        async Task<int> Next()
        {
            if(await input.ReadAsync(b.AsMemory(),watch.Token)!=1)
                throw new EndOfStreamException("控制台连接中断");
            return b[0];
        }
        async Task Commands()
        {
            while(true)
            {
                int code=await Next();
                if(code==1 || code==2) { drain=code==2; return; }
                if(code<128) throw new InvalidDataException("未知夜港指令");
                await Route((byte)(code-128),watch.Token);
            }
        }
        try
        {
            await AttachHarbor(url);
            Console.WriteLine("HARBOR_LOADING");
            if(await Next().WaitAsync(TimeSpan.FromSeconds(25),stop)!=0x48)
                throw new OperationCanceledException("夜港未就绪");
            await StartLive(stop);
            if(AwaitingAir)
            {
                Console.WriteLine("STUDIO_AIR_PREPARED");
                if(await Next().WaitAsync(TimeSpan.FromSeconds(5),stop)!=0x5a)
                    throw new OperationCanceledException("开场已取消");
            }
            await BeginBroadcastIfArmed(stop);
            monitor=MonitorLive(watch.Token);
            Console.WriteLine("HARBOR_V1");
            Console.WriteLine("STUDIO_READY");
            await await Task.WhenAny(monitor, Commands());
            if(drain) await Task.Delay(600,stop);
        }
        finally
        {
            StopRouting();
            watch.Cancel();
            try
            {
                if(monitor!=null)
                    try { await monitor; } catch(OperationCanceledException) when(watch.IsCancellationRequested){}
            }
            finally
            {
                await DrainRoutes();
                try { if(!drain) await CutAudio(); }
                finally
                {
                    try { await EndBroadcastIfOwned(); }
                    finally { await FinishLive(); }
                }
            }
        }
    }
}
