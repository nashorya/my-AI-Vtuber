using System.Diagnostics;
using System.Text.Json;
using AIVTuber.Core.LiveStream;
using SkiaSharp;

internal static class Film
{
    public const int Fps=24, Samples=24000/Fps;
    public static async Task Render(string folder, string assets, CancellationToken ct)
    {
        var cues=JsonSerializer.Deserialize<List<StageCue>>(await File.ReadAllTextAsync(Path.Combine(folder,"show.json"),ct))!;
        var pcm=new List<byte>();
        var cuts=new List<(int Begin,int End,int Voice,int Length)>();
        for(int i=0;i<cues.Count;i++)
        {
            var audio=await File.ReadAllBytesAsync(Path.Combine(folder,$"{i:00}.pcm"),ct);
            if(audio.Length is <=0 or >1440000 || audio.Length%2!=0) throw new InvalidDataException("语音长度无效");
            int begin=pcm.Count/(Samples*2);
            int voice=begin+(i==0?15:4);
            pcm.AddRange(new byte[(voice-begin)*Samples*2]);
            pcm.AddRange(audio);
            int end=(pcm.Count+Samples*2-1)/(Samples*2)+(i==cues.Count-1 ? 30 : cues[i].Strokes==10 && !cues[i].Reveal ? 40 : 10);
            pcm.AddRange(new byte[end*Samples*2-pcm.Count]);
            cuts.Add((begin,end,voice,audio.Length/2));
        }
        string sound=Path.Combine(folder,"voice.s16le");
        await File.WriteAllBytesAsync(sound,pcm.ToArray(),ct);
        var psi = new ProcessStartInfo("ffmpeg") {UseShellExecute=false,RedirectStandardInput=true};
        foreach (string key in new[] {"HER_OBS_PASSWORD","HER_OPENBLIVE_TOKEN","HER_LIVE_TOKEN"})
            psi.Environment.Remove(key);
        string temp=Path.Combine(folder,"master.partial.mp4");
        foreach(string arg in new[]{"-v","error","-nostdin","-y","-f","rawvideo","-pixel_format","bgra","-video_size","1280x720",
            "-framerate",Fps.ToString(),"-i","pipe:0","-f","s16le","-ar","24000","-ac","1","-i",sound,
            "-c:v","libx264","-pix_fmt","yuv420p","-threads","3","-preset","veryfast","-crf","16",
            "-af","volume=-4dB,aresample=48000","-c:a","aac","-b:a","160k","-movflags","+faststart",temp}) psi.ArgumentList.Add(arg);
        using var board=new Board(assets);
        using var ff=Process.Start(psi) ?? throw new InvalidOperationException("需要 FFmpeg");
        try
        {
            var raw=new byte[1280*720*4];
            var output=ff.StandardInput.BaseStream;
            for(int i=0;i<cues.Count;i++)
            {
                var (begin,end,voice,length)=cuts[i];
                Console.WriteLine($"绘制 {i+1}/{cues.Count}   {(double)begin/Fps:F1}s");
                for(int n=begin;n<end;n++)
                {
                    ct.ThrowIfCancellationRequested();
                    double sum=0;
                    for(int j=n*Samples*2;j<(n+1)*Samples*2;j+=8)
                    {
                        double v=(short)(pcm[j]|pcm[j+1]<<8)/32768.0;
                        sum+=v*v;
                    }
                    int start=i>0 && cues[i].Round==cues[i-1].Round ? cues[i-1].Strokes:0;
                    board.Draw(cues[i],n,Math.Clamp((float)(n-voice)*Samples/length,0,1),
                        (float)(n-begin)/Fps,start,(float)Math.Sqrt(sum/(Samples/4)),raw);
                    await output.WriteAsync(raw,ct);
                }
            }
            output.Close();
            await ff.WaitForExitAsync(ct);
            if(ff.ExitCode!=0) throw new IOException("合成失败");
            File.Move(temp,Path.Combine(folder,"master.mp4"),true);
        }
        finally { if (!ff.HasExited) ff.Kill(true); }
    }
}

internal sealed class Board : IDisposable
{
    private readonly SKBitmap image=new(1280,720,SKColorType.Bgra8888,SKAlphaType.Premul);
    private readonly SKCanvas g;
    private readonly SKPaint p=new(){IsAntialias=true,StrokeCap=SKStrokeCap.Round,StrokeJoin=SKStrokeJoin.Round};
    private readonly SKTypeface face;
    private readonly Dictionary<int,SKFont> fonts=new();
    private readonly SKImage[] heads;
    private readonly SKImage body;
    private readonly SKShader sky;
    private static readonly SKColor Ink=C("132840"), Foam=C("9BF6E0"), Cream=C("FFFAE9"), Sun=C("FFCE62"), Coral=C("F5816B"), Teal=C("167870");
    private static SKColor C(string rgb)=>SKColor.Parse("#"+rgb);
    private static float Sin(float x)=>MathF.Sin(x);
    public Board(string assets)
    {
        g=new SKCanvas(image);
        string? file=Environment.GetEnvironmentVariable("HER_STAGE_FONT");
        face=(!string.IsNullOrEmpty(file)? SKTypeface.FromFile(file, int.TryParse(Environment.GetEnvironmentVariable("HER_STAGE_FONT_INDEX"),out int index)?index:0)
            : SKFontManager.Default.MatchCharacter('双')) ?? throw new IOException("需要中文字体");
        sky=SKShader.CreateLinearGradient(new(0,0),new(1280,720),new[]{C("102347"),C("183F67"),C("296F88")},null,SKShaderTileMode.Clamp);
        string layers=Path.Combine(assets,"layered");
        body=SKImage.FromEncodedData(Path.Combine(layers,"body.png"));
        heads=Enumerable.Range(0,12).Select(n=>SKImage.FromEncodedData(Path.Combine(layers,"head",$"gen_{n:00}.png"))).ToArray();
        if(body==null || heads.Any(h=>h==null)) throw new IOException("缺少形象图层");
    }

    private void Color(SKColor color,float width=0)
    {
        p.Color=color; p.Style=width>0?SKPaintStyle.Stroke:SKPaintStyle.Fill;p.StrokeWidth=width;
    }
    private void Box(float x,float y,float w,float h,float r,SKColor color,float stroke=0)
    { Color(color,stroke);g.DrawRoundRect(SKRect.Create(x,y,w,h),r,r,p); }
    private void Dot(float x,float y,float r,SKColor color)
    { Color(color);g.DrawCircle(x,y,r,p); }
    private void Label(string s,float x,float y,int px,SKColor color,bool center=false)
    {
        if(!fonts.TryGetValue(px,out var f)) fonts[px]=f=new SKFont(face,px){Subpixel=true,Embolden=true};
        Color(color);
        g.DrawText(s,x,y,center ? SKTextAlign.Center : SKTextAlign.Left,f,p);
    }
    private void Star(float x,float y,float r,SKColor color)
    {
        using var path=new SKPath();
        path.MoveTo(x,y-r);
        path.QuadTo(x,y,x+r*.78f,y);path.QuadTo(x,y,x,y+r);
        path.QuadTo(x,y,x-r*.78f,y);path.QuadTo(x,y,x,y-r);
        Color(color);g.DrawPath(path,p);
    }
    private void Background(float t)
    {
        p.Shader=sky;p.Style=SKPaintStyle.Fill;p.Color=SKColors.White;g.DrawRect(0,0,1280,720,p);p.Shader=null;
        for(int j=0;j<92;j++)
        {
            float x=(j*331%1280), y=(j*j*137%550)+25;
            Star(x,y,(j%4+1)*(1+.45f*Sin(j+t*2)),Cream.WithAlpha(145));
        }
        for(int k=0;k<3;k++)
        {
            using var sea=new SKPath();sea.MoveTo(0,720);
            for(int x=0;x<=1290;x+=6)
                sea.LineTo(x,495+k*58+17*Sin(.009f*x+1.2f*t+k)+9*Sin(.027f*x-.7f*t));
            sea.LineTo(1280,720);sea.Close();
            Color(new[]{C("327E95"),C("2D697F"),C("195168")}[k]);g.DrawPath(sea,p);
        }
        for(int j=0;j<9;j++)
        {
            float x=862+j*111%390, y=602-(t*27+61*j)%482;
            Color(Foam.WithAlpha(112),2);g.DrawCircle(x+Sin(t+j)*10,y,5+j%4*3,p);
        }
    }
    private void Avatar(float t,float local,float energy,string emotion)
    {
        Color(Ink.WithAlpha(102));g.DrawOval(1035,581,131,14,p);
        g.Save();
        g.Translate(1035,583+3*Sin(t*3.6f)-Math.Min(energy*10,5));
        g.Scale(.42f,.42f+.003f*Sin(t*3));
        g.Translate(-627,-1180);
        var sampling=new SKSamplingOptions(SKFilterMode.Linear,SKMipmapMode.None);
        g.DrawImage(body,0,0,sampling);
        int sprite=(t%3.87f<.115f) ? 3 : local is >.18f and <.76f
            ? emotion switch {"happy"=>4,"shy"=>5,"angry"=>6,"surprised"=>8,"upset"=>7,"sad"=>9,_=>0}
            : energy>.21f ? 2:energy>.033f?1:0;
        g.RotateDegrees(3.3f*Sin(1.7f*t)+1.4f*Sin(.7f*t),627,500);
        g.DrawImage(heads[sprite],0,0,sampling);
        g.Restore();
    }

    private static readonly Dictionary<string,string[]> Art=new()
    {
        ["cat"]=[
            "M-118 -52 C-118 -162 115 -157 118 -48 C131 71 -116 78 -118 -52 Z",
            "M-113 -76 Q-118 -117 -105 -161 L-43 -123",
            "M43 -123 L104 -164 Q119 -114 111 -79",
            "M-64 -56 Q-49 -77 -34 -56","M32 -56 Q49 -77 64 -56",
            "M-9 -37 L9 -37 L0 -29 L-9 -37 M0 -29 Q-9 -8 -25 -22 M0 -29 Q11 -8 25 -22",
            "M-80 -36 L-146 -47 M-81 -22 L-148 -11 M80 -36 L146 -47 M81 -22 L148 -11",
            "M-55 31 Q-106 101 -76 142 Q0 158 76 142 Q106 101 55 31",
            "M-38 87 L-43 141 M0 112 L0 146 M38 87 L43 141",
            "M85 126 C211 172 235 -7 166 31 C135 54 192 68 157 95 Q132 121 86 102"],
        ["whale"]=[
            "M-201 28 C-197 -139 2 -144 87 -18 Q129 36 165 4",
            "M165 4 C139 140 -187 168 -201 28",
            "M165 2 Q84 -36 125 -99 Q169 -89 176 -49",
            "M176 -49 Q210 -104 256 -78 Q251 -8 165 2",
            "M-65 -115 Q-104 -188 -142 -134 M-65 -119 L-63 -158",
            "M-50 -119 Q-19 -194 16 -139",
            "M-122 -5 C-122 -24 -101 -24 -101 -5 C-101 13 -122 13 -122 -5 Z",
            "M-198 37 Q-151 73 -106 45",
            "M-40 31 Q-29 102 55 70 Q-2 58 -2 30",
            "M-191 157 Q-168 139 -144 156 T-96 156 T-48 156 M73 130 Q99 106 125 129 T177 129"],
        ["rabbit"]=[
            "M-115 -5 Q-112 -116 0 -112 Q112 -116 115 -5",
            "M115 -5 C108 93 -108 93 -115 -5",
            "M-73 -94 C-173 -231 -44 -244 -25 -110",
            "M25 -110 C44 -244 173 -231 73 -94",
            "M-51 -121 L-72 -166","M51 -121 L72 -166",
            "M-51 -28 L-51 -16 M51 -28 L51 -16",
            "M-9 0 L9 0 L0 9 Z M0 9 Q-9 27 -22 13 M0 9 Q9 27 22 13",
            "M-47 58 Q-123 151 0 141 Q123 151 47 58",
            "M-35 100 Q-80 132 -34 146 M35 100 Q80 132 34 146"]
    };

    private void Sketch(string subject,float count,bool reveal,float t)
    {
        var strokes=Art[subject];
        g.Save();
        g.Translate(0,subject=="rabbit"?22:0);
        if(reveal && count>=10)
        {
            foreach(int i in subject=="cat"?new[]{0,1,2,7,9}:subject=="rabbit"?new[]{0,1,2,3,8}:new[]{0,1,2,3})
            {
                using var fill=SKPath.ParseSvgPathData(strokes[i]);
                Color(subject=="cat"?C("243451"):subject=="rabbit"?C("FFD1BC"):C("7EDFD9"));
                g.DrawPath(fill,p);
            }
        }
        for(int idx=0;idx<Math.Ceiling(count);idx++)
        {
            bool light=reveal && count>=10 && subject=="cat" && idx is 3 or 4 or 5 or 8;
            Color(light ? Sun : subject=="whale" && idx is 4 or 5 or 9 ? Teal : Ink,idx is 3 or 4?10:8);
            using var full=SKPath.ParseSvgPathData(strokes[idx]);
            if(count-idx>=1) { g.DrawPath(full,p); continue; }
            using var meter=new SKPathMeasure(full);
            float length=0;
            do { length+=meter.Length; } while(meter.NextContour());
            meter.SetPath(full,false);
            float remaining=length*(count-idx);using var part=new SKPath();
            do
            {
                float next=Math.Min(remaining,meter.Length);
                meter.GetSegment(0,next,part,true);
                remaining-=next;
                if (remaining<=0)
                {
                    g.DrawPath(part,p);
                    var pos=meter.GetPosition(next);
                    g.Save();g.Translate(pos.X,pos.Y);g.RotateDegrees(37+Sin(9*t)*6);
                    Box(-8,-69,16,60,3,Sun);Box(-8,-73,16,12,4,Coral);
                    using var nib=SKPath.ParseSvgPathData("M-8 -10 L0 1 L8 -10 Z");
                    Color(Ink);g.DrawPath(nib,p);g.Restore();
                    break;
                }
            }while(meter.NextContour());
        }
        if(reveal && count>=10)
        {
            foreach(int side in new[]{-1,1})
            {
                if(subject!="whale") { Color(Coral);g.DrawOval(side*65,subject=="cat"?-23:4,10,6,p); }
                Star(side*227,-96+Sin(4*t)*5,20,Sun);Star(side*194,98,13,Coral);
            }
        }
        g.Restore();
    }

    public static float Progress(int start,int strokes,float q)=>start+(strokes-start)*Math.Clamp((q-.04f)/.75f,0,1);
    public void Draw(StageCue cue,int n,float q,float local,int start,float energy,byte[] raw,Overlay? live=null,bool externalAvatar=false)
    {
        float t=n/(float)Film.Fps;
        Background(t);
        Dot(72,55,24,Sun);Star(72,55,16,Ink);Label("小双的十笔画室",113,69,33,Cream);
        Label("AI 主播  ·  AI 生成内容",905,63,20,Foam);
        if(live!=null)
        {
            Box(604,33,185,41,20,Ink);
            Dot(627,54,6,Sin(t*5)>0?Coral:Sun);
            Label($"实时  {live.Clock/60:00}:{live.Clock%60:00}",649,62,21,Cream);
        }
        Box(1124,33,119,41,20,Ink);Dot(1144,53,5,Coral);Label("本地彩排",1156,60,17,Cream);
        Box(53,118,752,472,28,Ink.WithAlpha(130));
        Box(49,107,752,472,28,Cream);
        for(int x=74;x<789;x+=24)for(int y=130;y<560;y+=24) Dot(x,y,1.1f,C("D0DED7"));
        g.Save();g.RotateDegrees(-9,125,111);Box(82,96,97,26,3,Foam.WithAlpha(217));g.Restore();
        g.Save();g.RotateDegrees(8,711,111);Box(653,96,104,26,3,Sun.WithAlpha(222));g.Restore();
        float step=live?.Freeze ?? Progress(start,cue.Strokes,q);
        if(cue.Phase=="intro")
        {
            Label("你  ·  画  ·  我  ·  猜",425,227,28,Teal,true);
            Label("十笔画室",425,355,99,Ink,true);
            Box(272,389,305,7,4,Sun);
            Label("每题十笔    边画边猜",425,471,30,Ink,true);
            for(int i=0;i<10;i++) Dot(264+36*i,518,8,i<q*10?Teal:Sun);
            Star(150,258,30,Coral);Star(688,378,23,Teal);
        }
        else if(cue.Phase=="outro")
        {
            Label("下次见，画友们！",425,178,41,Ink,true);
            g.Save();g.Translate(412,402+Sin(t*2)*8);g.Scale(.86f);Sketch(cue.Subject,10,true,t);g.Restore();
            g.Save();g.Translate(401,267+Sin(t*2)*8);g.Scale(.38f);Sketch("cat",10,true,t);g.Restore();
        }
        else
        {
            Box(79,143,117,40,20,Ink);Label($"第 {cue.Round} 题",137,171,22,Cream,true);
            for(int j=0;j<10;j++)Box(487+j*22,155,15,12,5,j<Math.Floor(step)?Teal:C("D3DFDC"));
            Label($"{(int)step}/10",736,170,19,Ink,true);
            g.Save();g.Translate(419,348);g.Scale(.97f);Sketch(cue.Subject,step,cue.Reveal,t);g.Restore();
            if(cue.Reveal && !(live is {Age:<9} && live.Text.Length>0))
            {
                string answer=cue.Subject switch{"cat"=>"黑猫","rabbit"=>"兔子",_=>"鲸鱼"};
                Box(302,509,246,49,24,Sun);Label("答案  ·  "+answer,425,543,26,Ink,true);
                if(live==null && !string.IsNullOrEmpty(cue.Guess))
                {
                    Box(76,442,208,43,21,Teal);Label("模拟弹幕  ·  "+answer+"！",180,471,19,Cream,true);
                }
            }
            else if(live==null || live.Age>=9 || live.Text.Length==0) Label("你猜到了吗？",425,544,21,Teal,true);
        }
        if(live!=null && cue.Phase is "draw" or "reveal" or "reply")
        {
            float pop=Math.Clamp(live.Age*3,0,1);
            float y=cue.Subject=="rabbit"?385:cue.Subject=="whale"?312:381;
            g.Save();g.Translate(440,y);g.RotateDegrees(7*Sin(2*t));g.Scale(pop);
            if(live.Ornament=="bow")
            {
                using var bow=SKPath.ParseSvgPathData("M0 0 Q-61 -47 -46 1 Q-61 47 0 0 Q60 47 46 1 Q60 -47 0 0Z");
                Color(C("E44460"));g.DrawPath(bow,p);Color(Ink,4);g.DrawPath(bow,p);Dot(0,0,11,Sun);
            }
            g.Restore();
            if(live.Ornament=="star")
            {
                for(int i=0;i<3;i++) Star(570+i*32,235+15*Sin(t*3+i),pop*(i==1?33:19),i==1?Sun:Coral);
            }
        }
        if(!externalAvatar) Avatar(t,local,energy,cue.Emotion);
        if(live is {Age:<9} && live.Text.Length>0)
        {
            var message=live.Text.Length>21?live.Text[..20]+"…":live.Text;
            float x=71-14*Math.Max(0,1-5*live.Age);
            float w=Math.Min(664,Math.Max(292,205+message.Length*22));
            Box(x,493,w,67,16,Ink);
            Label(message,x+16,536,22,Cream);
            Box(x+w-156,506,142,41,19,Foam);
            Label(live.Action,x+w-85,534,18,Ink,true);
        }
        Box(49,610,1190,82,27,Ink);Box(70,628,143,47,22,Sun);Label("小双",111,660,24,Ink,true);
        for(int j=0;j<6;j++)
        {
            float h=5+Math.Min(25,55*energy)*(.6f+.4f*Sin(j*2+43*t));
            Box(151+7*j,652-h/2,4,h,2,Ink);
        }
        var parts=Captions(cue.Text);
        int total=0;string caption=parts[^1];
        foreach(string s in parts){total+=s.Length;if(q*cue.Text.Length<total){caption=s;break;}}
        Label(caption,714,663,Math.Min(32,964/Math.Max(1,caption.Length)),Cream,true);
        g.Flush();
        System.Runtime.InteropServices.Marshal.Copy(image.GetPixels(),raw,0,raw.Length);
    }
    private static List<string> Captions(string text)
    {
        List<string> parts=[];
        int from=0;
        for(int j=0;j<text.Length;j++)
        {
            if(j-from>=26 || j-from>=10 && "、，。！？；".Contains(text[j]) && text.Length-j>6)
            {parts.Add(text[from..(j+1)]);from=j+1;}
        }
        if (from<text.Length) parts.Add(text[from..]);
        return parts;
    }
    public void Dispose()
    {
        foreach(var h in heads)h.Dispose();
        foreach(var f in fonts.Values) f.Dispose();
        body.Dispose();sky.Dispose();face.Dispose();p.Dispose();g.Dispose();image.Dispose();
    }
}
