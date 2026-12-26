# 场景表演与角色表演记忆

`generate` 与 `context` 的编剧提示会要求在有明显情绪变化的场景中标注 `performance`。标注保存于 `plan.json`，可在 `review.md` 复核。已有剧本可以继续使用，导入的剧本也可为有需要的场景补充标注。

```json
{
  "id": "sc03",
  "performance": {
    "beat": "turn",
    "opening_emotion": "试探",
    "closing_emotion": "下定决心",
    "tension_start": 2,
    "tension_end": 4,
    "review_span": {"setup_segment": 1, "pivot_segment": 2, "response_segment": 3},
    "roles": [
      {"speaker": "narrator", "subtext": "让读者自己听出犹豫"},
      {"speaker": "keeper", "subtext": "下定决心但仍不愿施压", "continuity": "句尾收住，保持清晰的字头"}
    ]
  },
  "segments": [
    {"speaker": "narrator", "text": "守灯人等了一会儿。"},
    {"speaker": "keeper", "text": "我留下。", "delivery": {"action": "resolve", "focus": "留下", "effect": "emphasis"}},
    {"speaker": "narrator", "text": "旅人把行囊放回地上。"}
  ]
}
```

- `beat` 可用 `calm`、`rise`、`turn`、`climax` 或 `release`。首尾张力均用 1–5 级，首尾情绪用简短词语。`roles` 为实际发声角色记录各自的潜台词，可记录至多八个角色。
- 在需要听审因果变化的场景中，用 `review_span` 标出铺垫、转折、回应。三处是同场内严格递增的 1 起算段号，且可以隔着其他段落。已有剧本中的单个 `performance.pivot_segment` 继续有效。两者同时出现时，转折段号须一致。
- `continuity` 描述可复用的演绎习惯，如字头、语速、句尾或呼吸。当前情节的情绪根据原文演进。改发话人后，段落补丁会移除该场已经没有发声段落的角色备注。
- 场景备注用于编剧、复核和质检选段。语音请求仅使用对应段落的表演提示。对显式 `review_span`，转折段须有能通过 `s3-pro-free` 配置编译的 `delivery.action` 或 `focus` 与 `effect`，也可在 `performance.delivery_exception` 中用一行纯文本记录具体的编辑理由。使用 `focus` 与 `effect` 时，`focus` 必须是朗读文字中唯一出现的原样短语。S3 Pro Free 的动作包括承认 `admit`、回避 `deflect`、恳求 `plead`、恢复镇定 `recover`、坚定 `resolve` 和揭示 `reveal`。已有剧本的简短 `direction` 继续有效。在关键转折处加提示，保留其余台词自然的连贯感。
- 仅修改场景备注时，剧本 SHA 会记录这次改动。已经编译的请求与锁定音色 ID 保持一致，因而可复用已有音频缓存。

## 角色记忆的来源

角色记忆在准备剧本时从项目已有文件读取。每个当前相关角色至多取一条简短记忆，使用以下资料。

1. 当前有效的前章音频批准版本。编剧只取该角色最近一场记录的 `continuity`，并核对项目、章节、原文、Bible、音色锁，以及计划、run、音频与听审绑定。
2. 带原文证据的章节分析中的 `voice_profile`。本章只取明确标注 `as_of_line` 且早于当前片段起始行的快照。旧分析中没有时间标记的角色画像可用于后续章节。角色在近邻章节缺席时，可沿已批准 Bible 的角色引用回查最近的出场章。

`context.json` 的 `performance_memory` 条目保留角色、章节、依据与证据文件 SHA。记忆是此前的表演记录；当前片段的情绪仍由当前原文决定。已批准音频的时间边界以章节顺序为准。当前章的旧音频版本与未来章节均不参与记忆。资产或来源绑定失效时，跳过相应记忆；正式项目本身的 Bible 校验仍适用。

`previous_chapters` 控制跨章查找：取近期章节以及 Bible 角色索引中同等数量的最近出场章，为 `0` 时只取本章已发生的表演资料。所有记忆仍计入 `max_support_chars` 和 `max_prompt_chars`，单条过长或总预算不足时按完整条目省略。`max_support_chars=0` 可关闭记忆注入。

## 请求预演与质检选段

`validate` 和 `render` 使用实际编译器检查转折提示。`render --dry-run` 的 `artifacts.requests` 记录模型和请求 JSON。存在显式场景时，其中还保存当前计划 SHA 和 `delivery_trace`。每个锚点绑定到实际 run ID 和一段编译后的请求文字。偏移为 Unicode 字符下标，从 0 起算，左闭右开。转折处列出实际编译的动作前缀、局部效果或编辑例外。可通过 `artifacts.delivery_trace_review` 打开同一记录的 Markdown 说明。实际渲染在输出目录保存对应的 `requests.json` 与 `delivery-trace.md`。

`focus_runs(plan, manifest)` 优先选择高潮、转折、张力上升和情绪变化，每场最多选择一个目标，每章最多六个。显式 `review_span` 从实际时间线定位铺垫到回应所覆盖的连续 run，供机器质检审查完整窗口。旧剧本继续按明确转折段或表演提示选择单个 run，`strong` 强度提示可让没有场景备注的旧剧本进入选段。正式交付仍需完整听审。

## 离线查看

```bash
python tools/audiobook.py context --project examples/minimal/project.json --chapter arrival --start-line 1 --end-line 2
python tools/audiobook.py generate --project examples/minimal/project.json --chapter arrival --dry-run
python -m unittest discover -s tests -p test_scene_direction.py -v
```
