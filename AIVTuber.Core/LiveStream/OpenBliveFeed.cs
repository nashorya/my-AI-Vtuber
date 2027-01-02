using System.Net.WebSockets;
using System.Text.Json;

namespace AIVTuber.Core.LiveStream;

// Read-only OpenBLive Studio v0.3.1. The session payload may contain credentials.
// Project only the few fields needed by the local dashboard, never forward a raw frame.
public sealed class OpenBliveFeed
{
    public static Danmaku? ParseComment(JsonElement frame, bool withGifts=false)
    {
        if (frame.ValueKind!=JsonValueKind.Object || !frame.TryGetProperty("event",out var ev) || ev.ValueKind!=JsonValueKind.String || ev.GetString()!="danmu.message" ||
            !frame.TryGetProperty("data",out var data) || data.ValueKind!=JsonValueKind.Object ||
            !data.TryGetProperty("type",out var type) || type.ValueKind!=JsonValueKind.String ||
            !(type.GetString()=="danmu" || (withGifts && type.GetString() is "gift" or "guard")) ||
            !data.TryGetProperty("content",out var content) || content.ValueKind!=JsonValueKind.String ||
            !data.TryGetProperty("sender",out var name) || name.ValueKind!=JsonValueKind.String) return null;
        string Field(string key,int limit)
        {
            if (!data.TryGetProperty(key,out var value) ||
                value.ValueKind is not (JsonValueKind.String or JsonValueKind.Number)) return "";
            string text=value.ToString();
            return text.Length<=limit ? text : "";
        }
        string uid=Field("sender_uid",20);
        if (!ulong.TryParse(uid,out var number) || number==0 || number.ToString()!=uid) uid="";
        string id=Field("danmu_msg_id",128);
        if (id.Length==0) id=Field("danmu_id_str",128);
        if (id.Length==0) id=Field("id",128);
        bool gift=type.GetString()!="danmu";
        string text=content.GetString()!;
        if(gift)
        {
            string item=Field("gift_name",30);
            if(item.Length==0 || !int.TryParse(Field("gift_count",6),out var count) || count<1) return null;
            text=$"{item} × {count}";
        }
        var d = new Danmaku { Content=text, Kind=gift?"gift":"comment", Username=name.GetString()!,
            Uid=uid, Source="openblive", EventId=id, Avatar=Field("sender_face",1024) };
        return d.Content.Length is >0 and <=300 && d.Username.Length<=80 ? d : null;
    }

    public static async Task ListenAsync(int port, string token, string room, Action<Danmaku> post,
        Action<string> status, CancellationToken ct, bool checkOnly=false,bool withGifts=false,bool requireMonitoring=false)
    {
        if (string.IsNullOrWhiteSpace(token) || string.IsNullOrWhiteSpace(room)) throw new ArgumentException("缺少 OpenBLive 房间或令牌");
        using var ws = new ClientWebSocket();
        ws.Options.SetRequestHeader("x-openblive-token",token);
        ws.Options.KeepAliveInterval=TimeSpan.FromSeconds(12);
        ws.Options.KeepAliveTimeout=TimeSpan.FromSeconds(12);
        using var due=CancellationTokenSource.CreateLinkedTokenSource(ct);
        due.CancelAfter(TimeSpan.FromSeconds(8));
        await ws.ConnectAsync(new Uri($"ws://127.0.0.1:{port}/ws"),due.Token);
        var id=Guid.NewGuid().ToString("N");
        await ws.SendAsync(JsonSerializer.SerializeToUtf8Bytes(new {id,action="session.get",@params=new {}}).AsMemory(),
            WebSocketMessageType.Text,true,due.Token);
        bool matched=false;
        var buffer=new byte[1024*1024];
        while (true)
        {
            int offset=0;
            while (true)
            {
                if (offset==buffer.Length) throw new InvalidDataException();
                var part=await ws.ReceiveAsync(buffer.AsMemory(offset),due.Token);
                if (part.MessageType!=WebSocketMessageType.Text) throw new EndOfStreamException();
                offset+=part.Count;
                if (part.EndOfMessage) break;
            }
            using var doc=JsonDocument.Parse(buffer.AsMemory(0,offset));
            var frame=doc.RootElement;
            if (frame.TryGetProperty("id",out var rid) && rid.ValueKind==JsonValueKind.String && rid.GetString()==id)
            {
                if (!frame.GetProperty("ok").GetBoolean()) throw new InvalidOperationException("无法读取 OpenBLive 会话");
                var result=frame.GetProperty("result");
                if (result.GetProperty("session").GetProperty("room_id").ToString()!=room)
                    throw new InvalidOperationException("OpenBLive 房间不匹配");
                bool monitoring=result.GetProperty("danmu_running").GetBoolean();
                status(monitoring ? "OpenBLive · 弹幕监听中" : "OpenBLive · 已连接，弹幕监听未启动");
                if (requireMonitoring && !monitoring)
                    throw new InvalidOperationException("请先在 OpenBLive 中开启本房弹幕监听");
                if (checkOnly) return;
                matched=true;
                due.CancelAfter(Timeout.Infinite);
                continue;
            }
            if (matched && ParseComment(frame,withGifts) is { } d)
            {
                if (frame.GetProperty("data").TryGetProperty("room_id",out var current) && current.ToString()!=room) continue;
                post(d);
            }
        }
    }
}
