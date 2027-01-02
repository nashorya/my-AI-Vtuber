// Headless contract test. No audio device, account, or real room.
using AIVTuber.Core.Avatar;
using AIVTuber.Core.LiveStream;

using var stop = new CancellationTokenSource(TimeSpan.FromSeconds(12));
var client = new LiveStageClient();
var pack = AvatarConfigLoader.Load("assets/avatar");
await using var driver = new PixelAvatarDriver(pack, "assets/avatar",
    AvatarConfigLoader.ResolveAvailableStates(pack, "assets/avatar"), new Dictionary<string,string>());
int played = 0;
bool connected = false;
bool helloOnly = args.Contains("--hello-only");
void Status(string s)
{
    Console.WriteLine(s);
    if (s.StartsWith("小双已连接"))
    {
        connected = true;
        if (helloOnly) { stop.Cancel(); return; }
        client.Post(new Danmaku { Username = "测试", Content = "你好" });
    }
    if (s.StartsWith("播放完成")) stop.Cancel();
}
try
{
    await client.RunAsync(new Uri(args[0]), Environment.GetEnvironmentVariable("HER_LIVE_TOKEN")!,
        Status, e => driver.SetEmotion(e), async (chunks, ct) =>
        {
            int count = 0;
            await foreach (var part in chunks.WithCancellation(ct)) count += part.Length;
            if (count != 40000 || !driver.StateMachine.EmotionActive) throw new InvalidDataException();
            played++;
        }, stop.Token);
}
catch (OperationCanceledException) when (stop.IsCancellationRequested) { }
return connected && (helloOnly || played == 1) ? 0 : 1;
