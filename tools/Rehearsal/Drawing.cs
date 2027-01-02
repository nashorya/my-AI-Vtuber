using AIVTuber.Core.LiveStream;

internal static class Drawing
{
    public static async Task Run(ObsRecorder obs,string assets,CancellationToken stop)
    {
        using var life=CancellationTokenSource.CreateLinkedTokenSource(stop);
        var ct=life.Token;
        var stage=new LiveStageClient();
        await using var blue = BlueStage.Enabled ? new BlueStage(Console.WriteLine) : null;
        if (blue != null) await blue.StartAsync(ct);
        using var canvas=new LiveCanvas(assets,blue);
        using var pipe=new LivePipe();
        string key=Environment.GetEnvironmentVariable("HER_OPENBLIVE_TOKEN")??"";
        string token=Environment.GetEnvironmentVariable("HER_LIVE_TOKEN")??"";
        string room=Environment.GetEnvironmentVariable("HER_ROOM")??"";
        string url=Environment.GetEnvironmentVariable("HER_LIVE_URL")??"ws://127.0.0.1:18706/ws/live-stage";
        Environment.SetEnvironmentVariable("HER_OPENBLIVE_TOKEN",null);
        Environment.SetEnvironmentVariable("HER_LIVE_TOKEN",null);
        void Log(string s)=>Console.WriteLine($"{canvas.Clock.Elapsed.TotalSeconds:F3} {s}");
        var ready=new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        async Task Feed()
        {
            if(key.Length!=0)
            {
                await OpenBliveFeed.ListenAsync(12450,key,room,d=>stage.Post(d),s=>{Log(s);ready.TrySetResult();},ct);
                throw new IOException("OpenBLive 连接关闭");
            }
            ready.TrySetResult();
            while(await Console.In.ReadLineAsync(ct) is { } text)
                if(text.Length>0)stage.Post(new Danmaku {Username="试画员",Content=text});
            await Task.Delay(Timeout.Infinite,ct);
        }
        var media=pipe.Run(canvas,ct);
        var comments=Task.Run(Feed,ct);
        using var watch=CancellationTokenSource.CreateLinkedTokenSource(ct);
        Task monitor=Task.CompletedTask;
        bool finished=false;
        async Task<(long,long)> Finish()
        {
            await Task.Delay(2400,ct);
            watch.Cancel();
            try {await monitor;} catch(OperationCanceledException) when(watch.IsCancellationRequested){}
            var result=await obs.FinishLive();
            finished=true;
            return result;
        }
        Task? direct=null;
        try
        {
            await obs.Attach(pipe,blue!=null);
            var warm=Task.WhenAll(pipe.Ready,ready.Task).WaitAsync(TimeSpan.FromSeconds(16),ct);
            await await Task.WhenAny(warm,media,comments);
            await Task.Delay(2700,ct);
            await obs.StartLive(ct);
            canvas.Clock.Start();
            Log("OBS_START");
            monitor=obs.MonitorLive(watch.Token);
            direct=stage.DrawAsync(new Uri(url.TrimEnd('/')+"/v3"),token,Log,canvas.Start,canvas.Feed,canvas.End,canvas.Notice,Finish,ct,blue!=null);
            var first=await Task.WhenAny(direct,media,comments,monitor,blue?.Completion ?? direct);
            if(watch.IsCancellationRequested) await direct;
            else await first;
        }
        finally
        {
            watch.Cancel();
            try {await monitor;} catch when(monitor.IsCompleted){}
            try {if(!finished)await obs.FinishLive();}
            finally
            {
                life.Cancel();
                try {await media;}catch when(ct.IsCancellationRequested){}
            }
        }
    }
}
