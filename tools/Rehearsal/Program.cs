using System.Text.Json;
using AIVTuber.Core.LiveStream;
using System.Diagnostics;

using var stop = new CancellationTokenSource(TimeSpan.FromMinutes(15));
Console.CancelKeyPress += (_, e) => { e.Cancel = true; stop.Cancel(); };
var ct = stop.Token;
try
{
    var action = args.ElementAtOrDefault(0);
    if (action is "station" or "station-host" or "station-air")
    {
        stop.CancelAfter(Timeout.Infinite);
        using var station = new StationHost(args);
        await station.Run(ct);
        return 0;
    }
    if (action is "events" or "events-check")
    {
        // A private stdout pipe to the independent renderer, never an HTTP listener.
        stop.CancelAfter(Timeout.Infinite);
        string token=Environment.GetEnvironmentVariable("HER_OPENBLIVE_TOKEN")??"";
        string room=Environment.GetEnvironmentVariable("HER_ROOM")??"";
        await OpenBliveFeed.ListenAsync(12450,token,room,d=>{
            bool entered=d.Content.Trim() is "评我" or "评我 温柔" or "评我 吐槽" or "评我 加辣";
            Console.WriteLine(JsonSerializer.Serialize(new {
                text=d.Content,sender=d.Username,mid=d.EventId,uid=d.Uid,kind=d.Kind,
                face=entered ? d.Avatar : ""
            }));
        },status=>Console.Error.WriteLine(status),ct,checkOnly:action=="events-check",
            withGifts:true,requireMonitoring:true);
        if(action=="events-check") Console.WriteLine("EVENTS_READY");
        return 0;
    }
    var root = Path.GetFullPath(args.ElementAtOrDefault(1) ?? "Take");
    using var obs=new ObsRecorder();
    async Task ConnectObs()
    {
        int port=int.TryParse(Environment.GetEnvironmentVariable("HER_OBS_PORT"),out int configured)? configured:4455;
        await obs.Connect(port,Environment.GetEnvironmentVariable("HER_OBS_PASSWORD")??"",ct);
        Environment.SetEnvironmentVariable("HER_OBS_PASSWORD",null);
    }
    if(action=="init-layouts")
    {
        obs.LoadLayouts(args.ElementAtOrDefault(1) ?? "obs-layouts.json");
        await ConnectObs();
        await obs.InitializeLayouts();
        return 0;
    }
    if(action is "studio" or "studio-guarded" or "studio-air")
    {
        stop.CancelAfter(TimeSpan.FromMinutes(65));
        await ConnectObs();
        if(action=="studio-air") await obs.ReceiveEndpoint(ct);
        if(action!="studio" && Environment.GetEnvironmentVariable("HER_STAGE_LAYOUTS") is string layouts)
            obs.LoadLayouts(layouts);
        try { await StudioInput.Record(obs,ct,guarded:action!="studio"); }
        finally { await obs.RestoreScene(); }
        if (obs.RecordedFile is null) throw new IOException("未确认本场录像");
        Console.WriteLine("STUDIO_RESULT "+JsonSerializer.Serialize(obs.RecordedFile));
        return 0;
    }
    if(action=="vts-test")
    {
        await BlueProbe.Run(ct);
        return 0;
    }
    if(action=="live")
    {
        await ConnectObs();
        await Drawing.Run(obs,args.ElementAtOrDefault(2)??"assets/avatar",ct);
        return 0;
    }
    if(action is "probe" or "show")
    {
        using var check=new ObsRecorder();
        await check.Connect(int.TryParse(Environment.GetEnvironmentVariable("HER_OBS_PORT"),out int port)?port:4455,
            Environment.GetEnvironmentVariable("HER_OBS_PASSWORD")??"",ct);
        await check.Check();
        string? key=Environment.GetEnvironmentVariable("HER_OPENBLIVE_TOKEN");
        if(!string.IsNullOrEmpty(key)) await OpenBliveFeed.ListenAsync(12450,key,
            Environment.GetEnvironmentVariable("HER_ROOM")??"",_=>{},Console.WriteLine,ct,true);
        else Console.WriteLine("OpenBLive 未配置，本地彩排不连房间");
        Environment.SetEnvironmentVariable("HER_OPENBLIVE_TOKEN",null);
    }
    if (action is "take" or "show")
    {
        if (Directory.Exists(root) && Directory.EnumerateFileSystemEntries(root).Any())
            throw new IOException("请选择空的彩排目录");
        Directory.CreateDirectory(root);
        var token = Environment.GetEnvironmentVariable("HER_LIVE_TOKEN") ?? "";
        Environment.SetEnvironmentVariable("HER_LIVE_TOKEN", null);
        var url = Environment.GetEnvironmentVariable("HER_LIVE_URL") ?? "ws://127.0.0.1:18706/ws/live-stage";
        var stage = new LiveStageClient();
        var script = new List<StageCue>();
        async Task Save(CancellationToken cancel)
        {
            if (script.Count != 9 || script[0].Phase!="intro" || script[^1].Phase!="outro")
                throw new InvalidDataException("节目没有正常收尾");
            await File.WriteAllTextAsync(Path.Combine(root,"show.json"),JsonSerializer.Serialize(script),cancel);
        }
        async Task<(long,long)> RecordLocal(CancellationToken cancel)
        {
            await Save(cancel);
            await Film.Render(root, args.ElementAtOrDefault(2) ?? "assets/avatar",cancel);
            await ConnectObs();
            return await obs.Record(Path.Combine(root,"master.mp4"),cancel);
        }
        var watch = Stopwatch.StartNew();
        await stage.DuplexAsync(new Uri(url.TrimEnd('/')+"/v2"),token,true,Console.WriteLine,async (cue,chunks,cancel) =>
        {
            int index = script.Count;
            long size = 0;
            await using (var audio = File.Create(Path.Combine(root,$"{index:00}.pcm")))
            {
                await foreach (var chunk in chunks.WithCancellation(cancel))
                {
                    await audio.WriteAsync(chunk,cancel);
                    size += chunk.Length;
                }
            }
            script.Add(cue);
            Console.WriteLine($"{watch.Elapsed.TotalSeconds,5:0.0}s  {index:00}  {cue.Phase}  {size/48000.0:0.0}s  {cue.Text}");
        },ct,!args.Contains("--no-guess"),action=="show" ? RecordLocal : null);
        if (action=="take") await Save(ct);
    }
    if (action=="render") await Film.Render(root, args.ElementAtOrDefault(2) ?? "assets/avatar",ct);
    if(action=="record")
    {
        await ConnectObs();
        await obs.Record(Path.Combine(root,"master.mp4"),ct);
    }
    if (action is not ("take" or "render" or "show" or "record" or "probe")) throw new ArgumentException("未知模式");
    return 0;
}
catch (Exception e)
{
    Console.Error.WriteLine($"{e.GetType().Name}: {e.Message}");
    return 1;
}
