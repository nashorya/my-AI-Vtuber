using System.Text.Json;
using AIVTuber.Core.LiveStream;

namespace AIVTuber.Tests;

public class StageStationTests
{
    static readonly string Job = new('c', 32);
    static readonly StationPulse Idle = new(1, new string('d',32),"demo","idle");
    static readonly StationPulse Running = Idle with {State="running",Job=Job};
    static byte[] Json(object value) => JsonSerializer.SerializeToUtf8Bytes(value,StationProtocol.Json);

    [Fact]
    public void WindowsGatesIdleInputForegroundHardwareAndLocalPermission()
    {
        var limit = new StationLimits();
        Assert.Equal("ready", limit.Assess(true,300,"clear",true,79,84,89,true).Reason);
        Assert.Equal("disabled", limit.Assess(false,300,"clear",true,0,0,0,true).Reason);
        Assert.Equal("input", limit.Assess(true,299,"clear",true,0,0,0,true).Reason);
        Assert.Equal("game", limit.Assess(true,301,"game",true,0,0,0,true).Reason);
        Assert.Equal("fullscreen", limit.Assess(true,301,"fullscreen",true,0,0,0,true).Reason);
        Assert.Equal("unknown", limit.Assess(true,301,"unknown",true,0,0,0,true).Reason);
        Assert.Equal("obs", limit.Assess(true,301,"clear",false,0,0,0,true).Reason);
        Assert.Equal("cpu", limit.Assess(true,301,"clear",true,80,0,0,true).Reason);
        Assert.Equal("gpu", limit.Assess(true,301,"clear",true,0,85,0,true).Reason);
        Assert.Equal("vram", limit.Assess(true,301,"clear",true,0,0,90,true).Reason);
        Assert.Equal("unknown", limit.Assess(true,301,"clear",true,10,10,10,false).Reason);
        Assert.Equal("unknown", limit.Assess(true,null,"clear",true,10,10,10,true).Reason);
        Assert.Equal("unknown", limit.Assess(true,301,"clear",true,null,10,10,true).Reason);
    }

    [Fact]
    public void OnlyCoarseStatusLeavesDesktop()
    {
        var limit = StationLimits.Load(k => k=="HER_STAGE_IDLE_SECONDS" ? "120" : "");
        Assert.Throws<ArgumentException>(()=>StationLimits.Load(_=>"0"));
        var ready = limit.Assess(true,147,"clear",true,41,null,null,true);
        using var doc = JsonDocument.Parse(Json(Idle with { Profile="air", Availability=ready }));
        var value = doc.RootElement.GetProperty("availability");
        Assert.Equal(5,value.EnumerateObject().Count());
        Assert.Equal("ready",value.GetProperty("reason").GetString());
        Assert.Equal(120,value.GetProperty("idle_seconds").GetInt32());
        Assert.Equal(41,value.GetProperty("cpu").GetInt32());
        Assert.Equal(JsonValueKind.Null,value.GetProperty("gpu").ValueKind);
        Assert.Equal(JsonValueKind.Null,value.GetProperty("vram").ValueKind);
        using var demo=JsonDocument.Parse(Json(Idle));
        Assert.False(demo.RootElement.TryGetProperty("availability",out _));
    }

    [Fact]
    public void NotifyOncePerShowUnlessTakenOver()
    {
        var owner = new StationReturn();
        Assert.False(owner.ShouldNotify(false,false,true));
        Assert.False(owner.ShouldNotify(true,true,true));
        Assert.False(owner.ShouldNotify(true,false,false));
        Assert.True(owner.ShouldNotify(true,false,true));
        Assert.False(owner.ShouldNotify(true,false,true));
        Assert.False(owner.ShouldNotify(false,false,false));
        Assert.True(owner.ShouldNotify(true,false,true));
    }

    [Theory]
    [InlineData("wss://stage.invalid/ws/live-stage/station",true)]
    [InlineData("ws://127.0.0.1:18706/ws/live-stage/station",true)]
    [InlineData("ws://[::1]/ws/live-stage/station",true)]
    [InlineData("ws://remote.invalid/ws/live-stage/station",false)]
    [InlineData("ws://127.0.0.1:555/ws/live-stage/station?token=value",false)]
    [InlineData("wss://guest:auth@stage.invalid/ws/live-stage/station",false)]
    [InlineData("wss://stage.invalid/ws/live-stage/v3",false)]
    public void OnlyUsePrivateTransport(string url,bool expected) =>
        Assert.Equal(expected,StationProtocol.ValidEndpoint(new Uri(url)));

    [Fact]
    public void ExpiryIncludesRoundTripAndGuard()
    {
        var offer=new StationReply(1,"begin",Job,1200);
        var parsed=StationProtocol.Parse(Json(offer),Idle);
        Assert.True(StationProtocol.CanAccept(parsed,TimeSpan.FromMilliseconds(100)));
        Assert.False(StationProtocol.CanAccept(parsed,TimeSpan.FromSeconds(1)));
        Assert.False(StationProtocol.CanAccept(parsed,TimeSpan.FromSeconds(6)));
        Assert.Throws<InvalidDataException>(()=>StationProtocol.Parse(Json(offer),Running));
    }

    [Fact]
    public void RejectCommandsOrPathsFromRemote()
    {
        Assert.Throws<JsonException>(()=> StationProtocol.Parse(
            Json(new {version=1,action="begin",job=Job,remaining=15000,args="--model"}),Idle));
        Assert.Throws<InvalidDataException>(()=> StationProtocol.Parse(
            Json(new StationReply(1,"begin","../../other",5000)),Idle));
        Assert.Throws<InvalidDataException>(()=> StationProtocol.Parse(
            Json(new StationReply(1,"publish",Job,0)),Running));
    }

    [Fact]
    public void CurrentJobOnlyAndNoUndoOfLocalTakeover()
    {
        var stop=Json(new StationReply(1,"cancel",Job,0));
        Assert.Equal("cancel",StationProtocol.Parse(stop,Running).Action);
        Assert.Throws<InvalidDataException>(()=>StationProtocol.Parse(stop,Running with {State="manual"}));
        Assert.Throws<InvalidDataException>(()=>StationProtocol.Parse(stop,Running with {Job=new string('b',32)}));
        var ack=Json(new StationReply(1,"ack",Job,0));
        Assert.Throws<InvalidDataException>(()=>StationProtocol.Parse(ack,Running));
        Assert.Equal("ack",StationProtocol.Parse(ack,Running with {State="done"}).Action);
    }

    [Theory]
    [InlineData("running",5,false)]
    [InlineData("running",10,true)]
    [InlineData("manual",100,false)]
    [InlineData("idle",100,false)]
    [InlineData("done",100,false)]
    public void SilenceOnlyInterruptsUnattendedActiveSession(string state,int seconds,bool stop) =>
        Assert.Equal(stop,StationProtocol.MustStop(state,TimeSpan.FromSeconds(seconds)));
}
