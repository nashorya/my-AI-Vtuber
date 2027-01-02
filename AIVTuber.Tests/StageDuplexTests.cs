using System.Net.WebSockets;
using System.Text.Json;
using AIVTuber.Core.LiveStream;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.Logging;

namespace AIVTuber.Tests;

public sealed class StageDuplexTests
{
    [Theory]
    [InlineData(false)]
    [InlineData(true)]
    public async Task LocalRecordingRequiresOptInAndAReceipt(bool consent)
    {
        using var stop = new CancellationTokenSource(TimeSpan.FromSeconds(15));
        var ct = stop.Token;
        var builder = WebApplication.CreateSlimBuilder();
        builder.WebHost.UseUrls("http://127.0.0.1:0");
        builder.Logging.ClearProviders();
        await using var server = builder.Build();
        server.UseWebSockets(new WebSocketOptions {
            KeepAliveInterval=TimeSpan.FromMilliseconds(100),
            KeepAliveTimeout=TimeSpan.FromSeconds(1)
        });
        var observed = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        server.Run(async context =>
        {
            try
            {
                using var ws = await context.WebSockets.AcceptWebSocketAsync();
                Task Send(object data) => ws.SendAsync(new ArraySegment<byte>(JsonSerializer.SerializeToUtf8Bytes(data)),
                    WebSocketMessageType.Text,true,ct);
                async Task<JsonElement> Receive()
                {
                    var buffer=new byte[4096];
                    var part=await ws.ReceiveAsync(buffer.AsMemory(),ct);
                    Assert.True(part.EndOfMessage);
                    return JsonSerializer.Deserialize<JsonElement>(buffer.AsSpan(0,part.Count));
                }
                const string session="probe";
                await Send(new { type="ready", session, version=2, rate=24000 });
                var hello=await Receive();
                Assert.Equal(consent,hello.GetProperty("record_local").GetBoolean());
                await Send(new { type="speech",session,id="one",text="你好",phase="intro",emotion="happy" });
                await ws.SendAsync(new byte[64].AsMemory(),WebSocketMessageType.Binary,true,ct);
                await Send(new { type="end",session,id="one" });
                Assert.Equal("saved",(await Receive()).GetProperty("type").GetString());
                await Send(new { type="record_local",session,count=1 });
                if (consent)
                {
                    var result=await Receive();
                    Assert.Equal("recorded",result.GetProperty("type").GetString());
                    Assert.Equal(8200,result.GetProperty("file_bytes").GetInt64());
                    Assert.False(result.GetProperty("streaming").GetBoolean());
                    await Send(new { type="finished",session,count=1 });
                }
                observed.TrySetResult(true);
            }
            catch (Exception error) { observed.TrySetException(error); }
        });
        await server.StartAsync(ct);
        var url=new Uri(server.Urls.Single().Replace("http://","ws://"));
        int recordings=0;
        async Task<(long,long)> SimulateRecording(CancellationToken cancel)
        {
            recordings++;
            // Longer than the server ping timeout. The client must keep reading.
            await Task.Delay(2200,cancel);
            return (2000,8200);
        }
        var client=new LiveStageClient();
        Task Run() => client.DuplexAsync(url,new string('k',64),true,_ => {},async (_,audio,cancel) =>
        {
            await foreach (var chunk in audio.WithCancellation(cancel)) Assert.Equal(64,chunk.Length);
        },ct,recordLocal: consent ? SimulateRecording : null);
        if (consent) await Run();
        else await Assert.ThrowsAsync<InvalidDataException>(Run);
        await observed.Task.WaitAsync(ct);
        Assert.Equal(consent ? 1 : 0,recordings);
        await server.StopAsync(ct);
    }
}

public sealed class StageLiveDrawingTests
{
    [Fact]
    public async Task ReceivesCommentDuringPcmAndFinishesOnlyAfterPlayback()
    {
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(15));
        var ct = limit.Token;
        var builder = WebApplication.CreateSlimBuilder();
        builder.WebHost.UseUrls("http://127.0.0.1:0");
        builder.Logging.ClearProviders();
        await using var app = builder.Build();
        app.UseWebSockets();
        var client = new LiveStageClient();
        var played = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var result = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        app.Run(async ctx =>
        {
            try
            {
                using var ws = await ctx.WebSockets.AcceptWebSocketAsync();
                Task Send(object data) => ws.SendAsync(new ArraySegment<byte>(JsonSerializer.SerializeToUtf8Bytes(data)),
                    WebSocketMessageType.Text,true,ct);
                async Task<JsonElement> Receive()
                {
                    var b = new byte[4096];
                    var p = await ws.ReceiveAsync(b.AsMemory(),ct);
                    return JsonSerializer.Deserialize<JsonElement>(b.AsSpan(0,p.Count));
                }
                const string session = "classroom";
                await Send(new {type="ready",session,version=3,rate=24000,tts="test",model="test"});
                Assert.True((await Receive()).GetProperty("recording").GetBoolean());
                await Send(new {type="speech",session,id="a",phase="draw",round=1,subject="cat",strokes=3,text="你猜",origin="model"});
                await ws.SendAsync(new byte[128].AsMemory(),WebSocketMessageType.Binary,true,ct);
                var comment = await Receive();
                Assert.Equal("星星",comment.GetProperty("content").GetString());
                Assert.Equal(1,comment.GetProperty("round").GetInt32());
                await Send(new {type="reaction",session,round=1,content="星星",ornament="star",action="点亮星星"});
                await Send(new {type="end",session,id="a"});
                Assert.Equal("played",(await Receive()).GetProperty("type").GetString());
                Assert.True(played.Task.IsCompleted);
                await Send(new {type="speech",session,id="b",phase="outro",round=2,subject="rabbit",strokes=10,text="再见",origin="model"});
                await ws.SendAsync(new byte[128].AsMemory(),WebSocketMessageType.Binary,true,ct);
                await Send(new {type="end",session,id="b"});
                Assert.Equal("b",(await Receive()).GetProperty("id").GetString());
                await Send(new {type="finish_recording",session,count=2});
                var receipt = await Receive();
                Assert.False(receipt.GetProperty("streaming").GetBoolean());
                Assert.Equal(46000,receipt.GetProperty("file_bytes").GetInt64());
                await Send(new {type="finished",session,count=2});
                result.TrySetResult();
            }
            catch(Exception ex) { result.TrySetException(ex); }
        });
        await app.StartAsync(ct);
        int chunks=0,stops=0;
        bool reacted=false;
        var uri=new Uri(app.Urls.Single().Replace("http://","ws://"));
        await client.DrawAsync(uri,new string('a',64),_=>{},_=>played.Task,
            _=>{ if(++chunks==1)Assert.True(client.Post(new Danmaku{Username="测试",Content="星星"})); },
            ()=>{Assert.True(reacted);played.TrySetResult();},
            (_,_,effect,_)=>{Assert.False(played.Task.IsCompleted);reacted=effect=="star";},
            ()=>{stops++;return Task.FromResult((1000L,46000L));},ct);
        await result.Task.WaitAsync(ct);
        Assert.Equal(2,chunks);
        Assert.Equal(1,stops);
        await app.StopAsync(ct);
    }
}
