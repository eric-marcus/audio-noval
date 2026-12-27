# 从声音剧本到听审返工

这条流程使用[前三轮听审证据](ROUND3_RESULTS.md)。第一、二轮保留汇总，第三轮可用 `listening-baseline` 在本机核对原票、录音与复听映射。五项局部候选来自四个单句场景，未测 A/D，也没有跨音色或整章收益结论。启用流程无需重做实验。

## 1. 先写戏，再定合成方法

中文严格 S3 的新自动剧本中，`turn`、`climax` 要有完整的 `review_span`。每个声明的窗口都要写 `performance.intent`。铺垫、转折、回应要在同一场内按顺序定位。遇到上下文不足，先调整取材窗口，不虚构回应。普通句保持自然读法，语气词开关沿用原项目授权。

以下为场景内的 `performance` 示例。前三段由同一旁白朗读，第二段转入新发现。

```json
{
  "beat": "turn", "opening_emotion": "平静", "closing_emotion": "戒备",
  "tension_start": 1, "tension_end": 3,
  "intent": {
    "task": "reveal", "goal": "让听众和人物在同一刻发现异常",
    "audible": "前一句平稳，发现时停一拍，后一句收紧",
    "avoid": "铺垫时提前惊叫，或在回应中恢复轻松"
  },
  "review_span": {"setup_segment": 1, "pivot_segment": 2, "response_segment": 3},
  "delivery_exception": "当前旁白没有已核实的惊讶控制，用分句和留白保留克制",
  "boundaries": [{"before_segment": 2, "kind": "turn", "gap_ms": 320}]
}
```

任务名优先选 `pressure`、`urgent_question`、`danger`、`comfort`、`bad_news`、`warmth`。旁白可选 `objective`、`perception`、`suspense`、`action`、`reveal`、`aftermath`。其余可用 `other`。自定义名称可供本场复核，不进入后续编剧提示。旁白类别尚无第三轮直接对照。

`boundaries` 可省略。每场最多 12 处，段号从 2 开始且不得重复。每项选择反应留白 `reaction`、心理转折 `turn` 或节奏变化 `pace`，以 40 至 1500 毫秒指定该接缝插入的静音时长，替换原默认间隔。相同说话人也会在此处分开合成。自然气口仍可能令听感上的停顿更长。修改间隔复用匹配的语音素材，新增或移除切点可能改变合成请求。预演核对 `boundary_before`、`timing_changes` 和 `delivery_trace`。指令与自然读法例外互斥，导演备注不会作为台词提交。

`validate` 和 `render --dry-run` 的 `metrics.performance_checklist` 显示需复核的场景。独立审批在 Review 顶层填写下列字段，批次审批写入相应的 `chapters[]`。每个有意图的场景恰好一条。以下为示例，实际审核必须对照原文、音色能力与预演请求。

```json
{"performance_checks":[{"scene":"sc01","story":"人物此时刚发现异常","audibility":"听众应在第二句才感到戒备","execution":"同声切分，核对 320 毫秒留白，无额外控制"}]}
```

已有无意图的剧本保留原审批路径。改台词、控制、意图或停顿必须以新剧本 SHA 重新审批。局部补丁只接收目标段的只读表演意图。调整场景结构需按新稿重新复核。

## 2. 选择性追加关键录音

默认额外合成为零。需要试录时，给已有 `auto-produce` 预演加 `--extra-take-percent 10` 等整数百分比，范围 0 至 15。整批上限向下取整，9 个请求的 10% 为 0，15% 为 1。仅已声明完整窗口的高潮、转折可入选，优先高潮。试跑和已锁片段不参与。先完成各章基础制作和必要技术修复，再为有余量的转折各追加至多一版。受整批合成、每章重录和迁移历史共同限制。修改比例需重新预演，不能通过迁移增加上限。

预演后以同一参数与已获准的 `--approved-batch-sha256` 执行。技术检查通过后，在 `metrics.chapters` 中查对应 `extra_takes` 的 `packet`，只向评审提供该目录的匿名 A/B 音频和场景信息。两边均取自最终混音的完整连续窗口。禁止向评审发送进度文件中的答案映射。

如需模型盲听，在预演及执行同时显式指定 `--observe-extra-takes` 并授权 `--gemini-seconds`。仅原版已有有效盲听观察且追加版具备完整窗口时使用剩余额度。复用原版观察，新增请求只含追加版的 WAV 和固定听音要求。核对两边音频哈希后，`observation.handoff` 供 Codex 对照。授权、失败停机和缓存沿用原规则。额度不足、缺少时间依据或回执不符时保留待复核状态。不得据此自动选择原版。

具名评审以实际听音或充分的匿名观察为依据，将如下文件置于项目目录，沿用该已审批批次参数，追加 `--extra-take-decisions decisions.json`。选择 `A`、`B` 或 `reject_both`。选择理由须说明具体可听差异。缺证据时暂不提交。

```json
{"decisions":[{"packet_sha256":"填写 packet 的实际 SHA-256","choice":"reject_both","reviewer":"填写评审者","note":"两版均在揭示前提前加重，退回编剧检查铺垫"}]}
```

拒绝两版保留未解决项。全部选定后复用缓存重拼并做技术检查。选择动作不晋升，也不替代对新混音的最终听审。

## 3. 三级检查与返工

- L1 检查整轨、削波、接缝、静音和声明间隔。时间线与声明的间隔相差超过 2 毫秒时复核拼接。同声相邻片段出现显著音高或电平跳变只作提示。
- L2 保留本地 ASR 和脚本对齐。相同角色在足够多的清晰片段中出现语速离群时记录 `local_risks`。单个启发式风险不会自动拒收或重录。云端不安装本地情绪模型。
- L3 在本地检查完整通过且有授权时才上传。优先完整转折窗口。新中文意图剧本有剩余抽检位置时补长旁白及按原文哈希稳定抽取的普通片段，沿用总片数和秒数上限。完整窗口装不下就记录证据不足。普通片段沿用既有场景评价。意图窗口只传 WAV 和固定观察要求，模型描述声音、时间与不确定性。观察不接收答案、控制标签或导演预期。

Codex 阅读报告里的 `codex_review.intent_reviews`、`local_risks` 和技术结果。按听到的事实与期望的差距决定保留 `keep`、改写 `rewrite`、调节奏 `retime`、重录 `retake`、复核选声 `recast` 或暂缓 `defer`。同一错误反复出现时先查剧本、音色和拼接。完整机器报告由 `machine-qc` 生成，路径与摘要分别见 `artifacts.machine_review` 和 `metrics.machine_report_sha256`。

```json
{
  "report":{"path":"项目相对路径","sha256":"实际报告 SHA-256"},
  "reviewer":"Codex",
  "scenes":[{"scene":"sc01","route":"retime","moment":1,"reason":"第一处观察显示发现前后没有呼吸空间，核对接缝与台词边界"}]
}
```

用 `machine-qc --project "$project" --chapter "$chapter" --run-dir "$run" --codex-review disposition.json` 离线登记。覆盖所有声明意图的场景，每项引用从 1 开始的观察编号。观察时间相对片段起点。技术未通过或缺观察时只能填 `defer` 和 `moment: null`。登记不调用模型、不触发重录。任何未保留项返回 `partial`。

## 4. 正式验收和能力积累

`quality-template` 给出 `performance_windows` 和待填的 `scene_outcomes`。逐场记录 `fit` 与 `evidence`。可使用 `pass`、`fail`、`uncertain` 或保留 `pending`。非待办判断须有完整窗口听审覆盖。正式批准仍要求八维全长听审、精确版本和所有声明意图的窗口通过。

`listen-review` 为匹配条件的中文 S3 项目保存具名的正反观察。按音色、模型、语言、请求与编译版本隔离，重复窗口去重，互相矛盾的判断标为不确定。本地观察只回传受限的任务名、角色与读法风险，不将听审原话写入编剧提示。用 `control-library --project "$project" --speaker "$speaker"` 查看 `metrics.scene_library`。同一控制在其他项目是否可用，仍需独立能力表授权。本地场景结果不会自动跨书共享。

停用时保持额外 Take 比例为零，省略模型观察开关。要恢复旧成品，按原 `revision-rollback` 选择已接受版本，保留历史证据和账本。
