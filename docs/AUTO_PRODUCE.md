# 多章候选制作与局部重录

[场景表演与返工](PERFORMANCE_PRODUCTION.md)说明新剧本的意图审批、合成边界、可选试录、盲听观察和逐场验收。

`auto-produce` 从已复核的剧本开始。按指定顺序渲染候选、核听重点片段、对明确可重录的问题单独返工，并保留相对更好的整章候选和全部证据。正式批准、回滚和交付沿用原有流程。测试模式的章节范围和用途继续受限。

## 先完成剧本

1. 用章节分析生成角色画像。需要选声时，查询公共目录，先试镜再按同场辨识度合选。[选声与试演](CASTING.md)
2. 在 `generate` 中用 `--resume-chunks` 保存校验通过的分块。原始批量编剧自动开启此功能。续跑须使用同一书、原文、引擎设置、工作票和整组提示。已完成的分块重新校验后复用。独立生成时省略该参数可以重新编写。批量返工仍只编辑指定范围。
3. 核对原文、发话人、情绪走向、关键句和选声。已登记在生产批次中的剧本需要通过该任务的 `batch-review`。独立正式剧本通过 `review --director --note` 记录具名决定。预演与执行共用直接渲染的审批校验，合同绑定每章导演记录。剧本或渲染配置变化后须重新复核，已归批章节保持原归属。[场景表演](SCENE_DIRECTION.md)

项目 Fish 渲染在开始合成前独立核对费用预留。每次预留绑定项目、章节、剧本、导演批准、参数、请求清单和新增 take 数，整组只能领取一次。已归入自动制作的剧本请用原批次续跑。仅凭导演批准直接调用底层渲染无法合成。确定未发出的请求释放预留，可能已发送的请求需先核销。审批或预算有变化时按[预算变更](EXECUTION_CONTROL.md#预算变更)处理。

## 预演与批准

下例以当前云环境的中文 Whisper 路径为例。其他环境安装 whisper.cpp 并改为本机的可执行文件和模型路径。只传入自己信任的程序。ASR 按参数数组直接运行，不解析 shell 语法。

```bash
cd /workspace/audio-noval
source .venv/bin/activate
project=books/my-book/project.json
asr='[".venv/bin/python","tools/local_asr.py","--binary","/workspace/audio-tools/whisper/whisper-cli","--model","/workspace/audio-tools/whisper/ggml-small-q5_1.bin","--language","zh"]'
job=(python tools/audiobook.py auto-produce --project "$project"
     --chapter chapter-001 --chapter chapter-002 --asr-command "$asr"
     --max-syntheses 120 --max-redos 2 --gemini-seconds 0)
"${job[@]}"
```

预演逐章返回 `metrics.preview` 的请求文件、当前待合成数和重点听审位置。核对 `artifacts.contract` 中每章的原文绑定剧本 SHA、基线、请求键、已确认的试听选择与整批限额。确认预演后执行同一命令，附上 `metrics.batch_sha256`。

```bash
"${job[@]}" --approved-batch-sha256 "$reviewed_batch_sha"
```

- `--max-syntheses` 为本批所有章节合计可新合成的 take 数，默认 0。仅使用 Fish `s3-pro-free`。该数包含局部重录，每次合成只尝试一次。已有缓存不占新合成数。
- `--max-redos` 为每章额外重录轮数，默认 1，每轮只重录一个有明确证据的 run。整批按章节顺序使用预算。每个 run 跨批次最多两次自动重录，超限保留未解决记录。
- `--gemini-seconds` 为整批新上传音频的累计秒数，含复听，含片段前后文，默认 0。经授权才增大此值。仅在筛出的高潮、转折、递进等位置使用 Gemini Flash。未覆盖的重点位置留待复核。试镜评分有单独限额。API 的文本输入与模型输出另行计费，这些参数与 Codex 工作空间 credits 分开。
- 未指定 ASR 时保留待复核状态。单独检查已渲染文件用 `machine-qc --project "$project" --chapter chapter-001 --run-dir "$run_dir" --asr-command "$asr"`，在命令前加 `python tools/audiobook.py`。[机器质检](MACHINE_QUALITY.md)

审批契约 v3 绑定[预算策略与声纹选项](EXECUTION_CONTROL.md)。升级后先重新预演并确认新摘要。旧审批不能授权新批次。

## 选择、暂停与续跑

运行时为项目加独占锁。批次保存在输出目录 `auto-production/<批次 SHA>/` 下。读取 `progress.json` 的 `chapters`，其中 `candidate` 是推荐听审的渲染目录，`evidence` 是机审报告引用，`attempts` 记录所有成功渲染及评测。明确的局部缺陷才会发起新一轮。已晋升的试听选择受保护，未变动位置固定沿用原 take。按整章机审状态、严重问题数、总问题数依次比较，同分保留旧候选。技术失败与不确定的转写需要复核。

缺少证据或仍有问题时返回 `partial`（退出码 3）。调用异常、限流等阻塞时查看错误及进度文件。完成音频后先保存路径再评测，外部调用前预留用量。恢复后使用完全相同的命令和审批摘要，核对已完成的音频、报告及检查点，再从未完成处继续。突然中断可能留下已预留但未使用的量，系统保守计入限额。改变输入、预算或基线会产生新的审批摘要和新的批次预算，不能借此自动重置用户的总授权。替换已批准的基线内容需要显式指定范围，沿用单章修订工具。[多轮打磨](REVISIONS.md)

机审报告与人工听审分开存放。推荐候选仍须经过全长听审和版本验收才能正式交付。[制作质量](PRODUCTION_QUALITY.md)


## 批次授权与中断处理

先核对[执行预算](EXECUTION_CONTROL.md)。批次调用数默认 20，供应商费用上限默认零。使用 `--max-model-calls` 和 `--max-provider-microusd` 指定更具体的授权。审批后不可更换模型和端点。遇到结果不明的调用先查账本和供应商回执，确认后再续跑。
