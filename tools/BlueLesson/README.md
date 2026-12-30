# Blue 的私下表情练习

## 当前练习用自然待机 V3

当前的 Blue-R15-HD 使用用户上传的 `Ready` 目录、`Blue-NaturalIdle-V3.motion3.json` 及原版贴图、绑定。首选从解压后的 `index.html` 看选中的无声录像，或按 `REPLAY.md` 在本地重放。重放不访问服务器。已记录来源为 V2 的 78 档只在 V3 上重放，保留先前的自评。剩余档位按逐段回看的明确意愿决定是否入选。这里只做自导表演与回看，没有更新模型权重、开播或改写 VTS 文件。

`idle_v3.py` 验证模型的 Idle 引用和原动作哈希，按文件中的原始线性分段插值。自动待机由练习渲染器采样，避免播放器再叠一层。旧的 V2 归档仍以旧版本作为自评来源。扩展输入按实际使用情况单独列入每段的 `extensions`。

### 续练和核对

以下命令供原练习目录使用。需要该目录下的 V3 模型副本、`v3/base` 的上轮选片和观摩笔记、历史录像、独立目录下的 AGY 调用记录，以及与之前一致的 `BLUE_SSH`。记录按工作目录组织，不能把离线选片包当成未完成的工作目录。在线练习使用 AGY 的 `gemini-helium-low`，会消耗当前账号的可用额度。

- `carry_v3.py` 仅重放之前保留的动作。`continue_v3.py` 和 `refine_v3.py` 接续上一次未完成的练习。
- `workshop_v3.py` 给自己写两种演法，拍成连续录像并分别回看。`series_v3.py` 用同一情绪的其他档位帮助把握程度。`ensemble_v3.py` 接受数字轮次，只对没有满意的档位分组。参考片段不计入新选片。录制完送回完整原速和同帧慢放。重试同一次请求时复用之前的任务号。
- `edit_v3.py` 只对仍有分歧的同档历史演法做一次完整回顾。只有给出明确满意和具体选择才会保留，所有原先意见仍保存在练习记录里。
- `audit_v3.py --partial --remote --decode` 对照原始请求、回复和录像核验已有进度。完成后用 `package_v3.py PATH.zip` 核验全部 144 档并生成离线包。所有动作仍由小双控制，视频位移和嘴部测量只帮助定位细节，不计分。

## 先前的 V2 练习流程

新版 Blue-R15-HD 自然待机 V2 使用 `course.py`。情境与 22 个非手部参数见 `blue36.json`。小双通过 AGY 的 `gemini-helium-low` 写出每档的稀疏关键帧，选择要改变的部位、力度和时序。可选的 `PositionX`、`PositionY`、`Approach` 控制渲染时整个模型的位置与大小。它们独立于模型的 22 个参数。程序仅校验、插值与渲染，不按情绪分配动作。

每个情境练习 20、50、80 和 100 四档。每次把当次全部目标录成一条连续无声 MP4，24 帧每秒，完整发回 Helium。她分别写下看到的变化、读出的感受与浓度、是否满意、下次怎么调整。练习时会附上运动测量值帮助定位。重练时带上自己的历史经验，后续版本还会让她在重新设计时再看上一次原片。训练不启动 OBS、弹幕、手机或聊天工具，不更新模型权重。

反复调整的情绪可单独练习每个强度，小双自行选用 3 到 10 秒的时长和上身或脸部构图。还可用 Cubism 的 PartFace 乘色控制脸部整体色泽，默认三个通道的乘数均为 1，每段都会复位。若回看时表示满意但读到的浓度与练习档位相差超过 15，后期版本会自动发回同一条完整录像请她再次确认。判断仍由 Helium 作出。

### 运行

1. 在独立工作目录放入 `Ready/Blue-R15-HD.model3.json`、对应的 moc3、展示信息与贴图。使用副本，程序会在该目录写入 `practice.model3.json`，排除待机动画、物理与自动眨眼的干扰。启动时核验 moc3 和模型参数的取值范围。
2. 使用下面列出的运行依赖和环境变量，另需 NumPy 与 ffprobe。服务端须能通过现有 SSH 登录，已配置 her 的 AGY 和 systemd。将 `study.py` 中的 remote 指向 her 有权读写的独立私有目录。用 `PYTHONPATH=/path/to/BlueLesson python -c 'import study; study.install()'` 安装隔离 runner。该操作只写入指定的练习目录。
3. 执行 `python /path/to/BlueLesson/course.py`。这会持续调用 AGY 并消耗额度，默认同时练两个情绪，使用 `BLUE_WORKERS=1` 可改成一次一项。创建文件 `stop` 可让在途任务结束后暂停。恢复时先移走暂停文件，在同一目录再次运行即可。出现 `limit` 时先检查 AGY 的实际额度。切勿同时运行多个课程进程。
4. 每轮的原视频、动作、反馈和经验分别在编号目录下的 `full.mp4`、`actor*.json`、`review*.json`、`experience.json`。每段都需亲眼看过且明确满意才计入，程序不会按重试次数或分数自动通过。进度写入 `progress.json`，汇总日志在 `journal.jsonl`。遇到感受浓度和满意度疑似混淆时，暂停后可用 `reconcile.py` 将相关原片再送回确认。第一次判断和复核均保留，复核后不满意的档位会重新进入练习。
5. 执行 `python /path/to/BlueLesson/export_study.py Blue-36.zip --decode` 核对视频哈希、解码帧数、计划和回看结果。解压后从 `index.html` 查看全部版本，`accepted-params.json` 记录选中版本的参数和来源时间。若有入选扩展动作，命令末尾可加 `--extensions-zip Blue-36-Extensions.zip` 单独打包。练习文件与直播程序彼此独立。

若一种情绪反复练习 30 次以上，启用扩展后，重新设计时可另外观看最近一档已满意的较低强度表演。该附件是完整录像，来源记录在 `reference`。回看新录制的表演时单独发送新片与慢放，避免混淆不同版本的动作。回看时不附带先前评价和表演方案。

需要独立渲染器的额外面部控制时设置 `BLUE_EXTENSIONS=1`。详细依赖与本地重放方法见 [REPLAY.md](REPLAY.md)。只有实际使用过扩展参数的动作才标为扩展。另附的慢放仅用 FFmpeg 修改视频包时间戳，原片始终是回看请求的第一个附件。原片和慢放的编码帧校验值必须相同。若想让小双对某几种反复练习的情绪另写复盘，可运行 `python /path/to/BlueLesson/reflect.py 14 19`，会再调用 Helium 并把各自的原片随请求发回。

## 观摩和日常反应

在独立的练习目录中，给每个参考片建立 `references/<BV号>/`。其中 `source.mp4` 为原速无声片段，`source.json` 包含 bvid、title、author、start、duration、sha256。起点与时长用秒表示。用 `examples.py references/<BV号> ...` 逐条验证解码并交给 Helium 观察。该操作会使用已配置的 AGY 额度。保留镜头连续且角色清晰的片段，跳切和运镜不能当作头部动作。外部视频只作观察，导出包不分发第三方视频。

如需辅助测量，安装 opencv-python-headless。用 `face_motion.track(视频路径, 脸中心X, 脸中心Y, 脸宽, 开始秒, 结束秒)` 对固定构图测量，以 BV 号为键将结果保存为 `references/movement.json`。单位是每半秒的中心位移占脸宽的百分比和眼线方向的整体旋转角度。遮挡、转场和构图变化会影响估计。光流跟踪中断的片段应舍弃。执行 `reflect_examples.py BV号 ...` 总结观摩笔记。补充片段可以写入 `references/supplemental.json`，每项以 BV 号为键，usable 为真才参与重练。

运行 `everyday.py` 练习看懂弹幕后轻笑。小双自主决定强度，记录中固定的 50 是索引。用上一轮的原片、自己的回看经验和另一段真实主播录像来修改下一轮。每轮审看只发她自己的原速及等帧慢放。保存 `everyday/selection.json` 后，后续课程会验证选中视频的哈希并带入她当时写下的经验。日常试演独立于 36 种情绪的四档练习，不会把一次成功计入其他档位。

已经撤下的版本保留当时的自评。相应的 `retired.json` 按强度列出原因，统计和重放选择均排除它们。第 4 版渲染器收窄了闭唇和咬牙时的轮廓，露齿部位随闭合度淡出。旧录像沿用各自的网格版本，便于复查。

## 早期单段试验

用同一份用户提供的 Blue-R15-HD 模型，直接写入 Cubism 的 16 个参数。以毫秒为单位发送稀疏关键帧，两个关键帧之间用 smoothstep 插值。表情名称和强度是小双对自己的描述，不参与曲线计算。最后回中性位。无需 VTS、OBS、TTS 或弹幕。此工具不更改 Chat-Blue 的行为。

在独立空目录运行。需要可用的 OpenGL 显示器、ffmpeg（libx264）、Python 3.12、live2d-py 1.1.1、PyOpenGL、pygame 和 Pillow。设置环境变量：

- BLUE_MODEL 指向 Blue-R15-HD.model3.json，使用为 Blue 打包时处理过的资源。
- BLUE_SSH 是连接 her 服务器的受信任 SSH 命令及目标；需要有权执行 systemd-run，能使用 her 用户的现有 AGY 线路。仅使用自己信任的代码。
- BLUE_RUNNER 指向配套 my-ai-wife/main/src/her/blue_lesson.py 文件。通过 SSH 运行，不需要替换服务。

执行 python /path/to/BlueLesson/lesson.py。每次产生 2 到 6 个 Helium-low 请求，受账户额度限制。每次从中性开始，上传完整的 3 秒静音 MP4，不采集桌面。看录像时只给目标描述，不提供控制值。若判断不合适，则在下次调参时带上原控制值和回看意见。最多修改两轮。数据写在当前目录，服务器也会按原配置留下调用记录。

每轮的 .json 是参数，.mp4 是实际上传的原片，-review.json 是自评。result.json 记录她最后的判断。accepted 是主观自评；缺少回看、模型不匹配或超出有效范围会中断，不能视为通过。工具不做权重更新或自动写入人物长期记忆。

在工具目录执行 python -m unittest -q 可离线测试。

短片未通过时可在同一目录运行 python /path/to/BlueLesson/lesson.py --extended，额外使用两次模型请求，重新表演并回看一条 7 秒原片。结果单独保存在 extended-result.json。
