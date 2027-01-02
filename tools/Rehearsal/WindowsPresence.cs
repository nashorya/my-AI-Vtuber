using AIVTuber.Core.LiveStream;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;

internal sealed partial class ObsRecorder
{
    public async Task<bool> ProbeFree(CancellationToken ct)
    {
        var stream = await Call(Request.GetStreamStatus,null,ct);
        if(stream.GetProperty("outputActive").GetBoolean() ||
           stream.GetProperty("outputReconnecting").GetBoolean()) return false;
        return !(await Call(Request.GetRecordStatus,null,ct)).GetProperty("outputActive").GetBoolean();
    }
}

internal sealed class WindowsPresence : IDisposable
{
    [StructLayout(LayoutKind.Sequential)] struct Input { public uint Size,Tick; }
    [StructLayout(LayoutKind.Sequential)] struct Rect { public int L,T,R,B; }
    [StructLayout(LayoutKind.Sequential)] struct Monitor { public uint Size; public Rect Screen,Work; public uint Flags; }
    [DllImport("user32.dll")] static extern bool GetLastInputInfo(ref Input input);
    [DllImport("user32.dll")] static extern nint GetForegroundWindow();
    [DllImport("user32.dll")] static extern nint GetShellWindow();
    [DllImport("user32.dll")] static extern bool GetWindowRect(nint h,out Rect rect);
    [DllImport("user32.dll")] static extern nint MonitorFromWindow(nint h,uint flags);
    [DllImport("user32.dll")] static extern bool GetMonitorInfoW(nint monitor,ref Monitor info);
    [DllImport("user32.dll")] static extern int GetClassNameW(nint h,[Out,MarshalAs(UnmanagedType.LPWStr)]StringBuilder name,int size);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(nint window,out uint pid);
    [DllImport("shell32.dll")] static extern int SHQueryUserNotificationState(out int state);

    private readonly CancellationTokenSource life=new();
    private readonly StationTray tray;
    private readonly StationLimits limits;
    private readonly Task worker;
    private readonly bool obs;
    private readonly HashSet<string> games;
    private sealed record Readings(long At,bool Obs,int? Cpu,int? Gpu,int? Vram);
    private volatile Readings sample=new(0,false,null,null,null);
    private volatile bool active;
    private string lastReason="";
    private static string Env(string name)=>Environment.GetEnvironmentVariable(name)??"";
    [System.Runtime.Versioning.SupportedOSPlatform("windows")]
    public WindowsPresence(bool air,bool obs,Action<string> command)
    {
        this.obs=obs;
        limits=StationLimits.Load(Env);
        games=Env("HER_STAGE_GAMES").Split(';',StringSplitOptions.RemoveEmptyEntries|StringSplitOptions.TrimEntries)
            .Select(x=>Path.GetFileNameWithoutExtension(x)).ToHashSet(StringComparer.OrdinalIgnoreCase);
        tray=new StationTray(air,command);
        worker=Task.Run(Watch);
    }

    public static int? IdleSeconds()
    {
        var input=new Input{Size=(uint)Marshal.SizeOf<Input>()};
        return GetLastInputInfo(ref input) ? (int)(unchecked((uint)Environment.TickCount-input.Tick)/1000) : null;
    }

    public bool Returned() => IdleSeconds() is int n && n<Math.Min(5,limits.IdleSeconds);
    private string Foreground()
    {
        nint window=GetForegroundWindow();
        if(window==0) return "unknown";
        if(window==GetShellWindow()) return "clear";
        var cls=new StringBuilder(128);
        GetClassNameW(window,cls,cls.Capacity);
        if(cls.ToString() is "WorkerW" or "Progman" or "Shell_TrayWnd" or "Shell_SecondaryTrayWnd") return "clear";
        if(SHQueryUserNotificationState(out int state)==0)
        {
            if(state==3) return "game"; // QUNS_RUNNING_D3D_FULL_SCREEN
            if(state is 2 or 4) return "fullscreen";
        }
        GetWindowThreadProcessId(window,out var pid);
        try
        {
            using var proc=Process.GetProcessById((int)pid);
            if(games.Contains(proc.ProcessName)) return "game";
            var file=proc.MainModule?.FileName;
            if(file!=null && file.Contains(@"\steamapps\common\",StringComparison.OrdinalIgnoreCase) &&
               !proc.ProcessName.Equals("VTube Studio",StringComparison.OrdinalIgnoreCase))
                return "game";
        }
        catch(Exception error) when(error is ArgumentException or InvalidOperationException or System.ComponentModel.Win32Exception) { }
        var m=new Monitor{Size=(uint)Marshal.SizeOf<Monitor>()};
        if(!GetMonitorInfoW(MonitorFromWindow(window,2),ref m) || !GetWindowRect(window,out var rect)) return "unknown";
        var s=m.Screen;
        return rect.L<=s.L && rect.T<=s.T && rect.R>=s.R && rect.B>=s.B ? "fullscreen" : "clear";
    }

    public void Started()
    {
        active=true;
        tray.Status("主持中");
    }
    public StationAvailability Read()
    {
        var data=sample;
        var status=limits.Assess(tray.Enabled,IdleSeconds(),Foreground(),data.Obs,
            data.Cpu,data.Gpu,data.Vram,data.At!=0 && Environment.TickCount64-data.At<6000);
        if(lastReason!=status.Reason)
        {
            lastReason=status.Reason;
            string text=status.Reason switch
            {
                "ready"=>"空闲", "input"=>"正在使用电脑", "game"=>"游戏中", "fullscreen"=>"全屏中",
                "obs"=>"OBS 未连接或忙", "cpu"=>"CPU 忙","gpu"=>"GPU 忙","vram"=>"显存紧张",
                "disabled"=>"已暂停新场次",_=>"状态未确认"
            };
            tray.Status(text);
            Console.WriteLine($"STATION Windows {text}");
        }
        return status;
    }

    private async Task Watch()
    {
        var token=life.Token;
        ObsRecorder? probe=null;
        try
        {
            using var usage=new WindowsUsage();
            while(!token.IsCancellationRequested && !active)
            {
                var (cpu,gpu,vram)=usage.Sample();
                bool free=!obs;
                if(obs)
                {
                    try
                    {
                        using var deadline=CancellationTokenSource.CreateLinkedTokenSource(token);
                        deadline.CancelAfter(1800);
                        if(probe==null)
                        {
                            probe=new ObsRecorder();
                            int port=int.TryParse(Env("HER_OBS_PORT"),out int n)?n:4455;
                            await probe.Connect(port,Env("HER_OBS_PASSWORD"),deadline.Token);
                        }
                        free=await probe.ProbeFree(deadline.Token);
                    }
                    catch(Exception ex) when(ex is not OutOfMemoryException)
                    {
                        probe?.Dispose();
                        probe=null;
                    }
                }
                sample=new(Environment.TickCount64,free,cpu,gpu,vram);
                await Task.Delay(1500,token);
            }
        }
        catch(OperationCanceledException) when(token.IsCancellationRequested){}
        catch(Exception e) { Console.Error.WriteLine($"STATION Windows 状态不可用 {e.GetType().Name}"); }
        finally { probe?.Dispose(); }
    }
    public void Dispose()
    {
        life.Cancel();
        worker.Wait(2500);
        tray.Dispose();
        life.Dispose();
    }
}
