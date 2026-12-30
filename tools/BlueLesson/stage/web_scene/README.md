# 小双的夜航 · Blue V3 浏览器场景预览

这是一份离线原型。AGY 的 Gemini Helium Low 提供了 night.html 中的两套排版与海港插画。默认使用新生成的手绘风静态夜港背景，保留原有矢量插画作对照。示例只播放随包的两段旧语音和表演，搭配模拟弹幕及画笔。素材由本机读取，不需要账号，不连接 B 站、OBS 或语音服务。不要公开托管包含私有模型贴图及录音的预览文件。

## 查看

用新版 Chrome 或 Edge 打开导出的 Night.html，需开启硬件加速并支持 WebGL 2 和 DecompressionStream。页面自动静音循环。点击画面或按空格切换声音。按 B 在手绘风和原矢量背景间切换，不影响播放位置。数字 1 回到杂谈，数字 2 跳到画画，P 显示或隐藏最近约两秒的帧数。右上角的时间为样片演示时间。19 秒 MP4 是逐帧导出，适合在手机直接观看。

- 开声音后，画面、口型、字幕和笔迹从同一条音轨的播放位置取样。静音时用单调时钟。遇到卡顿只绘制当前帧。
- 统计值计算不同的动作时间点提交给 WebGL 的频率，最高为每秒 24 次。丢失的采样点计为跳过，不能用于推断编码器、网络或观众端丢帧。
- 预览不会修改 Windows 启动脚本、OBS 场景或独立运行模式。实时事件传输、生产环境切换、Windows 显卡和 OBS 实测仍待接入。

## 数据与渲染

1. export_scene.py 读取演示录音及模型决策，使用既有 Rig 混合自然眨眼、视线和嘴型。画画沿用十笔画室的路径数据。标题、时钟和弹幕属于本地样例。
2. geometry.py 使用原生 Cubism 和 Blue 第九版形变生成动态顶点。每帧的位置独立可用，预览归档时才进行帧间差分和 gzip。浏览器初始化后即可随机跳转。扩展嘴唇、眼周阴影和眼泪保留原三角带。
3. webgl.js 将 4096 预览贴图、UV 和索引常驻本地。xy 为归一化 int16，扩展顶点为 float32。虹膜使用独立的眼白遮罩，睫毛在折叠时修正贴图 LOD。预览使用压缩的半尺寸贴图，细节与原 8K 可能略有差异。
4. stage.js 驱动 WebGL、文本与画笔，弹幕用 textContent 更新。画画时人物绘制区由 1152×1080 缩至 384×360。harbor-night.png 作为静态背景加载，独立于 WebGL 人物和 DOM 弹幕层。harbor.js 仅在第一次切换到矢量背景时生成星点和城市窗灯。HTML 的背景、音频、动作和贴图均已内嵌。

## 本地重建

在包含 Blue V3 的 Windows 直播包 kit 目录下，用既有 Python 3.12 依赖、ffmpeg（含 libwebp）和本机合法安装的 Cubism Core 运行。脚本和 BlueLesson 目录取自同一版本。源代码包只包含本次新增目录，编译需仓库中已有的 BlueLesson 和用户自己的 kit。指定 BLUE_CUBISM_CORE 为 DLL 的绝对路径。下例假定仓库位于用户目录下。

```powershell
$blue = "$HOME\my-AI-Vtuber\tools\BlueLesson"
$kit = "$HOME\XS-Voice-Local\kit"
$scene = "$blue\stage\web_scene"
$env:PYTHONPATH = "$blue\stage;$blue;$kit\renderer\stage;$kit\renderer;$kit"
Set-Location -LiteralPath $kit
py -3.12 "$scene\export_scene.py" $kit "$HOME\NightPreview"
py -3.12 "$scene\check_archive.py" "$HOME\NightPreview"
```

已有导出素材时加 --html-only 仅重建单页。浏览器验收脚本需要 Node.js 与 Playwright，设置 CHROME_BIN 可选择 Chromium 可执行文件。

```powershell
node "$scene\check_browser.cjs" "$HOME\NightPreview\Night.html"
```
