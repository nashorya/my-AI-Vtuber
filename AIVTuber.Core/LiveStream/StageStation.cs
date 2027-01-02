using System.Net.WebSockets;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace AIVTuber.Core.LiveStream;

/// Only the show result and coarse availability may leave the workstation.
public sealed record StationBrief(int Frames, int Spoken, int Sections, int Wins, int Calls,
    bool PublicLive, string Recording, bool Completed);
public sealed record StationPulse(int Version, string Device, string Profile, string State,
    string? Job = null, StationBrief? Result = null,
    [property:JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)] StationAvailability? Availability = null);
public sealed record StationReply(int Version, string Action, string? Job, int Remaining);

public static class StationProtocol
{
    public static readonly JsonSerializerOptions Json = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow,
        RespectRequiredConstructorParameters = true
    };

    public static bool Id(string? value) =>
        value is {Length: 32} && value.All(c => c is >= '0' and <= '9' or >= 'a' and <= 'f');

    public static bool ValidEndpoint(Uri uri) =>
        uri.IsAbsoluteUri && (uri.Scheme == "wss" ||
            (uri.Scheme == "ws" && uri.Host is "127.0.0.1" or "[::1]")) &&
        uri.UserInfo.Length == 0 && uri.Query.Length == 0 && uri.Fragment.Length == 0 &&
        uri.AbsolutePath == "/ws/live-stage/station";

    public static StationReply Parse(ReadOnlySpan<byte> data, StationPulse sent)
    {
        var r = JsonSerializer.Deserialize<StationReply>(data, Json) ?? throw new InvalidDataException();
        if (r.Version != 1 || r.Action is null || r.Action != "begin" && r.Remaining != 0)
            throw new InvalidDataException("Invalid version or expiry");
        bool valid = r.Action switch
        {
            "begin" => sent.State == "idle" && sent.Job == null && Id(r.Job) && r.Remaining is >=0 and <=300000,
            "wait" => sent.State == "idle" && r.Job == null,
            "occupied" => r.Job == sent.Job,
            "continue" => r.Job == sent.Job && sent.State is "running" or "manual",
            "cancel" => r.Job == sent.Job && sent.State == "running",
            "ack" => r.Job == sent.Job && sent.State is not ("running" or "manual" or "idle"),
            "discard" => sent.Job != null && r.Job == sent.Job,
            _ => false
        };
        return valid ? r : throw new InvalidDataException("Invalid station response");
    }

    public static bool CanAccept(StationReply offer, TimeSpan roundTrip) =>
        offer.Action == "begin" && Id(offer.Job) && roundTrip >= TimeSpan.Zero &&
        roundTrip.TotalMilliseconds + 200 < offer.Remaining;

    public static bool MustStop(string state, TimeSpan unconfirmed) =>
        state == "running" && unconfirmed >= TimeSpan.FromSeconds(10);
}

public sealed class StageStation : IDisposable
{
    private ClientWebSocket? socket;
    private readonly Uri endpoint;
    private readonly string credential;
    private readonly byte[] frame = new byte[2048];

    public StageStation(Uri endpoint, string credential)
    {
        if (!StationProtocol.ValidEndpoint(endpoint) || credential.Length < 32 ||
            !credential.All(c => c is >= '!' and <= '~'))
            throw new ArgumentException("请检查工作站地址和凭证");
        this.endpoint = endpoint;
        this.credential = credential;
    }

    public void Disconnect()
    {
        socket?.Dispose();
        socket = null;
    }

    public void Dispose() => Disconnect();

    // Exactly one outstanding heartbeat. Never replay a server action from a previous socket.
    public async Task<StationReply> Poll(StationPulse status, CancellationToken stop)
    {
        using var deadline = CancellationTokenSource.CreateLinkedTokenSource(stop);
        deadline.CancelAfter(TimeSpan.FromSeconds(2));
        var ct = deadline.Token;
        try
        {
            if (socket == null)
            {
                socket = new ClientWebSocket();
                socket.Options.SetRequestHeader("Authorization", "Bearer " + credential);
                socket.Options.Proxy = null;
                await socket.ConnectAsync(endpoint, ct);
            }
            byte[] body = JsonSerializer.SerializeToUtf8Bytes(status, StationProtocol.Json);
            await socket.SendAsync(body, WebSocketMessageType.Text, true, ct);
            int offset = 0;
            while (offset < frame.Length)
            {
                var msg = await socket.ReceiveAsync(frame.AsMemory(offset), ct);
                if (msg.MessageType != WebSocketMessageType.Text) throw new InvalidDataException();
                offset += msg.Count;
                if (msg.EndOfMessage) return StationProtocol.Parse(frame.AsSpan(0, offset), status);
            }
            throw new InvalidDataException("Oversized station frame");
        }
        catch
        {
            Disconnect();
            throw;
        }
    }
}
