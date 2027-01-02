using System.Text;

// Commands 8..11 and Frame are serialized by AudioMaster's audio gate. No pipe I/O
// runs under that gate. A voice owns a monotonic id and offsets in mono samples.
internal sealed class StreamedPcm
{
    public const int MaxPacketBytes = 65536;
    private const int MaxSamples = 120 * 24000;
    private const int Warmup = 3 * Film.Samples, Recovery = 4 * Film.Samples;
    private const int WaitLimit = 4 * Film.Fps;
    private uint latest;
    private int written, played, waiting;
    private bool active, ended, priming;
    private readonly StringBuilder feedback = new();
    // Allocated once on first use. The same 120 s upper bound as command 4,
    // with no unbounded packet queue or growing list of tiny allocations.
    private byte[]? storage;

    public bool Begin(uint id, int tick)
    {
        if (id <= latest) return false;
        Cancel(tick);
        latest = id;
        active = priming = true;
        ended = false;
        written = played = waiting = 0;
        return true;
    }

    public void Append(uint id, uint offset, ReadOnlySpan<byte> pcm, int tick)
    {
        if (!active || id != latest) return;
        int samples = pcm.Length / 2;
        if (pcm.IsEmpty || (pcm.Length & 1) != 0)
        {
            Finish("error", tick);
            return;
        }
        if (offset <= written && samples <= written - offset) return; // duplicate
        if (ended || offset != written || samples > MaxSamples - written)
        {
            // A hole or conflicting overlap cannot be repaired by moving the lip cursor.
            Finish("error", tick);
            return;
        }
        storage ??= GC.AllocateUninitializedArray<byte>(MaxSamples * 2);
        pcm.CopyTo(storage.AsSpan(written * 2));
        written += samples;
    }

    public void End(uint id, uint total, int tick)
    {
        if (!active || id != latest) return;
        if (total == 0 || total != written) Finish("error", tick);
        else ended = true;
    }

    public void Cancel(int tick, uint? id = null)
    {
        if (active && (id == null || id == latest)) Finish("cancelled", tick);
    }

    // The caller already filled pcm with silence. The clock advances through
    // starvation, but the sample cursor and the corresponding pose stay put.
    public bool Frame(Span<byte> pcm, int tick)
    {
        if (!active) return false;
        int available = written - played;
        if (ended && available == 0)
        {
            Finish("played", tick); // end arrived after the last full block
            return false;
        }
        int needed = priming ? (played == 0 ? Warmup : Recovery) : Film.Samples;
        if (!ended && available < needed)
        {
            priming = true;
            if (++waiting >= WaitLimit) Finish("timeout", tick);
            else Notify("buffering", tick);
            return false;
        }
        waiting = 0;
        priming = false;
        int count = Math.Min(available, Film.Samples);
        storage.AsSpan(played * 2, count * 2).CopyTo(pcm);
        played += count;
        Notify(played == count ? "start" : "progress", tick);
        if (ended && played == written) Finish("played", tick);
        return true;
    }

    private void Finish(string status, int tick)
    {
        active = false;
        Notify(status, tick);
    }

    private void Notify(string status, int tick)
    {
        if (feedback.Length > 8192) throw new InvalidDataException("语音控制命令过密");
        feedback.AppendLine($"STUDIO_VOICE {latest} {status} {tick} {played}");
    }

    public string? TakeFeedback()
    {
        if (feedback.Length == 0) return null;
        string text = feedback.ToString();
        feedback.Clear();
        return text;
    }
}
