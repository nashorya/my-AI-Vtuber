using System.Diagnostics;
using System.Net.WebSockets;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

// Typed OBS operations. Only the separately armed studio-air path can start a stream.
internal sealed partial class ObsRecorder : IDisposable
{
    private enum Request
    {
        GetStreamServiceSettings, SetStreamServiceSettings, StartStream, StopStream,
        GetVersion, GetStreamStatus, GetRecordStatus, GetProfileList, GetSceneCollectionList,
        CreateScene, CreateSceneItem, SetCurrentProgramScene, GetSceneList, GetInputList, GetSceneItemList, GetVideoSettings, CreateInput,
        GetSpecialInputs, GetInputMute, SetInputMute, GetInputVolume, GetInputSettings, SetSceneItemIndex, StartRecord, StopRecord, SetSceneItemEnabled, GetMediaInputStatus, RemoveInput
    }
    private const string Scene="Xiaoshuang";
    private readonly string source="Show-"+Guid.NewGuid().ToString("N");
    private readonly ClientWebSocket ws = new();
    public void Dispose()=>ws.Dispose();

    private async Task<JsonElement> Read(CancellationToken ct)
    {
        var buffer = new byte[65536];
        using var stream=new MemoryStream();
        while (stream.Length < 1024*1024)
        {
            var r=await ws.ReceiveAsync(buffer.AsMemory(),ct);
            if(r.MessageType!=WebSocketMessageType.Text) throw new EndOfStreamException("OBS 已断开");
            stream.Write(buffer,0,r.Count);
            if(r.EndOfMessage) return JsonSerializer.Deserialize<JsonElement>(stream.ToArray());
        }
        throw new InvalidDataException();
    }
    private async Task Write(object message,CancellationToken ct) =>
        await ws.SendAsync(JsonSerializer.SerializeToUtf8Bytes(message).AsMemory(),WebSocketMessageType.Text,true,ct);

    public async Task Connect(int port,string password,CancellationToken ct)
    {
        using var due=CancellationTokenSource.CreateLinkedTokenSource(ct);
        due.CancelAfter(TimeSpan.FromSeconds(8));
        await ws.ConnectAsync(new Uri($"ws://127.0.0.1:{port}"),due.Token);
        var hello=await Read(due.Token);
        if (hello.GetProperty("op").GetInt32()!=0 || !hello.GetProperty("d").TryGetProperty("authentication",out var auth)
            || password.Length==0) throw new InvalidOperationException("需要开启 OBS WebSocket 密码认证");
        static string Hash(string s)=>Convert.ToBase64String(SHA256.HashData(Encoding.UTF8.GetBytes(s)));
        string authentication=Hash(Hash(password+auth.GetProperty("salt").GetString())+auth.GetProperty("challenge").GetString());
        await Write(new {op=1,d=new {rpcVersion=1,authentication,eventSubscriptions=64}},due.Token);
        if ((await Read(due.Token)).GetProperty("op").GetInt32()!=2) throw new InvalidOperationException("OBS 未就绪");
    }

    private async Task<JsonElement> Call(Request request,object? args=null,CancellationToken ct=default)
    {
        using var due=CancellationTokenSource.CreateLinkedTokenSource(ct);
        due.CancelAfter(TimeSpan.FromSeconds(12));
        string requestType=request.ToString(),requestId=Guid.NewGuid().ToString("N");
        await Write(new {op=6,d=new {requestType,requestId,requestData=args??new {}}},due.Token);
        while (true)
        {
            var msg=await Read(due.Token);
            // A subsequent recording started by the operator must never inherit our ownership.
            if (msg.GetProperty("op").GetInt32()==5)
            {
                var evt=msg.GetProperty("d");
                if (streamOwned && evt.GetProperty("eventType").GetString()=="StreamStateChanged" &&
                    evt.GetProperty("eventData").GetProperty("outputState").GetString() is
                        "OBS_WEBSOCKET_OUTPUT_STOPPING" or "OBS_WEBSOCKET_OUTPUT_STOPPED")
                    streamLost=true;
                if (evt.GetProperty("eventType").GetString()=="RecordStateChanged" &&
                    evt.GetProperty("eventData").GetProperty("outputState").GetString() is
                        "OBS_WEBSOCKET_OUTPUT_STOPPING" or "OBS_WEBSOCKET_OUTPUT_STOPPED")
                    ownsRecording=false;
                continue;
            }
            if (msg.GetProperty("op").GetInt32()!=7) continue;
            var d=msg.GetProperty("d");
            if (d.GetProperty("requestId").GetString()!=requestId || d.GetProperty("requestType").GetString()!=requestType)
                throw new InvalidDataException("OBS 请求不匹配");
            var status=d.GetProperty("requestStatus");
            if(!status.GetProperty("result").GetBoolean())
                throw new InvalidOperationException($"OBS {requestType} 失败 ({status.GetProperty("code")})");
            return d.TryGetProperty("responseData",out var data)?data:default;
        }
    }
    private async Task CheckOff()
    {
        var output=await Call(Request.GetStreamStatus);
        if(streamOwned) { await VerifyStream(output); return; }
        if (output.GetProperty("outputActive").GetBoolean() || output.GetProperty("outputReconnecting").GetBoolean())
            throw new InvalidOperationException("OBS 已在推流或重连，停止彩排");
    }

    private async Task CheckIsolation()
    {
        if ((await Call(Request.GetProfileList)).GetProperty("currentProfileName").GetString()!="Show" ||
            (await Call(Request.GetSceneCollectionList)).GetProperty("currentSceneCollectionName").GetString()!="Rehearsal")
            throw new InvalidOperationException("请切换到 Show 配置和 Rehearsal 场景集合");
        var devices=await Call(Request.GetSpecialInputs);
        if(devices.EnumerateObject().Any(device => device.Value.ValueKind!=JsonValueKind.Null))
            throw new InvalidOperationException("请禁用全部全局音频设备");
    }

    public async Task Check(bool blue=false)
    {
        var version=await Call(Request.GetVersion);
        var available=version.GetProperty("availableRequests").EnumerateArray().Select(x=>x.GetString()).ToHashSet();
        if(Enum.GetNames<Request>().Any(n=>!available.Contains(n))) throw new InvalidOperationException("OBS 请求集不完整");
        await CheckOff();
        if ((await Call(Request.GetRecordStatus)).GetProperty("outputActive").GetBoolean()) throw new InvalidOperationException("OBS 正在录制");
        await CheckIsolation();
        var scenes=await Call(Request.GetSceneList);
        var inputs=(await Call(Request.GetInputList)).GetProperty("inputs");
        var items=(await Call(Request.GetSceneItemList,new {sceneName=Scene})).GetProperty("sceneItems");
        int expected=blue?1:0;
        if(layouts!=null)
        {
            if(blue || items.GetArrayLength()!=0) throw new InvalidOperationException("基础场景需为空");
            await CheckLayouts(scenes,inputs,true);
        }
        else if(scenes.GetProperty("scenes").GetArrayLength()!=1 || scenes.GetProperty("currentProgramSceneName").GetString()!=Scene ||
            inputs.GetArrayLength()!=expected || items.GetArrayLength()!=expected)
            throw new InvalidOperationException(blue ? "专用场景 Xiaoshuang 只能保留 VTS-Blue 捕获源，关闭全局音频" :
                "需要唯一空场景 Xiaoshuang，禁用全部全局音频设备");
        if(blue)
        {
            if (items[0].GetProperty("sourceName").GetString()!="VTS-Blue" ||
                !items[0].GetProperty("sceneItemEnabled").GetBoolean())
                throw new InvalidOperationException("请开启 VTS-Blue 捕获源");
            var capture=await Call(Request.GetInputSettings,new {inputName="VTS-Blue"});
            var settings=capture.GetProperty("inputSettings");
            string? kind=capture.GetProperty("inputKind").GetString();
            // A preconfigured transparent VTS game capture on Windows. Headless Linux
            // rehearsals have a separate loopback-only, video-only Cubism source.
            bool valid=OperatingSystem.IsWindows()
                ? kind=="game_capture" && settings.TryGetProperty("window",out var window)
                    && window.GetString()?.EndsWith(":VTube Studio.exe",StringComparison.OrdinalIgnoreCase)==true
                    && settings.TryGetProperty("capture_mode",out var mode) && mode.GetString()=="window"
                    && settings.TryGetProperty("allow_transparency",out var alpha) && alpha.GetBoolean()
                    && !(settings.TryGetProperty("capture_audio",out var audio) && audio.GetBoolean())
                : OperatingSystem.IsLinux() && kind=="ffmpeg_source"
                    && settings.GetProperty("input").GetString()=="tcp://127.0.0.1:19652"
                    && settings.GetProperty("input_format").GetString()=="nut"
                    && !settings.GetProperty("is_local_file").GetBoolean();
            if(!valid) throw new InvalidOperationException("请使用 VTube Studio 指定窗口的透明游戏捕获，关闭应用音频");
        }
        var size=await Call(Request.GetVideoSettings);
        if (size.GetProperty("baseWidth").GetInt32()!=1280 || size.GetProperty("baseHeight").GetInt32()!=720)
            throw new InvalidOperationException("请使用 1280×720 画布");
        Console.WriteLine($"OBS {version.GetProperty("obsVersion")} · 专用场景 · 推流关闭");
    }

    public async Task<(long MediaMs,long FileBytes)> Record(string file, CancellationToken ct)
    {
        if (!File.Exists(file) || !Path.IsPathFullyQualified(file) || new Uri(file).IsUnc) throw new FileNotFoundException("缺少本地节目源");
        await Check();
        ct.ThrowIfCancellationRequested();
        bool created=false, recording=false;
        string? path=null;
        long expected=0,latest=-1;
        try
        {
            var item=await Call(Request.CreateInput,new {sceneName=Scene, inputName=source, inputKind="ffmpeg_source",
                inputSettings=new {is_local_file=true, local_file=file,looping=false,restart_on_activate=true,
                    clear_on_media_end=false,close_when_inactive=true},sceneItemEnabled=false});
            created=true;
            await CheckOff();
            ct.ThrowIfCancellationRequested();
            await Call(Request.StartRecord);
            recording=true;
            var watch=Stopwatch.StartNew();
            while (!(await Call(Request.GetRecordStatus)).GetProperty("outputActive").GetBoolean())
            {
                if(watch.Elapsed.TotalSeconds>7) throw new TimeoutException("录制未启动");
                await Task.Delay(100,ct);
            }
            await Call(Request.SetSceneItemEnabled,new {sceneName=Scene,sceneItemId=item.GetProperty("sceneItemId").GetInt32(),sceneItemEnabled=true});
            var moved=watch.Elapsed;
            while (true)
            {
                await Task.Delay(300,ct);
                var media=await Call(Request.GetMediaInputStatus,new {inputName=source});
                var state=media.GetProperty("mediaState").GetString();
                if(state=="OBS_MEDIA_STATE_ENDED" && expected>0 && latest>=expected-1600) break;
                if(state=="OBS_MEDIA_STATE_ERROR" || watch.Elapsed-moved>TimeSpan.FromSeconds(10))
                    throw new IOException("节目源播放失败或卡住");
                if(media.TryGetProperty("mediaDuration",out var duration) && duration.ValueKind==JsonValueKind.Number)
                    expected=Math.Max(expected,duration.GetInt64());
                if(media.TryGetProperty("mediaCursor",out var cursor) && cursor.ValueKind==JsonValueKind.Number && cursor.GetInt64()>latest)
                {
                    if(latest<0 || latest/15000!=cursor.GetInt64()/15000) Console.WriteLine($"OBS 录制 {cursor.GetInt64()/1000}s / {expected/1000}s");
                    latest=cursor.GetInt64();
                    moved=watch.Elapsed;
                }
                await CheckOff();
                if(!(await Call(Request.GetRecordStatus)).GetProperty("outputActive").GetBoolean())
                {
                    recording=false;
                    throw new IOException("录制被中止");
                }
            }
            await Task.Delay(420,ct);
        }
        finally
        {
            try
            {
                if(recording && (await Call(Request.GetRecordStatus)).GetProperty("outputActive").GetBoolean())
                {
                    path=(await Call(Request.StopRecord)).GetProperty("outputPath").GetString();
                    // StopRecord acknowledges the request before the muxer finishes draining.
                    // Keep the source alive until OBS has actually closed the output.
                    var drain = Stopwatch.StartNew();
                    while ((await Call(Request.GetRecordStatus)).GetProperty("outputActive").GetBoolean())
                    {
                        if (drain.Elapsed.TotalSeconds > 20) throw new TimeoutException("OBS 录制尚未结束");
                        await Task.Delay(150);
                    }
                }
            }
            finally
            {
                if(created) await Call(Request.RemoveInput,new {inputName=source});
            }
        }
        await CheckOff();
        if ((await Call(Request.GetRecordStatus)).GetProperty("outputActive").GetBoolean() ||
            path==null || !File.Exists(path) || new FileInfo(path).Length<4096) throw new IOException("未确认录制文件");
        Console.WriteLine($"OBS 录制完成 · 推流关闭 · {path}");
        return (expected,new FileInfo(path).Length);
    }
}
