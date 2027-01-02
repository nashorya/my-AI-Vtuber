namespace AIVTuber.Core.LiveStream;

// The wire protocol deliberately excludes window titles, process names and input events.
public sealed record StationAvailability(
    string Reason, int IdleSeconds, int? Cpu, int? Gpu, int? Vram);

public sealed record StationLimits(int IdleSeconds = 300, int Cpu = 80, int Gpu = 85, int Vram = 90)
{
    public static StationLimits Load(Func<string,string> env)
    {
        int Option(string name,int defaultValue,int max)
        {
            string value=env(name);
            if(string.IsNullOrWhiteSpace(value)) return defaultValue;
            if(!int.TryParse(value,out int n) || n<1 || n>max) throw new ArgumentException($"设置无效 {name}");
            return n;
        }
        return new(Option("HER_STAGE_IDLE_SECONDS",300,86400),Option("HER_STAGE_CPU_LIMIT",80,100),
            Option("HER_STAGE_GPU_LIMIT",85,100),Option("HER_STAGE_VRAM_LIMIT",90,100));
    }

    public StationAvailability Assess(bool enabled, int? idle, string foreground, bool obsFree,
        int? cpu, int? gpu, int? vram, bool fresh)
    {
        string reason = !enabled ? "disabled" :
            !fresh || idle is null || cpu is null ? "unknown" :
            foreground=="game" ? "game" :
            foreground=="fullscreen" ? "fullscreen" :
            foreground!="clear" ? "unknown" :
            idle<IdleSeconds ? "input" :
            !obsFree ? "obs" :
            cpu>=Cpu ? "cpu" : gpu>=Gpu ? "gpu" : vram>=Vram ? "vram" : "ready";
        return new(reason, Math.Clamp((idle??0)/30*30,0,86400),cpu,gpu,vram);
    }
}

public sealed class StationReturn
{
    private bool notified;
    public bool ShouldNotify(bool running, bool manual, bool recentInput)
    {
        if(!running) notified=false;
        if(notified || !running || manual || !recentInput) return false;
        notified=true;
        return true;
    }
}
