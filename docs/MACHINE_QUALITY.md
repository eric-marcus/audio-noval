# 机器音频质检

`machine-qc` 检查已完成的 v3 渲染，结果写入渲染目录的 `machine-reviews/`。回执绑定当前计划、原文、run、渲染清单和最终音频的 SHA-256。`pass` 表示本次所需的机器检查通过。`review` 表示存在待核实的问题或证据缺失。`fail` 表示检测到明确缺陷。正式交付的全长人工听审仍由 `listen-review` 和 `deliver` 管理。

| 检查 | 覆盖与证据 |
| --- | --- |
| FFmpeg | 解码整条最终音轨。记录实测时长、响度、真实峰值、削波样本数、静音区间及各 run 范围。静音阈值为 −50 dBFS，连续静音至少 0.25 秒才计入。run 内至少 80% 静音为明确缺陷，持续至少 0.75 秒的其他 run 内静音需要复核。场间的预设留白通过 run 边界与正文区分。|
| 本地 ASR | 按时间表从最终音频抽取每个 run，并对齐转写和剧本正文。回执保留转写、覆盖、词或字符范围以及漏读、增读、重复和替换。具备至少 0.9 置信度且差异率达到 25% 的转写发出明确缺陷。其他差异需要复核。|
| Astra | 只复核选定的高优先级片段。每个片段携带真实混音、最多前后各一秒的声音及相邻台词、发音词典和相关角色的表演设定。回执记录采样范围、音频秒数、评估结论和带时间的发现。|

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

指定 `--astra-seconds 30` 可授权至多上传 30 秒。官方端点凭据可用 `OPENAI_API_KEY` 或 `ASTRA_API_KEY` 注入。自定义 HTTPS API 地址通过 `ASTRA_BASE_URL` 指定，并使用独立的 `ASTRA_API_KEY`。Astra 输入是章节音频及对应剧本窗。回执保存覆盖范围和判断依据，临时 WAV 在检查结束后删除。
