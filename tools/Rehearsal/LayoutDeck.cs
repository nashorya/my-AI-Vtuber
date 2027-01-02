using System.Text.Json;

// Names, transforms and optional overlays belong to the local operator.
// The host can select a numbered layout and one visibility bit only.
internal sealed partial class ObsRecorder
{
    private static readonly string[] Roles = ["talk","draw","trip","reverse","portrait","rest","outro"];
    private sealed record Layout(string scene, string? source);
    private Layout[]? layouts;
    private readonly SemaphoreSlim routing = new(1,1);
    private string currentScene = Scene;
    private sealed record Layer(int Id,string? Uuid,bool Original)
    {
        public bool Expected { get; set; } = Original;
    }
    private readonly Dictionary<string,Layer> layers = new();
    private readonly Dictionary<string,string?> sceneIds = new();
    private volatile bool routingStopped;
    private bool operatorChanged;

    public void StopRouting() => routingStopped=true;
    public async Task DrainRoutes()
    {
        StopRouting();
        await routing.WaitAsync();
        routing.Release();
    }

    private IOException TakenOver()
    {
        operatorChanged=true;
        return new IOException("OBS 布局已被接管");
    }

    private static string? Uuid(JsonElement item,string key) =>
        item.TryGetProperty(key,out var value) ? value.GetString() : null;

    private bool SameScenes(JsonElement state)
    {
        var rows = state.GetProperty("scenes");
        return rows.GetArrayLength()==sceneIds.Count && rows.EnumerateArray().All(x =>
            sceneIds.TryGetValue(x.GetProperty("sceneName").GetString()!,out var id) &&
            Uuid(x,"sceneUuid")==id);
    }

    private string? initial;

    public void LoadLayouts(string path)
    {
        var rows = JsonSerializer.Deserialize<Dictionary<string,Layout>>(File.ReadAllText(path));
        if(rows == null || rows.Count != Roles.Length || Roles.Any(k => !rows.ContainsKey(k)) ||
            rows.Values.Any(x => x == null || string.IsNullOrWhiteSpace(x.scene) || x.scene == Scene ||
                (x.source != null && string.IsNullOrWhiteSpace(x.source))) ||
            rows.Values.Select(x => x.scene).Distinct().Count()!=Roles.Length)
            throw new InvalidDataException("布局映射无效");
        layouts = Roles.Select(k => rows[k]).ToArray();
    }

    // Explicit setup only. Never remove or overwrite a scene or input.
    public async Task InitializeLayouts()
    {
        if(layouts == null) throw new InvalidOperationException();
        await CheckOff();
        await CheckIsolation();
        if((await Call(Request.GetRecordStatus)).GetProperty("outputActive").GetBoolean())
            throw new InvalidOperationException("录制中不能创建布局");
        var names = SceneNames(await Call(Request.GetSceneList));
        if(!names.Contains(Scene) || names.Except(layouts.Select(x=>x.scene).Append(Scene)).Any() ||
           (await Call(Request.GetSceneItemList,new {sceneName=Scene})).GetProperty("sceneItems").GetArrayLength()!=0)
            throw new InvalidOperationException("请在专用集合中保留空场景 Xiaoshuang");
        foreach(var row in layouts)
        {
            if(names.Contains(row.scene)) continue;
            await Call(Request.CreateScene,new {sceneName=row.scene});
            await Call(Request.CreateSceneItem,new {sceneName=row.scene,sourceName=Scene,sceneItemEnabled=true});
        }
        Console.WriteLine("已创建缺少的布局。已有场景未修改。");
    }

    private static HashSet<string> SceneNames(JsonElement state) => state.GetProperty("scenes")
        .EnumerateArray().Select(x=>x.GetProperty("sceneName").GetString()!).ToHashSet();

    private async Task<Layer?> Inspect(Layout row, bool capture=false)
    {
        var items = (await Call(Request.GetSceneItemList,new {sceneName=row.scene})).GetProperty("sceneItems");
        bool program = false;
        Layer? overlay = null;
        foreach(var item in items.EnumerateArray())
        {
            string name = item.GetProperty("sourceName").GetString()!;
            var on = item.GetProperty("sceneItemEnabled").GetBoolean();
            if(name == Scene && on && !program) { program = true; continue; }
            if(name != row.source || overlay != null) throw TakenOver();
            var id = item.GetProperty("sceneItemId").GetInt32();
            string? uuid = Uuid(item,"sourceUuid");
            if(capture)
            {
                overlay = new Layer(id,uuid,on);
                layers.Add(row.scene,overlay);
            }
            else if(!layers.TryGetValue(row.scene,out overlay) ||
                id!=overlay.Id || uuid!=overlay.Uuid || on!=overlay.Expected)
                throw TakenOver();
            var input = await Call(Request.GetInputSettings,new {inputName=name});
            var kind = input.GetProperty("inputKind").GetString();
            if(kind is "image_source" or "color_source_v3" or "color_source") continue;
            if(kind=="browser_source")
            {
                var settings = input.GetProperty("inputSettings");
                string? port = Environment.GetEnvironmentVariable("HER_STAGE_TIER_PORT");
                if(int.TryParse(port,out int n) && n>=1024 && n<=65535 &&
                   settings.TryGetProperty("url",out var url) &&
                   !(settings.TryGetProperty("is_local_file",out var local) && local.GetBoolean()) &&
                   new[]{"","?theme=dark","?theme=glass","?theme=light"}.Any(q =>
                       url.GetString()==$"http://127.0.0.1:{n}/board{q}")) continue;
            }
            throw TakenOver();
        }
        if(!program || (row.source!=null && overlay==null))
            throw TakenOver();
        return overlay;
    }

    private async Task CheckLayouts(JsonElement scenes, JsonElement inputs, bool opening)
    {
        var active = scenes.GetProperty("currentProgramSceneName").GetString()!;
        var names = SceneNames(scenes);
        var expectedInputs = layouts!.Select(x=>x.source).OfType<string>().ToHashSet();
        if(!opening) expectedInputs.Add(source);
        if(!names.SetEquals(layouts!.Select(x=>x.scene).Append(Scene)) || !names.Contains(active) ||
           !expectedInputs.SetEquals(inputs.EnumerateArray().Select(x=>x.GetProperty("inputName").GetString()!)))
            throw TakenOver();
        if(opening)
        {
            foreach(var item in scenes.GetProperty("scenes").EnumerateArray())
                sceneIds.Add(item.GetProperty("sceneName").GetString()!,Uuid(item,"sceneUuid"));
            foreach(var row in layouts!) await Inspect(row,true);
            initial = currentScene = active;
            if(active!=Scene)
            {
                if(!await SafeToRestore()) throw TakenOver();
                await Call(Request.SetCurrentProgramScene,new {sceneName=Scene});
                currentScene=Scene;
            }
        }
        else
        {
            if(active!=currentScene || !SameScenes(scenes)) throw TakenOver();
            if(active!=Scene) await Inspect(layouts!.Single(x=>x.scene==active));
        }
    }

    public async Task Route(byte code,CancellationToken ct)
    {
        if(layouts==null || code>=2*layouts.Length) throw new InvalidDataException("未授权布局");
        var row = layouts[code/2];
        bool show=(code&1)!=0;
        await routing.WaitAsync(ct);
        try
        {
            if(routingStopped) return;
            await CheckProgram();
            if(!ownsRecording) throw new IOException("录制已结束");
            var overlay = await Inspect(row);
            if(show && overlay==null) throw new IOException("图层未配置");
            if(routingStopped) return;
            ct.ThrowIfCancellationRequested();
            if(overlay!=null && overlay.Expected!=show)
            {
                await Call(Request.SetSceneItemEnabled,new {sceneName=row.scene,sceneItemId=overlay.Id,sceneItemEnabled=show});
                overlay.Expected=show;
            }
            if(row.scene!=currentScene)
            {
                var scenes=await Call(Request.GetSceneList);
                if(!SameScenes(scenes) || scenes.GetProperty("currentProgramSceneName").GetString()!=currentScene)
                    throw TakenOver();
                if(routingStopped || !ownsRecording) return;
                ct.ThrowIfCancellationRequested();
                await Call(Request.SetCurrentProgramScene,new {sceneName=row.scene});
                currentScene=row.scene;
            }
            await CheckProgram();
            Console.WriteLine("STUDIO_LAYOUT "+code);
        }
        finally { routing.Release(); }
    }

    private async Task<bool> SafeToRestore()
    {
        if(initial==null || operatorChanged || ownsRecording) return false;
        await CheckIsolation();
        await CheckOff();
        if((await Call(Request.GetRecordStatus)).GetProperty("outputActive").GetBoolean()) return false;
        var state=await Call(Request.GetSceneList);
        return SameScenes(state) && state.GetProperty("currentProgramSceneName").GetString()==currentScene;
    }

    public async Task RestoreScene()
    {
        if(!await SafeToRestore()) return;
        // Inspect all layouts before writing anything. Even an inactive overlay may
        // have been edited while another scene was on air.
        foreach(var row in layouts!) await Inspect(row);
        foreach(var row in layouts!)
        {
            if(!layers.TryGetValue(row.scene,out var layer) || layer.Original==layer.Expected) continue;
            if(!await SafeToRestore()) return;
            await Inspect(row);
            await Call(Request.SetSceneItemEnabled,new {
                sceneName=row.scene,sceneItemId=layer.Id,sceneItemEnabled=layer.Original
            });
            layer.Expected=layer.Original;
        }
        if(initial!=currentScene && await SafeToRestore())
            await Call(Request.SetCurrentProgramScene,new {sceneName=initial});
    }
}
