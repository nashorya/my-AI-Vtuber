using System.Net.WebSockets;
using System.Runtime.CompilerServices;
using System.Text.Json;

namespace AIVTuber.Core.LiveStream;

public sealed record StageCue(string Id, string Text, string Emotion, string Phase,
                              int Round, string Subject, int Strokes, bool Reveal, string Guess, string? Gesture = null);

public sealed partial class LiveStageClient
{
    public async Task RunInteractiveAsync(Uri url, string token, Action<string> status, Action<string> emotion,
        Func<IAsyncEnumerable<byte[]>, CancellationToken, Task> play, CancellationToken stop, BlueStage? blue = null)
    {
        while (!stop.IsCancellationRequested)
        {
            try
            {
                await DuplexAsync(url, token, false, status, async (cue, samples, ct) =>
                {
                    status(cue.Text);
                    emotion(cue.Emotion);
                    blue?.Speak(cue);
                    try { await play(samples, ct); }
                    finally { blue?.Rest(); }
                    status("播放完成，等待下一段");
                }, stop, blueAvatar: blue != null);
            }
            catch (Exception ex) when (!stop.IsCancellationRequested)
            {
                status($"连接中断 ({ex.GetType().Name})，5 秒后重连");
            }
            await Task.Delay(5000, stop);
        }
    }

    // A single receive loop owns the PCM stream. The independent sender can forward comments
    // before a speech ends. Both it and the playback callback serialize writes through one gate.
    public async Task DuplexAsync(Uri url, string token, bool rehearsal, Action<string> status,
        Func<StageCue, IAsyncEnumerable<byte[]>, CancellationToken, Task> consume, CancellationToken stop,
        bool simulateGuess = true, Func<CancellationToken,Task<(long MediaMs,long FileBytes)>>? recordLocal = null,
        bool blueAvatar = false)
    {
        if ((url.Scheme != "wss" && !(url.Scheme == "ws" && url.IsLoopback)) ||
            token.Length < 32 || url.UserInfo.Length != 0 || url.Query.Length != 0)
            throw new ArgumentException("请检查舞台连接配置");
        using var socket = new ClientWebSocket();
        if (blueAvatar) socket.Options.SetRequestHeader("X-Her-Avatar", "blue-r15");
        socket.Options.SetRequestHeader("Authorization", "Bearer " + token);
        socket.Options.KeepAliveInterval = TimeSpan.FromSeconds(8);
        socket.Options.KeepAliveTimeout = TimeSpan.FromSeconds(12);
        using var life = CancellationTokenSource.CreateLinkedTokenSource(stop);
        using var gate = new SemaphoreSlim(1);
        var ct = life.Token;
        async Task Write(object data)
        {
            await gate.WaitAsync(ct);
            try { await Send(socket, data, ct); }
            finally { gate.Release(); }
        }
        life.CancelAfter(TimeSpan.FromSeconds(20));
        await socket.ConnectAsync(url, ct);
        var hello = await ReadJson(socket, ct);
        if (Kind(hello) != "ready" || hello.GetProperty("version").GetInt32()!=2 ||
            hello.GetProperty("rate").GetInt32()!=24000) throw new InvalidDataException("需要 v2 舞台");
        var session = hello.GetProperty("session").GetString() ?? throw new InvalidDataException();
        if (recordLocal != null && !rehearsal) throw new InvalidOperationException("仅彩排可录制");
        await Write(new {type="hello", session, mode = rehearsal ? "rehearsal" : "interactive", record_local=recordLocal!=null});
        while (_latest.Reader.TryRead(out _)) { }
        _online = !rehearsal;
        async Task SendComments()
        {
            try
            {
                while (!ct.IsCancellationRequested)
                {
                    var d = await RecentAsync(ct);
                    await Write(new {type="comment", session, username=d.Username, content=d.Content, round=0});
                }
            }
            catch (OperationCanceledException) when (ct.IsCancellationRequested) { }
            catch { life.Cancel(); throw; }
        }
        var sending = rehearsal ? Task.CompletedTask : SendComments();
        var ids = new HashSet<string>();
        var json = new JsonSerializerOptions { PropertyNameCaseInsensitive = true };
        try
        {
            status("小双已连接，准备开场");
            while (true)
            {
                life.CancelAfter(TimeSpan.FromSeconds(200));
                var frame = await ReadJson(socket, ct);
                if (frame.GetProperty("session").GetString() != session) throw new InvalidDataException();
                if (Kind(frame) == "record_local" && recordLocal!=null && ids.Count>0 &&
                    frame.GetProperty("count").GetInt32()==ids.Count)
                {
                    // Only the locally opted-in command can record. No RPC names, paths,
                    // sources, or credentials come from the remote end.
                    life.CancelAfter(TimeSpan.FromMinutes(15));
                    // ReceiveAsync must remain pending to service WebSocket ping/pong
                    // during the long render and OBS playback, and to notice a lost SSH tunnel.
                    var next = ReadJson(socket,ct);
                    try
                    {
                        var local=recordLocal(ct);
                        if (await Task.WhenAny(next,local)==next)
                        {
                            life.Cancel();
                            try { await local; } catch (OperationCanceledException) { }
                            throw new EndOfStreamException("节目提前中断");
                        }
                        var receipt=await local;
                        life.CancelAfter(TimeSpan.FromSeconds(20));
                        await Write(new { type="recorded", session, count=ids.Count, media_ms=receipt.MediaMs,
                            file_bytes=receipt.FileBytes, streaming=false });
                        frame=await next;
                        if (frame.GetProperty("session").GetString() != session || Kind(frame)!="finished" ||
                            frame.GetProperty("count").GetInt32()!=ids.Count) throw new InvalidDataException();
                        status("节目结束，服务器已确认录制结果");
                        return;
                    }
                    finally
                    {
                        life.Cancel();
                        try { await next; } catch (Exception) when (ct.IsCancellationRequested) { }
                    }
                }
                if (Kind(frame) == "finished" && rehearsal && recordLocal==null && ids.Count > 0 &&
                    frame.GetProperty("count").GetInt32()==ids.Count)
                {
                    status("节目结束");
                    return;
                }
                if (Kind(frame) != "speech") throw new InvalidDataException();
                var cue = frame.Deserialize<StageCue>(json) ?? throw new InvalidDataException();
                if (string.IsNullOrEmpty(cue.Id) || !ids.Add(cue.Id) || cue.Text is not {Length: > 0 and <= 90} ||
                    cue.Round is < 0 or > 2 || cue.Strokes is < 0 or > 10 || rehearsal && ids.Count > 12)
                    throw new InvalidDataException();
                life.CancelAfter(TimeSpan.FromSeconds(110));
                if (rehearsal && simulateGuess && cue is {Round:2, Phase:"draw", Strokes:6})
                {
                    string answer = cue.Subject switch { "whale"=>"鲸鱼", "rabbit"=>"兔子", _=>throw new InvalidDataException() };
                    await Write(new {type="comment", session, username="模拟弹幕", content=answer, simulated=true, round=2});
                }
                bool ended = false;
                async IAsyncEnumerable<byte[]> Chunks([EnumeratorCancellation] CancellationToken token = default)
                {
                    await foreach (var chunk in Audio(socket, cue.Id, token, session)) yield return chunk;
                    ended = true;
                }
                await consume(cue, Chunks(ct), ct);
                if (!ended) throw new InvalidDataException("语音没有完整消费");
                await Write(new { type = rehearsal ? "saved" : "played", session, id=cue.Id });
            }
        }
        finally
        {
            _online = false;
            life.Cancel();
            await sending;
        }
    }
}
