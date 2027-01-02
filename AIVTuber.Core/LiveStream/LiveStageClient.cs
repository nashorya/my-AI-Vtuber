using System.Net.WebSockets;
using System.Runtime.CompilerServices;
using System.Text.Json;
using System.Threading.Channels;

namespace AIVTuber.Core.LiveStream;

/// One outstanding turn. Never replay comments after reconnecting.
public sealed partial class LiveStageClient
{
    private readonly Channel<(Danmaku Comment, long Received)> _latest = Channel.CreateBounded<(Danmaku, long)>(
        new BoundedChannelOptions(1) { FullMode = BoundedChannelFullMode.DropOldest });
    private volatile bool _online;
    // The drawing inbox is scoped to one connection. Stamp the round at intake.
    private volatile DrawingInbox? _drawing;
    public sealed class DrawingInbox
    {
        public int Round;
        private readonly Channel<(Danmaku Comment,int Round)> _all =
            Channel.CreateBounded<(Danmaku,int)>(new BoundedChannelOptions(8192){SingleReader=true});
        public bool Post(Danmaku d)
        {
            var round=Volatile.Read(ref Round);
            if (round==0) return false;
            if (_all.Writer.TryWrite((d,round))) return true;
            throw new InvalidOperationException("画室判题队列已满，已中止本场计分");
        }
        public ValueTask<(Danmaku Comment,int Round)> Next(CancellationToken ct)=>_all.Reader.ReadAsync(ct);
    }
    public bool Post(Danmaku comment)
    {
        if (_online && comment.Content.Length is > 0 and <= 300 && comment.Username.Length <= 80)
            return _drawing?.Post(comment) ?? _latest.Writer.TryWrite((comment, Environment.TickCount64));
        return false;
    }

    public async Task RunAsync(Uri url, string token, Action<string> status,
        Action<string> emotion, Func<IAsyncEnumerable<byte[]>, CancellationToken, Task> play,
        CancellationToken stop)
    {
        if ((url.Scheme != "wss" && !(url.Scheme == "ws" && url.IsLoopback)) ||
            token.Length < 32 || url.UserInfo != "" || url.Query != "")
            throw new ArgumentException("请配置 WSS 地址和至少 32 位的直播密钥");
        while (!stop.IsCancellationRequested)
        {
            using var socket = new ClientWebSocket();
            socket.Options.SetRequestHeader("Authorization", "Bearer " + token);
            socket.Options.KeepAliveInterval = TimeSpan.FromSeconds(10);
            socket.Options.KeepAliveTimeout = TimeSpan.FromSeconds(10);
            using var lifetime = CancellationTokenSource.CreateLinkedTokenSource(stop);
            var ct = lifetime.Token;
            try
            {
                lifetime.CancelAfter(TimeSpan.FromSeconds(15));
                await socket.ConnectAsync(url, ct);
                var hello = await ReadJson(socket, ct);
                if (Kind(hello) != "ready" || hello.GetProperty("version").GetInt32() != 1 ||
                    hello.GetProperty("rate").GetInt32() != 24000) throw new InvalidDataException();
                lifetime.CancelAfter(Timeout.Infinite);
                while (_latest.Reader.TryRead(out _)) { }
                _online = true;
                status("小双已连接，等待弹幕");
                while (true)
                {
                    var reply = ReadJson(socket, ct);
                    var next = RecentAsync(ct);
                    if (await Task.WhenAny(reply, next) == reply)
                    {
                        await reply;
                        throw new InvalidDataException();
                    }
                    var d = await next;
                    lifetime.CancelAfter(TimeSpan.FromSeconds(65));
                    await Send(socket, new { username = d.Username, content = d.Content }, ct);
                    var command = await reply;
                    lifetime.CancelAfter(Timeout.Infinite);
                    if (Kind(command) is "skip" or "error")
                    {
                        status(Kind(command) == "skip" ? "已略过" : "直播模型暂不可用");
                        continue;
                    }
                    if (Kind(command) != "speech") throw new InvalidDataException();
                    var id = command.GetProperty("id").GetString()!;
                    status(command.GetProperty("text").GetString()!);
                    emotion(command.GetProperty("emotion").GetString()!);
                    lifetime.CancelAfter(TimeSpan.FromSeconds(45));
                    await play(Audio(socket, id, ct), ct);
                    ct.ThrowIfCancellationRequested();
                    await Send(socket, new { type = "played", id }, ct);
                    lifetime.CancelAfter(Timeout.Infinite);
                    status("播放完成，等待弹幕");
                }
            }
            catch (Exception ex) when (!stop.IsCancellationRequested)
            {
                status($"连接中断 ({ex.GetType().Name})，5 秒后重连");
            }
            finally
            {
                _online = false;
                lifetime.Cancel();
            }
            await Task.Delay(5000, stop);
        }
    }

    private async Task<Danmaku> RecentAsync(CancellationToken ct)
    {
        while (true)
        {
            var item = await _latest.Reader.ReadAsync(ct);
            if (Environment.TickCount64 - item.Received <= 12000) return item.Comment;
        }
    }

    private static string? Kind(JsonElement json) => json.GetProperty("type").GetString();
    private static Task Send(ClientWebSocket ws, object data, CancellationToken ct) =>
        ws.SendAsync(new ArraySegment<byte>(JsonSerializer.SerializeToUtf8Bytes(data)), WebSocketMessageType.Text, true, ct);

    private static async Task<(WebSocketMessageType Type, byte[] Data)> Read(ClientWebSocket ws, CancellationToken ct)
    {
        var buffer = new byte[65536];
        int offset = 0;
        while (offset < buffer.Length)
        {
            var part = await ws.ReceiveAsync(buffer.AsMemory(offset), ct);
            if (part.MessageType == WebSocketMessageType.Close) throw new EndOfStreamException();
            offset += part.Count;
            if (part.EndOfMessage) return (part.MessageType, buffer[..offset]);
        }
        throw new InvalidDataException();
    }

    private static async Task<JsonElement> ReadJson(ClientWebSocket ws, CancellationToken ct)
    {
        var frame = await Read(ws, ct);
        if (frame.Type != WebSocketMessageType.Text) throw new InvalidDataException();
        return JsonSerializer.Deserialize<JsonElement>(frame.Data);
    }

    private static async IAsyncEnumerable<byte[]> Audio(ClientWebSocket ws, string id,
        [EnumeratorCancellation] CancellationToken ct, string? session = null)
    {
        int size = 0;
        while (true)
        {
            var frame = await Read(ws, ct);
            if (frame.Type == WebSocketMessageType.Text)
            {
                var end = JsonSerializer.Deserialize<JsonElement>(frame.Data);
                if ((session != null && end.GetProperty("session").GetString() != session) || Kind(end) != "end" || end.GetProperty("id").GetString() != id ||
                    size == 0 || size % 2 != 0) throw new InvalidDataException();
                yield break;
            }
            size += frame.Data.Length;
            if (size > 1440000) throw new InvalidDataException();
            yield return frame.Data;
        }
    }
}
