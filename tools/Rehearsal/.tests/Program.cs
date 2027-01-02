// dotnet run --project tools/Rehearsal/.tests/AudioMasterTest.csproj
// Exercise the real byte reader and playback clock without OBS, SDKs or network calls.
var log = new StringWriter();
var previous = Console.Out;
Console.SetOut(log);
var clock = new AudioMaster();
var pixels = new byte[1600 * 900 * 3];
var pcm = new byte[Film.Samples * 2];
var testCount = 0;
int tick = 0;
void Check(bool value, string name)
{
    if (!value) throw new Exception($"{name} at tick {tick}\n{log}");
    testCount++;
}
void Command(byte command, params uint[] numbers)
{
    using var s = new MemoryStream();
    using var w = new BinaryWriter(s);
    foreach (var value in numbers) w.Write(value);
    s.Position = 0;
    clock.Receive(command, s);
    Check(s.Position == s.Length, "control command consumed");
}
void Send(uint id, uint at, int count, byte value, int command = 9)
{
    using var s = new MemoryStream();
    using var w = new BinaryWriter(s);
    if (command == 9) w.Write(id);
    w.Write(at);
    w.Write(2 * count);
    w.Write(Enumerable.Repeat(value, 2 * count).ToArray());
    s.Position = 0;
    clock.Receive(command, s);
    Check(s.Position == s.Length, "voice packet consumed");
}
void Frame(byte value, int samples = Film.Samples)
{
    clock.Frame(pcm, pixels);
    Check(pcm.AsSpan(0, samples*2).IndexOfAnyExcept(value) < 0 &&
          pcm.AsSpan(samples*2).IndexOfAnyExcept((byte)0) < 0, "exact frame or zero padding");
    tick++;
}
void Heard(uint id, string state, int played, int back = 1)
{
    var expected = $"STUDIO_VOICE {id} {state} {tick-back} {played}";
    Check(log.ToString().Contains(expected + Environment.NewLine), expected);
}

clock.Receive(6, new MemoryStream(pixels));
Command(8, 1);
Send(1, 0, 2000, 10);
Frame(0);
Heard(1, "buffering", 0);
Send(1, 2000, 1000, 11);
Frame(10);
Heard(1, "start", 1000);
Frame(10);
Heard(1, "progress", 2000);
Frame(11);
Send(1, 3000, 500, 12);
Frame(0);
Heard(1, "buffering", 3000);
Send(1, 3500, 2500, 12);
Frame(0); // After a gap use four frames to recover.
Send(1, 6000, 1000, 13);
Frame(12);
Heard(1, "progress", 4000);
Frame(12);
Frame(12);
Frame(13);
Command(10, 1, 7000);
Frame(0);
Heard(1, "played", 7000);
Check(log.ToString().Contains("STUDIO_PCM_V2"), "capability handshake");

// End before the threshold, terminal partial frame, and late duplicate traffic.
Command(8, 2);
Send(2, 0, 223, 14);
Command(10, 2, 223);
Frame(14, 223);
Heard(2, "start", 223);
Heard(2, "played", 223);
Command(8, 2);
Send(2, 0, 3500, 13);
Frame(0);

// A cut stops queued sound. Superseded ids and old ends cannot affect the new voice.
Command(8, 3);
Send(3, 0, 5000, 15);
Frame(15);
Command(11, 3);
Send(3, 5000, 120, 16);
Frame(0);
Heard(3, "cancelled", 1000);
Command(8, 4);
Send(4, 0, 4000, 17);
Frame(17);
Command(8, 5);
Command(10, 4, 4000);
Command(11, 4);
Send(5, 0, 3000, 18);
Send(5, 0, 3000, 19); // redundant delivery cannot overwrite already accepted PCM
Command(10, 5, 3000);
Frame(18);
Heard(4, "cancelled", 1000);
Frame(18);
Frame(18);
Heard(5, "played", 3000);

// Missing audio aborts this voice. Do not tear down the rest of the show.
Command(8, 6);
Send(6, 0, 3000, 33);
Send(6, 3001, 1000, 34);
Frame(0);
Heard(6, "error", 0);
Command(8, 7);
Send(7, 0, 3000, 34);
Command(10, 7, 3001);
Frame(0);
Heard(7, "error", 0);
Command(8, 8);
Send(8, 0, 3000, 35);
for(int n=0;n<3;n++) Frame(35);
for(int n=0;n<4*Film.Fps;n++) Frame(0);
Heard(8, "timeout", 3000);
Send(8, 3000, 4000, 36);
Frame(0);

// Legacy V1 playback continues to work. Either protocol can supersede the other.
Command(8, 9);
Send(9, 0, 6000, 40);
Frame(40);
Send(0, (uint)tick+1, 1001, 41, 4);
Frame(40);
Frame(41);
Heard(9, "cancelled", 2000);
Frame(41, 1);
Send(0, (uint)tick, 7000, 42, 4);
Frame(42);
Command(8, 10);
Send(10, 0, 3000, 43);
Frame(43);
Send(0, (uint)tick, 0, 0, 4);
Frame(0);
Heard(10, "cancelled", 1000);

// Never let a slow ReadExactly on the pipe lock the media thread.
Command(8, 11);
Send(11, 0, 3000, 44);
using (var gate = new ManualResetEventSlim())
using (var entered = new ManualResetEventSlim())
using (var delayed = new DelayedStream(entered, gate))
{
    using var w = new BinaryWriter(delayed);
    w.Write(11u);
    w.Write(3000u);
    w.Write(2000u);
    w.Write(Enumerable.Repeat((byte)45, 2000).ToArray());
    delayed.Position = 0;
    var append = Task.Run(() => clock.Receive(9, delayed));
    try
    {
        Check(entered.Wait(3000), "slow packet was requested");
        Frame(44);
        Frame(44);
        Frame(44);
        Frame(0);
        Heard(11, "buffering", 3000);
    }
    finally { gate.Set(); }
    append.GetAwaiter().GetResult();
}
Command(10, 11, 4000);
Frame(45);
Heard(11, "played", 4000);

// Enforce both the wire and utterance limits. An invalid total must not leak
// buffered PCM, and truncated input cannot publish a partially read block.
Command(8, 12);
for (uint i = 0; i < 120; i++) Send(12, i * 24000, 24000, 46);
Send(12, 120 * 24000, 1, 47);
Frame(0);
Heard(12, "error", 0);
Command(8, 13);
try { Command(9, 13, 0, 65538); throw new Exception("Oversized packet accepted"); }
catch (InvalidDataException) { }
try { Command(9, 13, 0, 6000); throw new Exception("Truncated data accepted"); }
catch (EndOfStreamException) { }
Frame(0);
Heard(13, "buffering", 0);
Command(11, 13);
Command(8, uint.MaxValue);
Send(uint.MaxValue, 0, 3000, 48);
Frame(48);
clock.Report();
Heard(uint.MaxValue, "cancelled", 1000, 0);
Check(!log.ToString().Contains("STUDIO_VOICE 13 played"), "no false success");

Console.SetOut(previous);
Console.WriteLine($"OK {testCount} checks across {tick} ticks.");
internal static class Film { public const int Fps=24, Samples=24000/Fps; }
internal sealed class DelayedStream(ManualResetEventSlim entered, ManualResetEventSlim gate) : MemoryStream
{
    public override int Read(Span<byte> destination)
    {
        if (Position == 12)
        {
            entered.Set();
            if (!gate.Wait(3000)) throw new TimeoutException("Clock blocked behind input.");
        }
        return base.Read(destination);
    }
}
