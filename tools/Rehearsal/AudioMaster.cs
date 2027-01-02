using System.Buffers.Binary;
using System.Collections.Concurrent;
using System.Diagnostics;

// Local, negotiated protocol. Only this clock advances the PCM cursor.
// The render process is replaceable. A slow renderer cannot queue video or replay audio.
internal sealed class AudioMaster
{
    private const int PixelBytes = 1600 * 900 * 3;
    private const int Block = Film.Samples * 2;
    private sealed record Picture(int Tick, byte[] Bytes);
    private sealed record Clip(int Tick, byte[] Bytes);
    private readonly ConcurrentQueue<byte[]> spare = new();
    private readonly Stopwatch lastFrame = Stopwatch.StartNew();
    private Picture? pending, shown;
    private Clip? playing, scheduled;
    private readonly object audioGate=new();
    private readonly StreamedPcm streamed=new();
    private readonly byte[] chunk=new byte[StreamedPcm.MaxPacketBytes];
    private byte[]? slate;
    private int invalidate, next, late, replaced, missed, longest, frozen, slates, audioBlocks;
    private bool started;

    // StudioInput still advertises PCM_V1. Old clients ignore this extra line.
    public AudioMaster() => Console.WriteLine("STUDIO_PCM_V2");

    private static int Number(Stream source)
    {
        Span<byte> b = stackalloc byte[4];
        source.ReadExactly(b);
        return BinaryPrimitives.ReadInt32LittleEndian(b);
    }

    public void Receive(int command, Stream input)
    {
        switch(command)
        {
            case 4: // Whole mono voice at 24 kHz, or an explicit cut.
                int at=Number(input), length=Number(input);
                if(at<0 || length<0 || length>24000*2*120 || (length&1)!=0)
                    throw new InvalidDataException("语音包格式不正确");
                var bytes=new byte[length];
                input.ReadExactly(bytes);
                lock(audioGate) scheduled=new Clip(at,bytes);
                break;
            case 5: // Timestamped RGB. Only the most recent completed picture is useful.
                int stamp=Number(input);
                if(stamp<0) throw new InvalidDataException("画面时钟无效");
                if(!spare.TryDequeue(out var pixels)) pixels=new byte[PixelBytes];
                input.ReadExactly(pixels);
                var stale=Interlocked.Exchange(ref pending,new Picture(stamp,pixels));
                if(stale!=null)
                {
                    spare.Enqueue(stale.Bytes);
                    Interlocked.Increment(ref replaced);
                }
                break;
            case 6:
                if(slate!=null) throw new InvalidDataException("重复初始化播放时钟");
                var image=new byte[PixelBytes];
                input.ReadExactly(image);
                Volatile.Write(ref slate,image);
                break;
            case 7: // Never extend the lifetime of withdrawn art or an outgoing scene.
                var previous=Interlocked.Exchange(ref pending,null);
                if(previous!=null) spare.Enqueue(previous.Bytes);
                Interlocked.Exchange(ref invalidate,1);
                break;
            case 8: // Begin. An old or repeated id cannot revive a cancelled turn.
                uint begin=VoiceId(input);
                lock(audioGate)
                    if(streamed.Begin(begin,next)) scheduled=playing=null;
                break;
            case 9: // Append. Do not hold the audio gate while waiting for input.
                uint id=VoiceId(input), offset=unchecked((uint)Number(input));
                int n=Number(input);
                if((uint)n>chunk.Length) throw new InvalidDataException("流式语音块过长");
                input.ReadExactly(chunk.AsSpan(0,n));
                lock(audioGate) streamed.Append(id,offset,chunk.AsSpan(0,n),next);
                break;
            case 10: // End is a sample count, never a playback acknowledgement.
                uint end=VoiceId(input), total=unchecked((uint)Number(input));
                lock(audioGate) streamed.End(end,total,next);
                break;
            case 11:
                uint cut=VoiceId(input);
                lock(audioGate) streamed.Cancel(next,cut);
                break;
            default:
                throw new InvalidDataException("播放指令无效");
        }
    }

    private static uint VoiceId(Stream input)
    {
        uint id=unchecked((uint)Number(input));
        return id!=0 ? id : throw new InvalidDataException("语音编号为零");
    }

    private int AudioFrame(byte[] pcm)
    {
        Array.Clear(pcm);
        string? feedback, speech=null;
        int tick;
        lock(audioGate)
        {
            if(scheduled is { } queued && queued.Tick<=next)
            {
                scheduled=null;
                streamed.Cancel(next);
                // If a cue arrived late, preserve the first syllable.
                playing=queued.Bytes.Length==0 ? null : new Clip(next,queued.Bytes);
                if(playing!=null) speech=$"STUDIO_SPEECH {queued.Tick} {next}";
            }
            if(playing!=null)
            {
                int offset=(next-playing.Tick)*Block;
                int count=Math.Min(Block,playing.Bytes.Length-offset);
                Buffer.BlockCopy(playing.Bytes,offset,pcm,0,count);
                audioBlocks++;
                if(offset+count==playing.Bytes.Length) playing=null;
            }
            else if(streamed.Frame(pcm,next)) audioBlocks++;
            feedback=streamed.TakeFeedback();
            // A command arriving while the picture is copied affects the next
            // available block. Never acknowledge it against a committed block.
            tick=next++;
        }
        if(feedback!=null) Console.Write(feedback);
        if(speech!=null) Console.WriteLine(speech);
        return tick;
    }

    public void Frame(byte[] pcm, byte[] rgb)
    {
        var blank=Volatile.Read(ref slate);
        if(blank==null)
        {
            if(lastFrame.Elapsed.TotalSeconds>60) throw new IOException("未能初始化音频时钟");
            Array.Clear(pcm);
            Array.Clear(rgb);
            return;
        }
        if(!started) { started=true; lastFrame.Restart(); }
        int tick=AudioFrame(pcm);
        if(Interlocked.Exchange(ref invalidate,0)!=0 && shown!=null)
        {
            spare.Enqueue(shown.Bytes);
            shown=null;
        }
        var incoming=Interlocked.Exchange(ref pending,null);
        if(incoming!=null && (tick-incoming.Tick>5 || incoming.Tick>tick+3))
        {
            spare.Enqueue(incoming.Bytes);
            incoming=null;
            late++;
        }
        if(incoming!=null)
        {
            if(shown!=null) spare.Enqueue(shown.Bytes);
            shown=incoming;
            lastFrame.Restart();
            frozen=0;
        }
        else
        {
            missed++;
            longest=Math.Max(longest,++frozen);
        }
        if(shown!=null && frozen<=6) shown.Bytes.CopyTo(rgb,0);
        else { blank.CopyTo(rgb,0); slates++; }
        if(lastFrame.Elapsed.TotalSeconds>35)
            throw new IOException("画面恢复超时，已保持过渡画面 35 秒，正在收尾");
        Console.WriteLine($"STUDIO_TICK {tick+1}");
    }

    public void Report()
    {
        string? feedback;
        lock(audioGate)
        {
            streamed.Cancel(next);
            feedback=streamed.TakeFeedback();
        }
        if(feedback!=null) Console.Write(feedback);
        Console.WriteLine($"STUDIO_MASTER {next} {missed} {longest} {late} {replaced} {audioBlocks} {slates}");
    }
}
