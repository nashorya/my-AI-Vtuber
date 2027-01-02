using System.Diagnostics;
using System.Text.Json;
using AIVTuber.Core.Config;
using AIVTuber.Core.Vts;

namespace AIVTuber.Core.LiveStream;

/// Single writer for the Blue-R15 stage. Neither model output nor chat can name a VTS file or hotkey.
public sealed class BlueStage : IAsyncDisposable
{
    private readonly VtsClient client;
    private readonly Action<string> log;
    private readonly CancellationTokenSource life = new();
    private readonly Dictionary<string,string> motions = new();
    private readonly HashSet<string> active = new();
    private bool startedDrive;
    private string modelId = "";
    private volatile StageCue? turn;
    private volatile float energy;
    private static readonly string[] Faces = ["Smile","Shy","Surprised","Curious","Greeting","WinkL","Laugh"];
    private static readonly Dictionary<string,(string Motion,string Pose)> Hands = new()
    {
        ["wave"] = ("XS_WaveHands.motion3.json","WaveOn"),
        ["read"] = ("XS_ReadHands.motion3.json","ReadingOn"),
        ["game"] = ("XS_GameHands.motion3.json","ControllerOn")
    };
    private static string Expression(string id) => $"XS_{id}.exp3.json";
    public Task Completion { get; private set; } = Task.CompletedTask;
    public static bool Enabled => Environment.GetEnvironmentVariable("HER_BLUE_VTS") == "1";
    public BlueStage(Action<string> log)
    {
        this.log = log;
        string? port = Environment.GetEnvironmentVariable("HER_VTS_PORT");
        int number = port == null ? 8001 : int.Parse(port);
        if (number is < 1 or > 65535) throw new ArgumentException("VTS 端口无效");
        client = new VtsClient(new VtsConfig { Host = "127.0.0.1", Port = number });
        client.OnStateChanged += (_, state) => log("VTS · " + state);
    }

    public async Task StartAsync(CancellationToken ct)
    {
        await client.ConnectAsync(ct);
        var current = await client.QueryAsync("CurrentModelRequest", ct);
        if (!current.GetProperty("modelLoaded").GetBoolean() ||
            !string.Equals(current.GetProperty("live2DModelName").GetString(), "Blue-R15-HD.model3.json", StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("请在 VTS 中先打开随包的 Blue-R15-HD 模型");
        modelId = current.GetProperty("modelID").GetString()!;
        var parameters = await ReadAsync(ct);
        foreach (var id in new[]{"ParamGesture","ParamGaming","ParamMouthOpenY","ParamAngleY","ParamEyeLOpen","ParamEyeROpen"})
            if (!parameters.ContainsKey(id)) throw new InvalidDataException("Blue 模型缺少 " + id);
        var inputs = (await client.QueryAsync("InputParameterListRequest",ct))
            .GetProperty("defaultParameters").EnumerateArray().Select(p => p.GetProperty("name").GetString()).ToHashSet();
        foreach (var name in Tracking("none", 0, 0, 0).Keys)
            if (!inputs.Contains(name)) throw new InvalidDataException("VTS 输入不可用 " + name);
        var state = await client.QueryAsync("ExpressionStateRequest", ct);
        CheckId(state);
        var expressions = state.GetProperty("expressions").EnumerateArray()
            .ToDictionary(p => p.GetProperty("file").GetString()!, p => p.GetProperty("active").GetBoolean());
        foreach (var name in Faces.Concat(Hands.Values.Select(v => v.Pose)).Append("HandsDown"))
        {
            if (!expressions.TryGetValue(Expression(name), out var on))
                throw new InvalidOperationException("缺少 " + Expression(name) + "，请导入随包模型");
            if (on) throw new InvalidOperationException("请先在 VTS 中清除残留的 XS 表情");
        }
        var keys = await client.GetHotkeyListAsync(ct);
        foreach (var (gesture, hand) in Hands)
        {
            var key = SelectMotion(keys, hand.Motion);
            if (key != null) motions.Add(gesture,key);
        }
        log($"VTS · Blue-R15-HD · {motions.Count}/3 手部动画热键，其余使用模型姿势");
        startedDrive = true;
        Completion = Task.Run(() => Drive(life.Token));
    }

    internal static string? SelectMotion(IEnumerable<VtsHotkeyInfo> keys, string file) =>
        keys.FirstOrDefault(k => k.Type == "TriggerAnimation" && k.File == file && k.HotkeyId.Length != 0)?.HotkeyId;

    private void CheckId(JsonElement state)
    {
        if (state.GetProperty("modelID").GetString() != modelId || string.IsNullOrEmpty(modelId))
            throw new InvalidOperationException("VTS 模型已切换，已停止控制");
    }

    public async Task<Dictionary<string,float>> ReadAsync(CancellationToken ct)
    {
        var snapshot = await client.QueryAsync("Live2DParameterListRequest",ct);
        CheckId(snapshot);
        return snapshot.GetProperty("parameters").EnumerateArray().ToDictionary(
            p => p.GetProperty("name").GetString()!, p => p.GetProperty("value").GetSingle());
    }

    public bool HasMotion(string gesture) => motions.ContainsKey(gesture);
    public void Speak(StageCue cue) { energy = 0; turn = cue; }
    public void Rms(float value) => energy = float.IsFinite(value) ? Math.Clamp(value,0,1) : 0;
    public void Rest() { energy = 0; turn = null; }

    internal static string ActionFor(StageCue? cue) => cue?.Gesture switch
    {
        "wave" or "read" or "game" or "wink" or "nod" or "shake" or "none" => cue.Gesture,
        _ => cue?.Phase switch
        {
            "intro" or "outro" => "wave", "reveal" => "wink", "reply" => "read",
            "draw" => "nod", _ => "none"
        }
    };

    internal static Dictionary<string,float> Tracking(string gesture, float t, float age, float mouth, float speech = 0)
    {
        // Slow posture shifts under a faster, damped gesture. Keep the jaw independent.
        float beat = MathF.Sin(age * 7.4f) * MathF.Exp(-age * .76f);
        float lean = 1 - MathF.Exp(-age * 7);
        float accent = lean * MathF.Exp(-age * .85f);
        float x = 6*MathF.Sin(t*1.19f) + 2*MathF.Sin(t*2.31f);
        float y = 3*MathF.Sin(t*1.76f) + 1.4f*MathF.Sin(t*.73f);
        float z = 4*MathF.Sin(t*1.38f) - .27f*x;
        x += speech * 6*MathF.Sin(t*2.8f);
        y += speech * (5*MathF.Sin(t*4.3f) - 2);
        z += speech * 4*MathF.Sin(t*2.3f);
        switch (gesture)
        {
            case "shake": x += 32*beat; z -= 7*beat; break;
            case "nod": y -= 29*beat; z += 4*accent; break;
            case "wave": z += 15*accent; x -= 10*accent; y += 6*beat; break;
            case "wink": z -= 19*accent; x += 11*accent; break;
            case "read": y -= 11*lean; x += 6*lean*MathF.Sin(age*2); break;
            case "game": z += 9*lean*MathF.Sin(age*3); y -= 6*lean; break;
        }
        float blinkTime = t + .44f*MathF.Sin(t*1.2f);
        float blink = Math.Clamp(Math.Abs((blinkTime % 3.83f) - 2.81f) * 10f, 0f, 1f);
        bool wink = gesture == "wink" && age is > .16f and < .64f;
        return new()
        {
            ["FaceAngleX"] = Math.Clamp(x,-30,30),
            ["FaceAngleY"] = Math.Clamp(y,-30,30),
            ["FaceAngleZ"] = Math.Clamp(z,-20,20),
            ["MouthOpen"] = Math.Clamp(mouth,0,1),
            ["EyeOpenLeft"] = wink ? 0 : blink,
            ["EyeOpenRight"] = wink ? 1 : blink
        };
    }

    private async Task Change(HashSet<string> wanted, CancellationToken ct)
    {
        if (active.SetEquals(wanted)) return;
        CheckId(await client.QueryAsync("CurrentModelRequest",ct));
        foreach (string id in active.Except(wanted).ToArray())
        {
            await client.SetExpressionAsync(Expression(id),false,ct);
            active.Remove(id);
        }
        foreach (string id in wanted.Except(active).ToArray())
        {
            active.Add(id);
            await client.SetExpressionAsync(Expression(id),true,ct);
        }
    }

    private async Task Drive(CancellationToken stop)
    {
        using var timer = new PeriodicTimer(TimeSpan.FromMilliseconds(33));
        var clock = Stopwatch.StartNew();
        StageCue? last = null;
        float started = 0, mouth = 0, speech = 0, nextCheck = 0;
        // Abort only between frames. Cancelling an in-flight ClientWebSocket send
        // would also abort the socket needed to release the last expressions.
        var ct = CancellationToken.None;
        Dictionary<string,float> angles = new() { ["FaceAngleX"]=0, ["FaceAngleY"]=0, ["FaceAngleZ"]=0 };
        while (await timer.WaitForNextTickAsync(stop))
        {
            float t = (float)clock.Elapsed.TotalSeconds;
            var cue = turn;
            var gesture = ActionFor(cue);
            if (t >= nextCheck || last != cue)
            {
                CheckId(await client.QueryAsync("CurrentModelRequest",ct));
                nextCheck = t + .4f;
            }
            if (last != cue)
            {
                last = cue;
                started = t;
                if (cue != null)
                {
                    log($"BLUE {cue.Phase} {cue.Emotion} {gesture} [{cue.Gesture ?? "auto"}]");
                    if (motions.TryGetValue(gesture, out var hotkey)) await client.TriggerHotkeyAsync(hotkey,ct);
                }
            }
            float age = t - started;
            HashSet<string> wanted = [];
            if (cue != null)
            {
                string face = cue.Emotion switch
                {
                    "shy" or "sad" or "upset" => "Shy", "surprised" => "Surprised",
                    "angry" => "Curious", _ => "Smile"
                };
                if (gesture == "wink" && age < .7f) face = "WinkL";
                else if (gesture == "wave" && age < 1.5f) face = "Greeting";
                else if (cue.Phase == "reveal" && age < 1.6f) face = "Laugh";
                wanted.Add(face);
            }
            wanted.Add(Hands.TryGetValue(gesture, out var hand) ? hand.Pose : "HandsDown");
            await Change(wanted,ct);
            float target = cue == null ? 0 : Math.Clamp((MathF.Sqrt(energy) - .045f)*3.15f,0,.96f);
            mouth += (target - mouth)*(target > mouth ? .82f : .56f);
            speech += (target - speech)*(target > speech ? .24f : .085f);
            var frame = Tracking(gesture,t,age,mouth < .018f ? 0 : mouth,speech);
            foreach (var axis in angles.Keys)
                frame[axis] = angles[axis] += .4f*(frame[axis]-angles[axis]);
            await client.InjectAsync(frame,ct);
        }
    }

    public async ValueTask DisposeAsync()
    {
        life.Cancel();
        try { await Completion; }
        catch (OperationCanceledException) when (life.IsCancellationRequested) { }
        catch (Exception ex) { log("VTS · " + ex.Message); }
        try
        {
            using var due = new CancellationTokenSource(TimeSpan.FromSeconds(2));
            if (client.IsConnected && !string.IsNullOrEmpty(modelId) && startedDrive)
            {
                CheckId(await client.QueryAsync("CurrentModelRequest",due.Token));
                await Change([],due.Token);
                await client.InjectAsync(Tracking("none",0,0,0),due.Token);
            }
        }
        catch (Exception ex) { log("VTS · 退出时未能复位 " + ex.Message); }
        finally { await client.DisconnectAsync(); client.Dispose(); life.Dispose(); }
    }
}
