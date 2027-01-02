using AIVTuber.Core.LiveStream;

// No stage credentials, microphone, OBS or external network required.
internal static class BlueProbe
{
    public static async Task Run(CancellationToken ct)
    {
        await using var blue = new BlueStage(Console.WriteLine);
        await blue.StartAsync(ct);
        async Task<Dictionary<string,float>> Sample(int ms)
        {
            await Task.Delay(ms,ct);
            if (blue.Completion.IsCompleted) await blue.Completion;
            return await blue.ReadAsync(ct);
        }
        var errors = new List<string>();
        void Check(string label, float value, bool ok)
        {
            Console.WriteLine($"{(ok?"OK":"FAIL")} {label} {value:F3}");
            if (!ok) errors.Add(label);
        }
        foreach (var action in new[] {"wave","read","game","wink","nod","shake"})
        {
            blue.Speak(new StageCue(action,"本机测试",action=="read"?"shy":"happy","reply",0,"",0,false,"",action));
            blue.Rms(.12f);
            var open = await Sample(375);
            Check("嘴巴张开",open["ParamMouthOpenY"],open["ParamMouthOpenY"] > .22f);
            blue.Rms(0);
            var relaxed = await Sample(390);
            Check("嘴巴闭合",relaxed["ParamMouthOpenY"],relaxed["ParamMouthOpenY"] < .15f);
            if(action=="wink")
                Check("眨眼", open["ParamEyeLOpen"],open["ParamEyeLOpen"] < .5f && open["ParamEyeROpen"] > .5f);
            if(action is "wave" or "read" or "game")
            {
                float pose=relaxed[action=="game"?"ParamGaming":"ParamGesture"];
                Check(action,pose,action=="read"?pose<-.45f:pose>.45f);
            }
            if(action is "nod" or "shake")
            {
                var name=action=="shake"?"ParamAngleX":"ParamAngleY";
                float delta=Math.Abs(open[name]-relaxed[name]);
                Check(action,delta,delta>2f);
            }
            if(action=="read") Check("脸红",relaxed["ParamCheek"],relaxed["ParamCheek"]>.25f);
            if (blue.HasMotion(action))
            {
                string channel = action switch
                {
                    "wave" => "ParamWaveSwing", "read" => "ParamBookTilt", _ => "ParamSteer"
                };
                var samples = new List<float> { open[channel], relaxed[channel] };
                for (int i=0;i<7;i++) samples.Add((await Sample(110))[channel]);
                float range = samples.Max() - samples.Min();
                Check(channel,range,range>.05f);
            }
            else await Sample(850);
            blue.Rest();
            var rest = await Sample(400);
            float held = Math.Abs(rest["ParamGesture"]) + rest["ParamGaming"];
            Check("放下道具",held,held<.2f);
        }
        if (errors.Count!=0) throw new InvalidOperationException("检查 VTS 参数映射 " + string.Join("、",errors.Distinct()));
        Console.WriteLine("BLUE PASS · 口型、脸红、眨眼、头部、手势参数已读回");
    }
}
