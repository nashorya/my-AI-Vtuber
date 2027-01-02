using AIVTuber.Core.LiveStream;
using System.Diagnostics;
using System.Text;
using System.Text.Json;
using System.Threading.Channels;

/// Local operator owns the executable, mode, limits, credentials, OBS and keyboard.
internal sealed class StationHost : IDisposable
{
    private readonly string home = Directory.GetCurrentDirectory();
    private readonly string stateRoot;
    private readonly string pending;
    private readonly FileStream lease;
    private readonly string python;
    private readonly string profile;
    private readonly bool obs;
    private readonly bool monitor;
    private readonly bool events;
    private readonly bool preview;
    private readonly string device;
    private readonly StageStation station;
    private readonly Channel<string> keys = Channel.CreateBounded<string>(64);
    private StationPulse state;
    private Process? process;
    private WindowsPresence? windows;
    private readonly StationReturn owner=new();
    private long nextCheck;
    private bool manual;
    private bool stopping;
    private bool armed = true;
    private string? requestedStop;
    private readonly Stopwatch contact = new();
    private readonly Stopwatch ending = new();

    private static string Setting(string key) => Environment.GetEnvironmentVariable(key) ?? "";
    private static void Save(string path, string value)
    {
        var tmp = path + ".part";
        File.WriteAllText(tmp, value);
        File.Move(tmp, path, true);
    }

    public StationHost(string[] args)
    {
        profile = args[0] switch { "station-air"=>"air", "station-host"=>"host", _=>"demo" };
        obs = args.Contains("--obs");
        monitor = args.Contains("--monitor");
        events = args.Contains("--events");
        preview = args.Contains("--preview");
        if (args.Skip(1).Any(a => a is not ("--obs" or "--events" or "--monitor" or "--preview")) ||
            profile == "demo" && (events || preview))
            throw new ArgumentException("请检查本机模式");
        if(profile=="air" && (!obs || !events || preview || Setting("HER_AIR_ARMED")!="one-show" ||
            !File.Exists(Setting("HER_BILI_ROOM_FILE")) || !File.Exists(Setting("HER_STAGE_LAYOUTS"))))
            throw new InvalidOperationException("缺少本机单场公开授权、房间、布局或弹幕配置");
        python = Setting("HER_STAGE_PYTHON");
        if (!Path.IsPathFullyQualified(python) || !File.Exists(python) || !File.Exists("renderer/stage/studio.py")
            || !File.Exists("attention.json") || !File.Exists("params.json") || !Directory.Exists("Ready"))
            throw new ArgumentException("请在完整开发包目录运行，并设置 HER_STAGE_PYTHON 绝对路径");
        if (profile != "demo" && string.IsNullOrWhiteSpace(Setting("BLUE_SSH")))
            throw new ArgumentException("请先配置本机舞台连接");
        station = new StageStation(new Uri(Setting("HER_STATION_URL")), Setting("HER_STATION_TOKEN"));
        Environment.SetEnvironmentVariable("HER_STATION_TOKEN", null);
        Environment.SetEnvironmentVariable("HER_STATION_OPERATOR_TOKEN", null);
        stateRoot = Path.Combine(home, ".station");
        Directory.CreateDirectory(stateRoot);
        lease = File.Open(Path.Combine(stateRoot, "lock"), FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);
        var identity = Path.Combine(stateRoot, "id");
        if (!File.Exists(identity)) Save(identity, Guid.NewGuid().ToString("N"));
        device = File.ReadAllText(identity).Trim();
        if (!StationProtocol.Id(device)) throw new InvalidDataException("工作站编号无效");
        pending = Path.Combine(stateRoot, "pending.json");
        state = Idle();
        if (File.Exists(pending))
        {
            var previous = JsonSerializer.Deserialize<StationPulse>(File.ReadAllBytes(pending), StationProtocol.Json);
            if (previous == null || previous.Device != device || !StationProtocol.Id(previous.Job) || previous.Profile != profile)
                throw new InvalidDataException("请用上次模式启动，以提交待确认结果");
            // An interrupted run is never automatically re-launched.
            state = previous.State is "running" or "manual" ? previous with { State = "failed" } : previous;
            if (profile != "demo" || previous.State=="manual") armed = false;
        }
    }

    private StationPulse Idle() => new(1,device,profile,"idle");
    private string Output => Path.Combine(stateRoot, state.Job!, "take");

    private void Change(string phase, StationBrief? summary = null)
    {
        state = state with { State = phase, Result = summary };
        Save(pending, JsonSerializer.Serialize(state, StationProtocol.Json));
        Console.WriteLine($"STATION {phase}");
    }

    private void Start(StationReply offer, TimeSpan elapsed)
    {
        state = state with { Job = offer.Job, Availability=null };
        if (!StationProtocol.CanAccept(offer, elapsed)) { Change("expired"); return; }
        if (!armed || (windows!=null && windows.Read().Reason!="ready")) { Change("busy"); return; }
        var job = Path.Combine(stateRoot, state.Job!);
        Directory.CreateDirectory(job);
        var marker = Path.Combine(job, "claimed");
        if (File.Exists(marker)) { Change("failed"); return; }
        using (File.Open(marker, FileMode.CreateNew, FileAccess.Write, FileShare.None)) {}
        if (profile != "demo") armed = false; // never arm multiple charged sessions in one launch
        Change("running");
        stopping = manual = false;
        requestedStop = null;
        try
        {
            var start = new ProcessStartInfo(python)
            {
                UseShellExecute = false, WorkingDirectory = home, RedirectStandardInput = true,
                StandardInputEncoding = new UTF8Encoding(false)
            };
            start.Environment["PYTHONPATH"] = string.Join(Path.PathSeparator, Path.Combine(home,"renderer","stage"),
                Path.Combine(home,"renderer"),home);
            start.Environment["PYTHONUTF8"]="1";
            foreach (string k in new[] {"HER_STATION_URL","HER_STATION_TOKEN","HER_STATION_OPERATOR_TOKEN","HER_LIVE_TOKEN"})
                start.Environment.Remove(k);
            if (profile!="air")
            {
                start.Environment.Remove("HER_AIR_ARMED");
                start.Environment.Remove("HER_BILI_ROOM_FILE");
            }
            if (!obs) start.Environment.Remove("HER_OBS_PASSWORD");
            if (!events) start.Environment.Remove("HER_OPENBLIVE_TOKEN");
            void Add(params string[] items) { foreach (var arg in items) start.ArgumentList.Add(arg); }
            Add("-u","renderer/stage/studio.py","--supervised","--attention","attention.json","--out",Output);
            if (profile == "demo")
            {
                start.Environment.Remove("BLUE_SSH");
                Add("--demo","demo");
            }
            else
            {
                Add("--model","--autoplan","--seconds","300","--calls","36");
                if (profile=="air") Add("--public-live");
                if (preview) Add("--preview");
                if (events) Add("--events", Environment.ProcessPath!);
            }
            if (monitor) Add("--monitor");
            if (obs) Add("--obs", Environment.ProcessPath!);
            process = Process.Start(start) ?? throw new IOException();
            windows?.Started();
        }
        catch (Exception error)
        {
            Console.Error.WriteLine("工作站无法启动 " + error.GetType().Name);
            Change("failed");
        }
    }

    private void Write(string line)
    {
        if (process is null || process.HasExited) return;
        try { process.StandardInput.WriteLine(line); process.StandardInput.Flush(); }
        catch (IOException) { }
    }

    private void Stop(string reason)
    {
        if (stopping || process is null || process.HasExited) return;
        stopping = true;
        ending.Restart();
        requestedStop = reason;
        Write("/stop");
    }

    private void Finish()
    {
        if (process == null) return;
        if (!process.HasExited)
        {
            if (!stopping || ending.Elapsed < TimeSpan.FromSeconds(35)) return;
            process.Kill(true);
            process.WaitForExit();
        }
        var exit = process.ExitCode;
        process.Dispose();
        process = null;
        if (requestedStop != null) { Change(requestedStop); return; }
        if (exit != 0) { Change("failed"); return; }
        var path = Path.Combine(Output, "report.json");
        try
        {
            if (!File.Exists(path))
            {
                string reason = JsonDocument.Parse(File.ReadAllBytes(Path.Combine(Output,"decision.json")))
                    .RootElement.GetProperty("reason").GetString() ?? "";
                Change(reason switch
                {
                    "stage_busy"=>"busy", "declined"=>"declined", "outside_window"=>"expired",
                    "cancelled"=>"cancelled", _=>"failed"
                });
                return;
            }
            using var data = JsonDocument.Parse(File.ReadAllBytes(path));
            using var recap = JsonDocument.Parse(File.ReadAllBytes(Path.Combine(Output,"recap.json")));
            var row = data.RootElement;
            var count = row.GetProperty("events");
            var brief = recap.RootElement;
            if (row.GetProperty("public_broadcast").GetBoolean() != (profile=="air") || row.GetProperty("memory_written").GetBoolean()
                || brief.GetProperty("public_live").GetBoolean() != (profile=="air") || brief.GetProperty("write_public_memory").GetBoolean()
                || !brief.GetProperty("completed").GetBoolean() || row.GetProperty("fixture").GetBoolean() != (profile=="demo")
                || (!obs && new FileInfo(Path.Combine(Output,"full.mp4")).Length < 4096))
            {
                Change("stopped");
                return;
            }
            Change("done",new StationBrief(row.GetProperty("frames").GetInt32(),brief.GetProperty("played").GetInt32(),
                count.GetProperty("enter").GetInt32(),count.TryGetProperty("won",out var n)?n.GetInt32():0,
                brief.GetProperty("calls").GetInt32(),profile=="air",obs?"obs":"file",true));
        }
        catch (Exception) { Change("failed"); }
    }

    private void Local()
    {
        while (keys.Reader.TryRead(out var line))
        {
            if (line == "/quit") { armed = false; Stop("stopped"); quit = true; continue; }
            if (line == "/stop") { Stop("stopped"); continue; }
            if (stopping || process == null) continue;
            if (line == "/takeover")
            {
                armed = false;
                manual = true;
                Change("manual");
            }
            if (line.Length <= 256) Write(line);
        }
        if(windows!=null && process!=null && !manual && !stopping && Environment.TickCount64>=nextCheck)
        {
            nextCheck=Environment.TickCount64+250;
            if(owner.ShouldNotify(true,false,windows.Returned())) Write("/owner-back");
        }
        Finish();
        if (!manual && StationProtocol.MustStop(state.State, contact.Elapsed))
            Stop("stopped");
    }

    private bool quit;
    public async Task Run(CancellationToken ct)
    {
        _ = Task.Run(async () =>
        {
            while (await Console.In.ReadLineAsync() is string line)
                await keys.Writer.WriteAsync(line.Trim());
        });
        if(OperatingSystem.IsWindows() && profile!="demo" && armed)
            windows=new WindowsPresence(profile=="air",obs,line=>keys.Writer.TryWrite(line));
        Console.WriteLine($"STATION waiting ({profile})");
        bool online = false;
        int failures = 0;
        try
        {
            while (!ct.IsCancellationRequested && !quit)
            {
                Local();
                if (quit) break;
                if(windows!=null && state.State=="idle") state=state with { Availability=windows.Read() };
                var sent = state;
                var watch = Stopwatch.StartNew();
                var poll = station.Poll(sent, ct);
                while (!poll.IsCompleted)
                {
                    await Task.WhenAny(poll, Task.Delay(40, ct));
                    Local();
                    if (ct.IsCancellationRequested) break;
                }
                StationReply? reply = null;
                try
                {
                    reply = await poll;
                }
                catch (Exception ex) when (ex is System.Net.WebSockets.WebSocketException
                    or OperationCanceledException or IOException or JsonException or InvalidDataException)
                {
                    station.Disconnect();
                    if (ct.IsCancellationRequested) break;
                    if (online || failures == 0) Console.WriteLine($"STATION disconnected ({ex.GetType().Name})");
                    online = false;
                    failures = Math.Min(failures + 1, 4);
                }
                // Local state errors must stop the child. Only transport errors are retriable.
                if (reply != null)
                {
                    Local();
                    if (quit) break;
                    if (reply.Action != "occupied")
                    {
                        if (!online) Console.WriteLine("STATION online");
                        online = true;
                        failures = 0;
                        contact.Restart();
                    }
                    else if (online)
                    {
                        online = false;
                        Console.WriteLine("STATION occupied");
                    }
                    if (state == sent)
                    {
                        switch (reply.Action)
                        {
                            case "begin": Start(reply,watch.Elapsed); break;
                            case "cancel" when !manual: Stop("cancelled"); break;
                            case "discard" when process != null:
                                if (!manual) Stop("stopped");
                                break;
                            case "discard":
                            case "ack":
                                File.Delete(pending);
                                state = Idle();
                                Console.WriteLine("STATION " + reply.Action);
                                if (!armed) return;
                                break;
                        }
                    }
                }
                var until = TimeSpan.FromMilliseconds(failures > 0 ? 250*(1<<failures) : 500);
                var delay = Stopwatch.StartNew();
                while (delay.Elapsed < until && !quit && !ct.IsCancellationRequested)
                {
                    Local();
                    await Task.Delay(40);
                }
            }
        }
        finally
        {
            Stop("stopped");
            while (process != null) { Finish(); await Task.Delay(60); }
        }
    }

    public void Dispose()
    {
        windows?.Dispose();
        station.Dispose();
        lease.Dispose();
    }
}
