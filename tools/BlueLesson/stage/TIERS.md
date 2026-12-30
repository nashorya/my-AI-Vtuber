# 从夯到拉

投屏只显示夯、顶级、人上人、NPC、拉完了五档和图片。没有昵称、调试信息、字幕或声音。布局由你在 OBS 或直播姬里设置。榜单只在内存中保存，关闭控制页（单文件模式）或结束服务会清空。

## 直接试用

解压后用新版 Chrome 或 Edge 打开 `tier_screen.html`。完整彩排包内的文件在 `renderer/stage/`。点「载入示例」和「打开纯净屏」，允许弹窗。把弹出页全屏，采集这个窗口即可。保留原控制页用于操作。

- 图片可拖入、粘贴、批量选择。支持 PNG、JPEG、WebP。选择一张后点档位，或按 1 到 5 从上到下分档。
- 可直接把图拖进对应行，已上榜的图也能拖动改档。Delete 移除选中项，清空需要再点一次确认。最多 40 张。
- 脚本也能从控制页调用 `await window.tierScreen.call({action:"hide"})` 和 `await window.tierScreen.call({action:"show"})`。单文件模式不监听端口。

## OBS 浏览器源

本机服务和小双舞台二选一启动，默认都用 17653 端口。请先启动服务，再添加浏览器源。只监听本机回环地址，不需要公网端口。OBS 若先于服务启动，请刷新来源。

1. 手动控制时，Windows 双击 `Start-Tiers.cmd`，保留命令窗口。需要 Python 3.10 以上和带 WebP 支持的 Pillow，可用 `python -m pip install "Pillow>=9.1"` 安装。也可在脚本所在目录运行 `python tier_screen.py --open`，按 Ctrl+C 结束。
2. 在普通浏览器打开 [控制页](http://127.0.0.1:17653/control)，选底色，点「复制 OBS 地址」。
3. 在 OBS 添加「浏览器」源，建议 1280 × 720。使用直播姬时可用网页源或捕获纯净屏窗口。透明底需要支持透明的网页源。不要采集控制页。

| 底色 | 浏览器源网址 |
| --- | --- |
| 深色 | `http://127.0.0.1:17653/board` |
| 浅色 | `http://127.0.0.1:17653/board?theme=light` |
| 透明 | `http://127.0.0.1:17653/board?theme=glass` |

每个浏览器源分别选择底色。已经加进 OBS 的来源要换底色时，重新复制并更新该来源的网址。

## 由小双分档

使用完整开发包，在原有 `studio.py` 启动参数末尾加 `--tier-screen 17653`，或给工作站的本机舞台进程设置 `HER_STAGE_TIER_PORT=17653`。无需另开 Start-Tiers.cmd。该选项只提供独立的网页源，不会修改你的 OBS 场景。新版导播模式可把分档网页映射为 portrait 的可选来源，详见 [自主主持](AUTONOMY.md)。不使用导播模式时，旧版 `--obs` 仍检查专用空场景。

头像环节开始时出现榜单。报名头像经场控放行后，主持收到当前图片及可选档位，返回 `tier`。舞台在口播准备好后核对当前资格再放图。看不清可不分档。场控可以改档、移除或隐藏，不能从控制页插入新头像。本人发「撤回」或「不评了」会撤下自己的图。暂停和接管时隐藏，离开环节或急停时清空。公开画面不显示报名信息。

离线彩排沿用完整包 README 中的依赖与 PYTHONPATH。以下命令使用模拟报名、固定分档和撤回，不调用在线模型。先备好浏览器源，启动后刷新来源，约第 46 秒进入头像环节。

```sh
python renderer/stage/studio.py --demo demo --attention attention.json --out tier-take-01 --tier-screen 17653
```

## 从本机程序调用

手动服务支持 `POST /call`。以 PowerShell 为例，在当前目录放一张较小的 avatar.png 后运行以下代码。将脚本存为文件运行时，Windows PowerShell 5.1 请使用带 BOM 的 UTF-8。

```powershell
function Invoke-TierCommand([hashtable]$Command) {
    $body = [Text.Encoding]::UTF8.GetBytes(($Command | ConvertTo-Json -Compress))
    Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:17653/call' -Headers @{'X-Tier-Control'='1'} -ContentType 'application/json' -Body $body
}
$pic = [Convert]::ToBase64String([IO.File]::ReadAllBytes((Resolve-Path .\avatar.png).Path))
$item = Invoke-TierCommand @{action='rank';tier='顶级';image=$pic}
```

可分别执行下面的命令。图片参数接受静态 PNG、JPEG、WebP 的 Base64 或对应 Data URL，最大边长 4096，整个 JSON 不超过 1,500,000 字节。查询 `GET /state` 获取当前公开图片、档名和临时 ID。舞台模式的 `rank` 只供主持流程内部使用。

```powershell
Invoke-TierCommand @{action='move';id=$item.id;tier='夯'}
Invoke-TierCommand @{action='hide'}
Invoke-TierCommand @{action='show'}
Invoke-TierCommand @{action='remove';id=$item.id}
Invoke-TierCommand @{action='clear'}
```

## 参考图

参考了 [imba97 的深色五档图](https://github.com/imba97/h2l-ranking/blob/main/.github/screenshot/component.png) 和 [NFC666 的浅色五档图](https://github.com/NFC666/TierList-/blob/master/BestToGarbage/images/tier_lis.png)。榜单由 HTML 和 CSS 绘制，九张示例插图内嵌在网页内。运行时无需访问参考网站。
