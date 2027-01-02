using System.Windows;
using System.Windows.Controls;
using AIVTuber.Core;
using AIVTuber.Core.Audio;
using AIVTuber.Core.Avatar;
using AIVTuber.Core.Config;
using AIVTuber.Core.LiveStream;

namespace AIVTuber.App.Views;

// Separate lifetime: no local ASR, microphone, local LLM or automatic OBS startup.
public sealed class LiveStageWindow : Window
{
    private readonly CancellationTokenSource _stop = new();
    private readonly LiveStageClient _stage = new();
    private readonly TextBlock _status = new() { TextWrapping = TextWrapping.Wrap, Text = "正在连接小双…" };
    private readonly TextBlock _vts = new() { TextWrapping = TextWrapping.Wrap };
    private readonly TextBlock _bridge = new() { TextWrapping = TextWrapping.Wrap, Text = "测试模式 · 未启用 B 站弹幕" };

    public LiveStageWindow(AppConfig config)
    {
        Title = "小双 · 直播控制台";
        Width = 480;
        SizeToContent = SizeToContent.Height;
        var panel = new StackPanel { Margin = new Thickness(20) };
        panel.Children.Add(_bridge);
        if (BlueStage.Enabled) panel.Children.Add(_vts);
        panel.Children.Add(_status);
        var input = new TextBox { MaxLength = 300, Margin = new Thickness(0, 16, 0, 8) };
        panel.Children.Add(input);
        var send = new Button { Content = "发送测试弹幕（会调用模型和语音）" };
        send.Click += (_, _) =>
        {
            if (string.IsNullOrWhiteSpace(input.Text)) return;
            if (!_stage.Post(new Danmaku { Username = "场控测试", Content = input.Text }))
            {
                _status.Text = "尚未连接，测试弹幕未发送";
                return;
            }
            input.Clear();
        };
        panel.Children.Add(send);
        var halt = new Button { Content = "停止并退出", Margin = new Thickness(0, 12, 0, 0) };
        halt.Click += (_, _) => Close();
        panel.Children.Add(halt);
        Content = panel;
        bool running = true;
        Closing += (_, e) =>
        {
            _stop.Cancel();
            e.Cancel = running;
        };
        Loaded += async (_, _) =>
        {
            try { await Run(config); }
            catch (OperationCanceledException) when (_stop.IsCancellationRequested) { }
            catch (Exception ex) { _status.Text = "启动失败：" + ex.Message; }
            finally
            {
                running = false;
                if (_stop.IsCancellationRequested) await Dispatcher.InvokeAsync(Close);
            }
        };
    }

    private async Task Run(AppConfig config)
    {
        var url = new Uri(Environment.GetEnvironmentVariable("HER_LIVE_URL") ?? "ws://127.0.0.1:8700/ws/live-stage");
        var token = Environment.GetEnvironmentVariable("HER_LIVE_TOKEN") ?? "";
        Environment.SetEnvironmentVariable("HER_LIVE_TOKEN", null);
        if (token.Length < 32) throw new ArgumentException("请设置 HER_LIVE_TOKEN");
        PixelAvatarDriver OpenPixel()
        {
            var dir = AppPaths.ResolveAvatarAssetsDirectory(config.Avatar.AssetsPath);
            var pack = AvatarConfigLoader.Load(dir);
            var states = AvatarConfigLoader.ResolveAvailableStates(pack, dir);
            if (states.Count == 0 && AvatarConfigLoader.ResolveDevPlaceholderIdle(dir) is not null)
            {
                pack = AvatarConfigLoader.CreatePlaceholderPack();
                states = AvatarConfigLoader.ResolveAvailableStates(pack, dir);
            }
            if (states.Count == 0) throw new InvalidOperationException("未找到可用的 PNG 形象素材");
            return new PixelAvatarDriver(pack, dir, states, config.Avatar.EmotionMap);
        }
        await using var blue = BlueStage.Enabled
            ? new BlueStage(s => Dispatcher.InvokeAsync(() => _vts.Text = s)) : null;
        await using var avatar = blue == null ? OpenPixel() : null;
        if (blue != null) await blue.StartAsync(_stop.Token);
        else new AvatarWindow(avatar!, config.Avatar) { Owner = this }.Show();
        using var player = new AudioPlayer(24000, config.Audio.OutputDeviceIndex) { ReportDeviceErrors = true };
        player.RmsUpdated += (_, rms) => { avatar?.OnRms(rms); blue?.Rms(rms); };
        using var bridge = new BilibiliDanmakuClient(config.Bilibili);
        var feedToken = Environment.GetEnvironmentVariable("HER_OPENBLIVE_TOKEN");
        Environment.SetEnvironmentVariable("HER_OPENBLIVE_TOKEN", null);
        using var feedLifetime = CancellationTokenSource.CreateLinkedTokenSource(_stop.Token);
        Task feed = Task.CompletedTask;
        async Task ReadFeed(string key)
        {
            try
            {
                await OpenBliveFeed.ListenAsync(12450, key, config.Bilibili.RoomId.ToString(),
                    d => _stage.Post(d), s => _bridge.Text = s, feedLifetime.Token);
            }
            catch (OperationCanceledException) when (feedLifetime.IsCancellationRequested) { }
            catch (Exception ex) { _bridge.Text = $"OpenBLive 未就绪 ({ex.GetType().Name})"; }
        }
        if (!string.IsNullOrEmpty(feedToken) && config.Bilibili.RoomId > 0)
            feed = ReadFeed(feedToken);
        else if (config.Bilibili.Enable && config.Bilibili.RoomId > 0)
        {
            bridge.OnDanmaku += (_, d) => _stage.Post(d);
            bridge.OnError += (_, message) => Dispatcher.InvokeAsync(() => _bridge.Text = message);
            bridge.OnProcessExited += (_, message) => Dispatcher.InvokeAsync(() => _bridge.Text = message);
            await bridge.StartAsync(_stop.Token);
            _bridge.Text = $"B 站弹幕桥已启动 · {config.Bilibili.RoomId}";
        }
        try
        {
            var conversation = _stage.RunInteractiveAsync(new Uri(url.AbsoluteUri.TrimEnd('/') + "/v2"), token, message => _status.Text = message,
            emotion => avatar?.SetEmotion(emotion), async (chunks, ct) =>
            {
                try { await player.PlayChunksAsync(chunks, ct); }
                finally { avatar?.OnRms(0); }
            }, feedLifetime.Token, blue);
            if (blue != null && await Task.WhenAny(conversation, blue.Completion) == blue.Completion)
            {
                feedLifetime.Cancel();
                try { await conversation; } catch (OperationCanceledException) { }
                await blue.Completion;
            }
            await conversation;
        }
        finally
        {
            feedLifetime.Cancel();
            await feed;
        }
    }
}
