using System.Diagnostics;
using AIVTuber.Core.LiveStream;
internal record Overlay(string Text,string Action,string Ornament,float Age,int Clock,float? Freeze=null);
internal sealed class LiveCanvas(string assets, BlueStage? blue): IDisposable
{
    private readonly Board board=new(assets);
    // OBS buffers the MPEG-TS program separately from the transparent avatar.
    // Delay only the avatar, never SSH acknowledgments or the live drawing clock.
    private readonly Queue<(StageCue? Start,float Rms,bool End)> tracking=new();
    private readonly int delay=blue==null?0:TrackingDelay();
    private static int TrackingDelay()
    {
        string? raw=Environment.GetEnvironmentVariable("HER_VTS_DELAY_MS");
        if(raw==null)return Film.Fps;
        if(!int.TryParse(raw,out int ms) || ms is <0 or >1800)
            throw new ArgumentException("HER_VTS_DELAY_MS 取值 0 到 1800");
        return (int)Math.Round(ms*Film.Fps/1000.0);
    }
    private readonly object gate=new();
    private readonly byte[] buffer=new byte[1440000];
    private int written,read,baseStroke,first=-1;
    private bool ended;
    private float? frozen;
    private float painted;
    private StageCue cue=new("waiting","十笔之内，猜猜我画的是什么？","happy","intro",0,"",0,false,"");
    private TaskCompletionSource? playing;
    private string text="",action="",ornament="";
    private long updated=-30000;
    public readonly Stopwatch Clock=new();
    public void Dispose()=>board.Dispose();
    public void Notice(string comment,string response,string decoration,int round)
    {
        lock(gate)
        {
            if(round!=cue.Round)return;
            if(response=="猜中了！")frozen=painted;
            text=comment;action=response;ornament=decoration;
            updated=Clock.ElapsedMilliseconds;
        }
    }
    public Task Start(StageCue next)
    {
        lock(gate)
        {
            if(playing!=null)throw new InvalidDataException("重复口播");
            baseStroke=next.Round==cue.Round ? cue.Strokes : 0;
            if(next.Round!=cue.Round || next.Reveal){frozen=null;painted=0;}
            if(next.Round!=cue.Round){text=action=ornament="";updated=-30000;}
            cue=next;
            first=-1;
            written=read=0;
            ended=false;
            playing=new(TaskCreationOptions.RunContinuationsAsynchronously);
            return playing.Task;
        }
    }
    public void Feed(byte[] audio)
    {
        lock(gate)
        {
            if(playing==null || ended || written+audio.Length>buffer.Length)throw new InvalidDataException("语音越界");
            audio.CopyTo(buffer,written);
            written+=audio.Length;
        }
    }
    public void End()
    {
        lock(gate)
        {
            if(playing==null || ended || written==0 || written%2!=0)throw new InvalidDataException("声音不完整");
            ended=true;
        }
    }
    public void Frame(int n,byte[] pcm,byte[] pixels)
    {
        float q,local;
        bool speak=false;
        int start;
        StageCue shown;
        Overlay overlay;
        TaskCompletionSource? complete=null;
        lock(gate)
        {
            shown=cue;start=baseStroke;
            if(playing!=null && (first>=0 || written>=8000 || ended))
            {
                if(first<0)
                {
                    first=n;
                    speak=true;
                    Console.WriteLine($"{Clock.Elapsed.TotalSeconds:F3} VOICE {cue.Round} {cue.Phase} {cue.Strokes} {cue.Text}");
                }
                int count=Math.Min(pcm.Length,(written-read)&~1);
                Array.Copy(buffer,read,pcm,0,count);
                read+=count;
                if(read==written && ended){complete=playing;playing=null;}
            }
            float estimate=Math.Max(2f,cue.Text.Length*.28f)*48000;
            q=ended ? read/(float)written : Math.Min(.9f,read/estimate);
            local=first<0?0:(n-first)/(float)Film.Fps;
            if(cue.Id=="waiting")q=(n%72)/72f;
            long ms=Clock.ElapsedMilliseconds;
            painted=frozen ?? Board.Progress(start,shown.Strokes,q);
            overlay=new(text,action,ornament,(ms-updated)/1000f,(int)(ms/1000),frozen);
        }
        double sum=0;
        for(int j=0;j<pcm.Length;j+=4)
        {
            double v=(short)(pcm[j]|pcm[j+1]<<8)/32768.0;
            sum+=v*v;
        }
        float energy=(float)Math.Sqrt(sum/(pcm.Length/4));
        if(blue!=null)
        {
            tracking.Enqueue((speak?shown:null,energy,complete!=null));
            if(tracking.Count>delay)
            {
                var pose=tracking.Dequeue();
                if(pose.Start!=null)blue.Speak(pose.Start);
                blue.Rms(pose.Rms);
                if(pose.End)blue.Rest();
            }
        }
        board.Draw(shown,n,q,local,start,energy,pixels,overlay,blue!=null);
        complete?.TrySetResult();
    }
}
