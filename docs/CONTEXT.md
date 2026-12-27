# 精简 Bible 与有预算的编剧上下文

资料按原文、章节分析、卷级分析独立保存；Bible 维护制作设定、已确认音色、别名和疑问处置，并以路径及 SHA 引用分析。**摘要没有替代原文，编剧也不会接收整份 Bible 或所有总结。**

新编译产物为 Bible v1.1。`chapters/volumes` 的值只有 `path/sha256`，角色通过 `profile_refs` 指向独立分析，不再复制整条人物弧光和章节摘要。可读的 `FINAL_BIBLE.md` 是设定与资料索引；详细情绪起伏、关系和知情变化保留在章节/卷级 JSON。旧版内嵌 Bible v1 仍可读取，不会被自动改写成新版本或使原批准静默失效。

## 每次编剧拿到什么

必需输入是当前原文片段、相关角色规范名/实际出现的别名、全局制作规则和命中的专项规则。音色 ID 由后端按已确认配置填入，不浪费模型上下文反复传输。

总导演 V3 在当前行有审定指令时，[分场说戏](DIRECTOR_READING.md)的 `scene_direction` 优先进入 `SUPPORT`，覆盖该行的规则式 `local_direction`。同一窗口内其余连续行仍可收到各自的节奏和衔接提示。这些指令受补充和整体预算共同约束。装不下时会要求缩小原文窗口或精简指令后重新审批，不会静默丢弃。编剧和局部返工使用相同规则。

剩余空间按以下顺序装入可选补充，超限时省略完整条目并记录数量。

1. 有导演总纲时，优先取在场人物已确立的性格、说话习惯、面向当前对象的语气，以及首条关系和知情事实。
2. 当前相关人物最近可用的简短状态快照和已确认声音描述。
3. 已审定的固定局部提示、没有分场指令的原文行上的规则式指导，以及证据范围完全位于片段内的情绪和张力。
4. 已验收的表演记忆和当前片段之前的少量原文。
5. 其余知情事实与关系逐条装入。

不会默认注入整章摘要、整卷梗概、全书伏笔兑现表、所有角色、所有别名或 `project.context` 中未标明时间位置的全局背景。完整资料仍在原文件中，可沿回执引用再查。

审核时用章节、情节节点 ID、行号和说话人定位指令。编剧只接收窗口内的公开字段。需要检查特定场景时，指定该场原文的起止行即可。

## 时间边界

新批准产物进一步采用 Bible v1.2：音色锁外置为姓名索引与逐角色文件，当前操作只读取用到的声音资料。详细用法与精品听审流程见 [PRODUCTION_QUALITY.md](PRODUCTION_QUALITY.md)。

Analysis v1.1 的人物条目可包含 `as_of_line`：该条 `state_after/relationships/knowledge` 截至哪一行成立。一个角色发生变化时可有多条快照，支持证据不能晚于该时间点。

编写从 L30 开始的片段，只能用 `as_of_line < 30` 的本章状态。默认回看紧邻的 1 个已完成章节。有导演总纲且允许回看时，还会查当前角色最近一次出场的已完成章节。角色的旧版全章状态只能在该章结束后的编剧任务使用。当前章节没有时间标记的旧分析不会被当作即时知情状态注入。

情绪提示按证据所在行应用，不会把章末情绪当成章首状态；原文位置后的分析条目、未来章节内容及全章结局摘要均不进入提示。原文中的回忆、倒叙和人物是否真的获知某条事实仍需人工核对，行号边界本身不证明语义正确。

## 总导演的局部表演提示

在 `outline-review` 输入的 `performance_guidance` 数组中可人工选填局部提示。每条使用证据清单的一项 `citations` ID，并填写其唯一章节与完整行范围。例如，证据 `0123456789abcdef0123` 若只引用 `arrival` 的 L2，可填写：

```json
{"chapter_id":"arrival","start_line":2,"end_line":2,"evidence":"0123456789abcdef0123","cue":"brief_pause"}
```

`cue` 可选 `measured_pace`（均匀节奏）、`quicker_phrasing`（稍加快语流）、`brief_pause`（短停顿）、`gentle_emphasis`（轻重音）、`light_breath`（轻呼吸）或 `clear_articulation`（清晰咬字）。还可按原文节拍选择 `hold_back`（表面平稳，重音处露出压力）、`build_pressure`（逐步收紧间隔）、`break_composure`（平稳开场，局部打破节奏）和 `quiet_response`（留出反应时间，低声回应）。这些是给编剧的演法，实际合成仍受音色能力清单约束。审定后，提示随 V3 总纲及 Final Bible 的 SHA 绑定保存。旧审定稿可省略该字段。

编剧仅在当前 `SOURCE` 完整覆盖提示行范围时收到固定表演用语与行号。前置相邻原文、部分重叠的窗口或其他章节均不会触发该提示。固定提示不携带证据 ID、书级主题、剧情推断或审定备注。单独审核的分场指令允许公开的自由文本。若两者冲突，编剧按具体台词的分场指令处理。局部提示计入两项上下文预算，超限按 `director_performance` 记录省略数。

## 预算配置

`project.json` 可配置：

```json
{
  "context_budget": {
    "max_prompt_chars": 12000,
    "max_support_chars": 3000,
    "previous_chapters": 1,
    "neighbor_lines": 2,
    "max_references": 6,
    "max_lookup_chars": 4000
  }
}
```

`max_prompt_chars` 检查**序列化后的完整编剧提示**，包括原文、规则、角色和补充资料；`max_support_chars` 另限补充资料。这里按 Unicode 字符计算，不宣称是精确 token 数，也不包含模型 CLI 自行添加的系统提示或工具定义。

- 不会静默删除或截断必需的原文、全局规则和命中的专项规则。它们本身超限时，在调用模型前报错，要求减少 `--chunk-chars`、精简规则或显式调整预算。
- 分块保留原文字符、空白、重复段落和行号，不重叠。单行超过 `--chunk-chars` 时会报错，不擅自切断该行；可按句读明确拆行后重做来源分析，或显式调整分块与提示预算。
- `max_support_chars=0` 可关闭所有可选补充，必需规则继续生效。
- 预算与回看长度属于取用策略，调整它们不要求重选音色或重批 Bible；原文、分析和已确认制作规则的改动仍遵循版本失效规则。

## 将长规则拆成相关规则

全局 `rules` 应保留简短且全书适用的制作约束。专项内容用 `scoped_rules`：

```json
{
  "scoped_rules": [
    {"id": "harbor-term", "terms": ["harbor"], "text": "保留该专名的既定拼写。"},
    {"id": "keeper-style", "speakers": ["keeper"], "text": "该角色语气克制，不额外添加夸张感叹。"},
    {"id": "arrival-style", "chapter_ids": ["arrival"], "text": "维持本章安静的开场节奏。"}
  ]
}
```

任一 `terms/speakers/chapter_ids` 条件命中即选用；命中后属于必需规则，不因补充预算不足而丢弃。新增或修改专项规则会使已确认 Bible 失效，需要复核后重新确认。不要继续把整个故事梗概塞进全局 `rules` 来绕过时间边界。

## 检查与回查

```bash
# 展示与实际生成相同的输入选择，不调用模型
python tools/audiobook.py context --project examples/minimal/project.json --chapter arrival --start-line 1 --end-line 2

# 定向回查原文，不需要先有已确认 Bible，也不调用模型
python tools/audiobook.py lookup --project examples/minimal/project.json --chapter arrival --start-line 2 --end-line 2

# 检查整章每个实际分块的输入
python tools/audiobook.py generate --project examples/minimal/project.json --chapter arrival --dry-run
```

`context` 生成 `prompt.txt/context.json`；`generate` 的每块保存 `chunk-NNN.txt/chunk-NNN.context.json`，真实模型调用与预演都留存。Context v1 记录原文范围和 SHA、Bible SHA、实际字符数、预算、选中的资料、按类别统计的省略数、回查路径和提示 SHA。省略项不会触发付费重试或自动扩容。

`lookup` 返回指定范围的原文及来源 SHA；超出 `max_lookup_chars` 时要求缩小范围。现在的模型传输不提供自动工具调用，回查是显式的 CLI 操作，不会自动把整章资料补进后续模型请求。
