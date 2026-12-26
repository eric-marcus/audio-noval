# 机器音频质检

`machine-qc` 检查已完成的 v3 渲染，结果写入渲染目录的 `machine-reviews/`。回执绑定当前计划、原文、run、渲染清单和最终音频的 SHA-256。`pass` 表示本次所需的机器检查通过。`review` 表示存在待核实的问题或证据缺失。`fail` 表示检测到明确缺陷。正式交付的全长人工听审仍由 `listen-review` 和 `deliver` 管理。

| 检查 | 覆盖与证据 |
| --- | --- |
| FFmpeg | 解码整条最终音轨。记录实测时长、响度、真实峰值、削波样本数、静音区间及各 run 范围。静音阈值为 −50 dBFS，连续静音至少 0.25 秒才计入。run 内至少 80% 静音为明确缺陷，持续至少 0.75 秒的其他 run 内静音需要复核。场间的预设留白通过 run 边界与正文区分。|
| 本地 ASR | 按时间表从最终音频抽取每个 run，并对齐转写和剧本正文。回执保留转写、覆盖、词或字符范围以及漏读、增读、重复和替换。置信度至少 0.9、差异率达到 25% 且无歧义标记时才报告明确缺陷。其他差异需要复核。|
| Astra | 只复核选定的高优先级片段。每个片段携带真实混音、前后最多各一秒的声音、相邻台词和相关角色的表演设定。仅评情绪、氛围、递进、角色和戏剧表现。回执记录采样范围、音频秒数、评估结论和带时间的发现。|

只有整轨声学与逐段 ASR 均完整通过，才允许上传艺术片段。缺少转写命令、检测异常或待确认项均会拦截。明确可修问题先由自动制作定点重录。正式交付仍保留独立审查。

## 本地测量与内容校验

每个 run 记录接缝两侧的 PCM 样本跳变、40 毫秒窗口估算的基频分位数和转写单位数每秒。基频与语速供定位参考。启用 `AUDIOBOOK_VOICE_QC=1` 并安装 `requirements-qc.txt` 后，复用 Resemblyzer 声纹缓存。同一说话人至少有三段可用的两秒以上音频时，将每段与其余片段的中心比较。相似度低于 0.75 提示复核。短句和样本不足的角色不会生成相似度结论。

中文转写先归一简繁，按词组生成带声调的拼音。原文优先采用 S3 配置的 `compile.pronunciations`。同音、仅声调不同、词典词和常见拟声词的差异保留证据，交由复核。拼音来自文本推断，无法证明录音的实际读音。原文与原始转写仍保存在回执中。

## 本地转写

安装 `ffmpeg`、`ffprobe` 以及本地 `whisper-cli`，并准备可用的 whisper.cpp 模型文件。适配器读取本地文件，以 CPU 执行每个检测片段。`--language auto` 自动检测语种，中文项目可以传 `--language zh`。`--binary` 可指定已安装的 `whisper-cli` 路径。

```bash
python tools/audiobook.py machine-qc \
  --project books/my-book/project.json \
  --chapter chapter-001 \
  --run-dir artifacts/chapter-001/renders/example \
  --asr-command '["python", "tools/local_asr.py", "--model", "/models/ggml-base.bin", "--language", "zh", "{audio}"]'
```

也可以提供其他受信任的本地命令。`--asr-command` 接收 JSON 参数数组，程序直接执行数组中的命令。`{audio}` 替换成最终混音切片的临时 WAV 路径，省略时由程序追加。命令在 stdout 返回 UTF-8 转写，或返回含 `text` 和可选 `confidence`（0–1）的 JSON 对象。使用内置适配器时，按切片、适配器、识别程序和本地模型的内容哈希复用转写。同一章的未变片段可以直接复用；更换模型或识别参数会重新转写。

内置 whisper.cpp 适配器只返回转写文本。发现差异时保留原文和转写供复核，避免用识别错误触发自动重录。机审结论为 `review` 或 `fail` 时，命令返回 `partial`（退出码 3）。可从 `artifacts.machine_review` 打开明细。

## 按预算复核重点片段

`--astra-seconds` 默认为 0。设置正数后，选段根据场景的转折、高潮、张力、情绪变化及表演提示排序。系统按顺序使用额度，计算实际上传的 WAV 秒数，并复用相同音频与评估上下文的有效回执。缺少额度的选段标为待复核。账号认证、服务限流或额度耗尽时暂停尚未调用的片段。

单章采样与局部复听另受[项目累计预算](EXECUTION_CONTROL.md)限制。

指定 `--astra-seconds 30` 可授权至多上传 30 秒。官方端点凭据可用 `OPENAI_API_KEY` 或 `ASTRA_API_KEY` 注入。自定义 HTTPS API 地址通过 `ASTRA_BASE_URL` 指定，并使用独立的 `ASTRA_API_KEY`。Astra 输入是章节音频及对应剧本窗。回执保存覆盖范围和判断依据，临时 WAV 在检查结束后删除。
