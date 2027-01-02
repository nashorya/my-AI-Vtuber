using System.Text.Json;
using AIVTuber.Core.LiveStream;

namespace AIVTuber.Tests;

public class StageFeedTests
{
    [Theory]
    [InlineData("danmu.message","danmu",true)]
    [InlineData("danmu.message","gift",false)]
    [InlineData("danmu.recent","danmu",false)]
    [InlineData("ready","danmu",false)]
    public void OnlyCurrentOrdinaryComments(string name,string type,bool accept)
    {
        var msg=JsonSerializer.SerializeToElement(new { @event=name, data=new { type,sender="观众",content="鲸鱼",secret="ignored" } });
        var d=OpenBliveFeed.ParseComment(msg);
        Assert.Equal(accept,d!=null);
        if (accept) { Assert.Equal("鲸鱼",d!.Content); Assert.Equal("观众",d.Username); }
    }

    [Fact]
    public void OversizeAndControlFramesAreIgnored()
    {
        var huge=new string('a',301);
        Assert.Null(OpenBliveFeed.ParseComment(JsonSerializer.SerializeToElement(new { @event="danmu.message",
            data=new { type="danmu",sender="观众",content=huge } })));
        Assert.Null(OpenBliveFeed.ParseComment(JsonSerializer.SerializeToElement(new { ok=true, result=new { } })));
    }

    [Fact]
    public async Task BurstRetainsEveryAnswerAndOriginalRound()
    {
        var inbox = new LiveStageClient.DrawingInbox { Round=1 };
        for(int i=1;i<=2200;i++)
        {
            var frame=JsonSerializer.SerializeToElement(new { @event="danmu.message", data=new {
                type="danmu",content=i==24?"我猜是黑猫！给它系个红蝴蝶结，再配个游戏手柄吧！":"路过",
                sender="汽水", sender_uid=9876543210L, sender_face="https://i0.hdslb.com/bfs/face/test.jpg",
                danmu_id_str=i.ToString() }});
            Assert.True(inbox.Post(OpenBliveFeed.ParseComment(frame)!));
        }
        inbox.Round=2;
        for(int i=1;i<=2200;i++)
        {
            var (d,round)=await inbox.Next(CancellationToken.None);
            Assert.Equal(1, round);
            Assert.Equal(i.ToString(),d.EventId);
            Assert.Equal("9876543210",d.Uid);
            Assert.EndsWith("test.jpg",d.Avatar);
            Assert.Equal(i==24,d.Content.Contains("黑猫"));
        }
    }

    [Theory]
    [InlineData("gift")]
    [InlineData("guard")]
    public void GiftsOnlyInExplicitMultiSceneMode(string kind)
    {
        var m=JsonSerializer.SerializeToElement(new { @event="danmu.message", data=new {
            type=kind, sender="观众",sender_uid=35,content="黑猫",gift_name="星星礼盒",gift_count=2 }});
        Assert.Null(OpenBliveFeed.ParseComment(m));
        var d=OpenBliveFeed.ParseComment(m,withGifts:true);
        Assert.Equal("gift",d!.Kind);
        Assert.Equal("星星礼盒 × 2",d.Content);
    }
}
