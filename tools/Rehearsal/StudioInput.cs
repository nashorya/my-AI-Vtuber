using System.Collections.Concurrent;
using System.Diagnostics;
using System.Threading.Channels;

// Fixed PCM + RGB packets on a private parent pipe. No external commands or URLs.
internal static class StudioInput
{
    public static async Task Record(ObsRecorder obs,CancellationToken stop,bool guarded=false)
    {
        if(guarded && Environment.GetEnvironmentVariable("XS_HARBOR_URL") is string url)
        {
            await obs.RunHarbor(url,stop);
            return;
        }
        using var life=CancellationTokenSource.CreateLinkedTokenSource(stop);
        using var pipe=new LivePipe();
        using var stdin=Console.OpenStandardInput();
        var master=guarded && Environment.GetEnvironmentVariable("HER_STAGE_CLOCK")=="pcm-v1"
            ? new AudioMaster() : null;
        int reading=0;
        bool drain=false;
        var header=new byte[1];
        var eof=new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        // Read and route on a different task from ffmpeg's 24 Hz clock.
        // A packet's samples and pixels always move together. Backpressure
        // bounds the read-ahead to three complete packets and one in progress.
        var packets=Channel.CreateBounded<(byte[]? Pcm, byte[]? Rgb)>(3);
        var free=new ConcurrentQueue<byte[]>();
        byte[]? previous=null;
        int gaps=0,largest=0,held=0,frames=0;
        var inputClock=new Stopwatch();
        void ReadProgram()
        {
            var ct=life.Token;
            bool havePixels=false;
            while(!ct.IsCancellationRequested)
            {
                using var due=CancellationTokenSource.CreateLinkedTokenSource(ct);
                var pcm=new byte[2*Film.Samples];
                // Console streams emulate async reads using the thread pool on
                // some Windows runtimes. Keep all input on this dedicated reader.
                bool closed=stdin.Read(guarded ? header : pcm,0,1)==0;
                // An idle reader does not consume the next layout RPC's deadline.
                due.CancelAfter(TimeSpan.FromSeconds(4));
                if(closed || (guarded && header[0]==2))
                {
                    if(guarded && closed) throw new EndOfStreamException("节目通道意外中断");
                    if(master!=null)
                    {
                        Volatile.Write(ref reading,0);
                        drain=true;
                        eof.TrySetResult();
                        return;
                    }
                    packets.Writer.WriteAsync((null,null),ct).AsTask().GetAwaiter().GetResult();
                    return;
                }
                if(guarded && header[0]==1)
                {
                    Volatile.Write(ref reading,0);
                    eof.TrySetResult();
                    return;
                }
                if(master!=null)
                {
                    if(header[0]>=128) obs.Route((byte)(header[0]-128),due.Token).GetAwaiter().GetResult();
                    else master.Receive(header[0],stdin);
                    continue;
                }
                bool repeat=guarded && header[0]==3;
                if(guarded && header[0]>=128)
                    obs.Route((byte)(header[0]-128),due.Token).GetAwaiter().GetResult();
                else if(guarded && (header[0]>3 || (repeat && !havePixels)))
                    throw new InvalidDataException("节目帧指令错误");
                stdin.ReadExactly(pcm.AsSpan(guarded?0:1));
                byte[]? pixels=null;
                if(!repeat)
                {
                    if(!free.TryDequeue(out pixels)) pixels=new byte[1600*900*3];
                    stdin.ReadExactly(pixels);
                    havePixels=true;
                }
                packets.Writer.WriteAsync((pcm,pixels),ct).AsTask().GetAwaiter().GetResult();
            }
        }
        void Receive()
        {
            try { ReadProgram(); }
            catch(Exception e) { eof.TrySetException(e); }
        }
        ValueTask Frame(int index,byte[] pcm,byte[] rgb,CancellationToken ct)
        {
            if(Volatile.Read(ref reading)==0)
            {
                Array.Clear(rgb);
                return ValueTask.CompletedTask;
            }
            if(master!=null)
            {
                master.Frame(pcm,rgb);
                return ValueTask.CompletedTask;
            }
            // Prime up to three packets so ordinary scheduling jitter never
            // cuts a syllable. Do not wait for a full queue at a short EOF.
            if((frames>0 || packets.Reader.Count>=3 || held>=5) && packets.Reader.TryRead(out var item))
            {
                if(item.Pcm==null)
                {
                    Volatile.Write(ref reading,0);
                    drain=true;
                    Array.Clear(rgb);
                    eof.TrySetResult();
                    return ValueTask.CompletedTask;
                }
                inputClock.Restart();
                if(held!=0 && frames>0)
                    Console.WriteLine($"STUDIO_CLOCK {gaps} {largest}");
                held=0;
                frames++;
                if(item.Rgb!=null)
                {
                    if(previous!=null) free.Enqueue(previous);
                    previous=item.Rgb;
                }
                item.Pcm.CopyTo(pcm,0);
                previous!.CopyTo(rgb,0);
            }
            else
            {
                if(!inputClock.IsRunning) inputClock.Start();
                if(inputClock.ElapsedMilliseconds>=4000)
                    throw new IOException("连续 4 秒未收到完整的节目音画，已停止输出");
                // Never replay audio. Black out prolonged freezes, including
                // a blocked layout switch, instead of exposing old content.
                Array.Clear(pcm);
                if(previous!=null && held<6) previous.CopyTo(rgb,0);
                else Array.Clear(rgb);
                held++;
                if(frames>0) largest=Math.Max(largest,held);
                if(frames>0 && ++gaps%24==0)
                    Console.WriteLine($"STUDIO_GAP {frames} {gaps} {largest}");
            }
            return ValueTask.CompletedTask;
        }
        var media=pipe.Run(Frame,life.Token,rgb:true);
        Task? monitor=null;
        using var watch=CancellationTokenSource.CreateLinkedTokenSource(stop);
        try
        {
            await obs.Attach(pipe,false);
            var warm=pipe.Ready.WaitAsync(TimeSpan.FromSeconds(18),stop);
            await await Task.WhenAny(warm,media);
            await Task.Delay(1600,stop);
            await obs.StartLive(stop);
            if(obs.AwaitingAir)
            {
                // Do not publish after an operator cancellation during OBS warm-up.
                Console.WriteLine("STUDIO_AIR_PREPARED");
                using var go=CancellationTokenSource.CreateLinkedTokenSource(stop);
                go.CancelAfter(TimeSpan.FromSeconds(5));
                if(await stdin.ReadAsync(header.AsMemory(),go.Token)!=1 || header[0]!=0x5a)
                    throw new OperationCanceledException("开场已取消");
            }
            await obs.BeginBroadcastIfArmed(stop);
            monitor=obs.MonitorLive(watch.Token);
            new Thread(Receive) { IsBackground=true, Name="Studio input" }.Start();
            Volatile.Write(ref reading,1);
            if(master!=null) Console.WriteLine("STUDIO_PCM_V1");
            else if(guarded) Console.WriteLine("STUDIO_HOLD_V1");
            Console.WriteLine("STUDIO_READY");
            await await Task.WhenAny(media,monitor,eof.Task);
            if(drain) await Task.Delay(1800,stop);
        }
        finally
        {
            Volatile.Write(ref reading,0);
            obs.StopRouting();
            watch.Cancel();
            try
            {
                if(monitor!=null)
                    try {await monitor;} catch(OperationCanceledException) when(watch.IsCancellationRequested){}
            }
            finally
            {
                try
                {
                    // An in-flight route may still be reading OBS responses on the media thread.
                    await obs.DrainRoutes();
                    try { if(guarded && !drain) await obs.CutAudio(); }
                    finally
                    {
                        try { await obs.EndBroadcastIfOwned(); }
                        finally { await obs.FinishLive(); }
                    }
                }
                finally
                {
                    life.Cancel();
                    if(master!=null) master.Report();
                    else Console.WriteLine($"STUDIO_PACING {frames} {gaps} {largest}");
                    try {await media;} catch(OperationCanceledException) when(life.IsCancellationRequested){}
                }
            }
        }
    }
}
