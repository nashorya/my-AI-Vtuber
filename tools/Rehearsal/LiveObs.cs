using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Threading.Channels;

// A local-only media input. OBS pulls continuously from the renderer. No media files are opened.
internal sealed class LivePipe : IDisposable
{
    private readonly TcpListener input=new(IPAddress.Loopback,0);
    private readonly TcpListener audio=new(IPAddress.Loopback,0);
    private readonly TaskCompletionSource ready=new(TaskCreationOptions.RunContinuationsAsynchronously);
    public Task Ready => ready.Task;
    public int Port => ((IPEndPoint)input.LocalEndpoint).Port;
    public LivePipe() { input.Start(1); audio.Start(1); }
    public void Dispose() { input.Stop();audio.Stop(); }

    public Task Run(LiveCanvas canvas,CancellationToken stop) =>
        Run((n,pcm,pixels,_)=>{canvas.Frame(n,pcm,pixels);return ValueTask.CompletedTask;},stop);

    public async Task Run(Func<int,byte[],byte[],CancellationToken,ValueTask> draw,CancellationToken stop,bool rgb=false)
    {
        using var life=CancellationTokenSource.CreateLinkedTokenSource(stop);
        var ct=life.Token;
        using var client=await input.AcceptTcpClientAsync(ct);
        client.NoDelay=true;
        var start=new ProcessStartInfo("ffmpeg"){UseShellExecute=false,RedirectStandardInput=true,RedirectStandardOutput=true};
        foreach (var key in new[]{"HER_OBS_PASSWORD","HER_LIVE_TOKEN","HER_OPENBLIVE_TOKEN"}) start.Environment.Remove(key);
        var ap=((IPEndPoint)audio.LocalEndpoint).Port;
        string options="-nostdin -v error -thread_queue_size 8 -probesize 32 -analyzeduration 0 -f rawvideo -pixel_format bgra -video_size 1280x720 -framerate 24 -i pipe:0 "+
            $"-thread_queue_size 32 -probesize 32 -analyzeduration 0 -f s16le -ar 24000 -ac 1 -i tcp://127.0.0.1:{ap} "+
            "-c:v libx264 -preset ultrafast -tune zerolatency -threads 2 -pix_fmt yuv420p -crf 16 -g 24 -bf 0 "+
            "-af volume=-3dB,aresample=48000 -c:a aac -b:a 160k -muxdelay 0 -muxpreload 0 -flush_packets 1 -f mpegts pipe:1";
        if(rgb) options=options.Replace("bgra -video_size 1280x720","rgb24 -video_size 1600x900")
            .Replace("-c:v libx264","-filter_threads 1 -vf scale=1280:720:flags=fast_bilinear -c:v libx264");
        foreach(var arg in options.Split(' '))start.ArgumentList.Add(arg);
        using var ff=Process.Start(start) ?? throw new IOException("ffmpeg");
        var samples=Channel.CreateBounded<byte[]>(32);
        async Task Sound()
        {
            using var sound=await audio.AcceptTcpClientAsync(ct);
            sound.NoDelay=true;
            await foreach(var bytes in samples.Reader.ReadAllAsync(ct)) await sound.GetStream().WriteAsync(bytes,ct);
        }
        async Task Output()
        {
            var buffer=new byte[65536];
            long total=0;
            while(true)
            {
                int count=await ff.StandardOutput.BaseStream.ReadAsync(buffer,ct);
                if(count==0)throw new EndOfStreamException("本机编码停止");
                await client.GetStream().WriteAsync(buffer.AsMemory(0,count),ct);
                if((total+=count)>65536) ready.TrySetResult();
            }
        }
        // ffmpeg probes the PCM input in blocks. Keep writing audio while the
        // raw-video pipe is backpressured, but never build a long latency queue.
        var video=Channel.CreateBounded<byte[]>(24);
        var pool=new System.Collections.Concurrent.ConcurrentQueue<byte[]>();
        async Task Video()
        {
            await foreach(var bytes in video.Reader.ReadAllAsync(ct))
            {
                await ff.StandardInput.BaseStream.WriteAsync(bytes,ct);
                pool.Enqueue(bytes);
            }
        }
        async Task Frames()
        {
            var watch=Stopwatch.StartNew();

            for(int frame=0;;frame++)
            {
                ct.ThrowIfCancellationRequested();
                int delay=(int)(frame*1000L/Film.Fps-watch.ElapsedMilliseconds);
                if(delay>0) await Task.Delay(delay,ct);
                // Do not abort a healthy stream for a transient late frame.
                // AudioMaster drops obsolete pictures against the advancing PCM
                // clock. Bound an actual downstream blockage separately below.
                if(delay < -1600 && frame%Film.Fps==0)
                    Console.WriteLine($"STUDIO_BACKPRESSURE {-delay}");
                var packet=new byte[2*Film.Samples];
                if(!pool.TryDequeue(out var pixels))pixels=new byte[rgb?1600*900*3:1280*720*4];
                await draw(frame,packet,pixels,ct);
                // Both queues must make progress before another tick is allocated.
                if(!samples.Writer.TryWrite(packet))
                    await samples.Writer.WriteAsync(packet,ct).AsTask().WaitAsync(TimeSpan.FromSeconds(12),ct);
                if(!video.Writer.TryWrite(pixels))
                    await video.Writer.WriteAsync(pixels,ct).AsTask().WaitAsync(TimeSpan.FromSeconds(12),ct);
            }
        }
        var tasks=new[]{Sound(),Output(),Video(),Frames()};
        try { await await Task.WhenAny(tasks); }
        finally
        {
            life.Cancel();
            if(!ff.HasExited) ff.Kill(true);
            await ff.WaitForExitAsync();
            try { await Task.WhenAll(tasks); } catch when(life.IsCancellationRequested) { }
        }
    }
}

internal sealed partial class ObsRecorder
{
    private bool attached,ownsRecording,hasBlue;
    private int liveItem;
    private string? liveUuid;
    public string? RecordedFile { get; private set; }

    private async Task CheckProgram()
    {
        await CheckOff();
        await CheckIsolation();
        var scenes=await Call(Request.GetSceneList);
        if(layouts==null && (scenes.GetProperty("currentProgramSceneName").GetString()!=Scene ||
           scenes.GetProperty("scenes").GetArrayLength()!=1))
            throw new IOException("场景已被接管");
        var items=(await Call(Request.GetSceneItemList,new {sceneName=Scene})).GetProperty("sceneItems");
        var inputs=(await Call(Request.GetInputList)).GetProperty("inputs");
        int expected=hasBlue?2:1;
        if(layouts!=null) await CheckLayouts(scenes,inputs,false);
        if((layouts==null && inputs.GetArrayLength()!=expected) || items.GetArrayLength()!=expected ||
           !items.EnumerateArray().All(item => item.GetProperty("sceneItemEnabled").GetBoolean() &&
               ((item.GetProperty("sourceName").GetString()==source &&
                 item.GetProperty("sceneItemId").GetInt32()==liveItem) ||
                (hasBlue && item.GetProperty("sourceName").GetString()=="VTS-Blue"))))
            throw new IOException("节目源被隐藏、移除或替换");
        var name=new {inputName=source};
        if((await Call(Request.GetInputMute,name)).GetProperty("inputMuted").GetBoolean() ||
           (await Call(Request.GetInputVolume,name)).GetProperty("inputVolumeMul").GetDouble()<0.001)
            throw new IOException("节目源已静音");
        if(harborUrl!=null) { await CheckHarbor(); return; }
        var media=await Call(Request.GetMediaInputStatus,name);
        if(media.GetProperty("mediaState").GetString()!="OBS_MEDIA_STATE_PLAYING")
            throw new IOException("实时节目源未在播放");
    }
    public async Task Attach(LivePipe pipe,bool blue)
    {
        await Check(blue);
        var created=await Call(Request.CreateInput,new {sceneName=Scene,inputName=source,inputKind="ffmpeg_source",
            inputSettings=new {is_local_file=false,input=$"tcp://127.0.0.1:{pipe.Port}",input_format="mpegts",
                ffmpeg_options="probesize=131072 analyzeduration=300000",buffering_mb=0, restart_on_activate=false,
                reconnect_delay_sec=2,close_when_inactive=true},sceneItemEnabled=true});
        attached=true;
        if(created.TryGetProperty("inputUuid",out var uuid)) liveUuid=uuid.GetString();
        hasBlue=blue;
        liveItem=created.GetProperty("sceneItemId").GetInt32();
        if(blue) await Call(Request.SetSceneItemIndex,new {sceneName=Scene,
            sceneItemId=created.GetProperty("sceneItemId").GetInt32(),sceneItemIndex=0});
    }
    public async Task StartLive(CancellationToken ct)
    {
        await CheckProgram();
        if((await Call(Request.GetRecordStatus)).GetProperty("outputActive").GetBoolean())
            throw new IOException("录制设备被占用");
        ct.ThrowIfCancellationRequested();
        await Call(Request.StartRecord);
        ownsRecording=true;
        for(int i=0;i<60;i++)
        {
            if((await Call(Request.GetRecordStatus)).GetProperty("outputActive").GetBoolean())return;
            await Task.Delay(100,ct);
        }
        throw new TimeoutException("录制未启动");
    }
    public async Task MonitorLive(CancellationToken ct)
    {
        long duration=-1,bytes=-1;
        var moving=Stopwatch.StartNew();
        while(true)
        {
            await Task.Delay(400,ct);
            await routing.WaitAsync(ct);
            try
            {
                if(routingStopped) return;
                await CheckProgram();
                var state=await Call(Request.GetRecordStatus);
                if(!ownsRecording || !state.GetProperty("outputActive").GetBoolean())
                {
                    ownsRecording=false;
                    throw new IOException("本场录制已被停止");
                }
                if(state.GetProperty("outputPaused").GetBoolean())throw new IOException("本场录制被暂停");
                long next=state.GetProperty("outputDuration").GetInt64();
                long written=state.GetProperty("outputBytes").GetInt64();
                if(next<duration || written<bytes)
                {
                    ownsRecording=false;
                    throw new IOException("录制计数重置，请人工确认归属");
                }
                if(next>duration && written>bytes)
                {
                    duration=next;
                    bytes=written;
                    moving.Restart();
                }
                if(moving.Elapsed.TotalSeconds>5)throw new IOException("录制写入停滞");
            }
            catch
            {
                // Block a queued frame before releasing the socket to the cleanup path.
                StopRouting();
                throw;
            }
            finally { routing.Release(); }
        }
    }
    // Mute only this session's random source, never an operator input.
    public async Task CutAudio()
    {
        if(!attached || !ownsRecording) return;
        await Call(Request.SetInputMute,new {inputName=source,inputMuted=true});
        if(!(await Call(Request.GetInputMute,new {inputName=source})).GetProperty("inputMuted").GetBoolean())
            throw new IOException("OBS 未确认静音");
        Console.WriteLine("STUDIO_MUTED");
    }

    public async Task<(long Ms,long Bytes)> FinishLive()
    {
        try
        {
            if(!ownsRecording)return (0,0);
            var before=await Call(Request.GetRecordStatus);
            if(!ownsRecording || !before.GetProperty("outputActive").GetBoolean()) throw new IOException("录制已中止");
            long ms=before.GetProperty("outputDuration").GetInt64();
            var path=(await Call(Request.StopRecord)).GetProperty("outputPath").GetString();
            ownsRecording=false;
            var drain=Stopwatch.StartNew();
            while((await Call(Request.GetRecordStatus)).GetProperty("outputActive").GetBoolean())
            {
                if(drain.Elapsed.TotalSeconds>20)throw new TimeoutException("OBS 未停止");
                await Task.Delay(120);
            }
            await CheckOff();
            if(path==null || !File.Exists(path) || new FileInfo(path).Length<4096)throw new IOException("未确认录像");
            RecordedFile=path;
            return (ms,new FileInfo(path).Length);
        }
        finally
        {
            if(attached)
            {
                attached=false;
                if(!string.IsNullOrEmpty(liveUuid))
                    await Call(Request.RemoveInput,new {inputUuid=liveUuid});
                else
                    await Call(Request.RemoveInput,new {inputName=source});
            }
        }
    }
}
