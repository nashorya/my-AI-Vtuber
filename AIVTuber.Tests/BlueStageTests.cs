using AIVTuber.Core.LiveStream;
using AIVTuber.Core.Vts;
namespace AIVTuber.Tests;

public class BlueStageTests
{
    [Theory]
    [InlineData("intro",null,"wave")]
    [InlineData("reply","auto","read")]
    [InlineData("draw","none","none")]
    [InlineData("draw","wink","wink")]
    [InlineData("reply","game","game")]
    [InlineData("outro","ChangeVTSModel","wave")]
    [InlineData("idle","../../bad.exp3.json","none")]
    public void GestureIsLocalAndLegacyCuesStillWork(string phase,string? requested,string expected)
    {
        var cue=new StageCue("id","台词","happy",phase,0,"",0,false,"",requested);
        Assert.Equal(expected,BlueStage.ActionFor(cue));
    }

    [Fact]
    public void AllowsOnlyHandMotionHotkeysForExactFile()
    {
        const string motion="XS_ReadHands.motion3.json";
        VtsHotkeyInfo[] keys=[
            new(){Type="ChangeVTSModel",File=motion,HotkeyId="model"},
            new(){Type="TriggerAnimation",File="ReadHands.motion3.json",HotkeyId="wrong"},
            new(){Type="ToggleExpression",HotkeyName=motion,HotkeyId="toggle"},
            new(){Type="TriggerAnimation",File=motion,HotkeyId="correct"}
        ];
        Assert.Null(BlueStage.SelectMotion(keys[..3],motion));
        Assert.Equal("correct",BlueStage.SelectMotion(keys,motion));
    }

    [Fact]
    public void WinkKeepsJawUnderAudioControlAndEnds()
    {
        // An automatic blink at t=2.81 must not close the other eye during a wink.
        var open=BlueStage.Tracking("wink",2.81f,.3f,.8f);
        Assert.Equal(.8f,open["MouthOpen"]);
        Assert.Equal(0,open["EyeOpenLeft"]);
        Assert.Equal(1,open["EyeOpenRight"]);
        var rest=BlueStage.Tracking("none",0,0,0);
        Assert.Equal(0,rest["MouthOpen"]);
        Assert.Equal(1,rest["EyeOpenLeft"]);
        Assert.Equal(0,rest["FaceAngleY"]);
    }

    [Fact]
    public void SpeechAndGesturesMoveWithinBlueLimits()
    {
        Assert.True(BlueStage.Tracking("shake",.2f,.2f,0)["FaceAngleX"] > 24);
        Assert.True(BlueStage.Tracking("nod",.2f,.2f,0)["FaceAngleY"] < -22);
        Assert.NotEqual(BlueStage.Tracking("none",1,1,0)["FaceAngleX"],
                        BlueStage.Tracking("none",1,1,0,.8f)["FaceAngleX"]);
        foreach(var gesture in new[]{"wave","read","game","wink","nod","shake","none"})
        for(int i=0;i<900;i++)
        {
            var frame=BlueStage.Tracking(gesture,i/30f,(i%90)/30f,.7f,1);
            Assert.InRange(frame["FaceAngleX"],-30f,30f);
            Assert.InRange(frame["FaceAngleY"],-30f,30f);
            Assert.InRange(frame["FaceAngleZ"],-20f,20f);
            Assert.Equal(.7f,frame["MouthOpen"]);
        }
    }
}
