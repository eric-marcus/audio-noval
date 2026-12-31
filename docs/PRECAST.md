# 实验性离线 PRECAST

`tools/precast.py` 从已独立接纳的原生导演章节提取逐字骨架，再接收可选意图补丁。它只写项目 `artifacts/precast/` 准备资料，不调用模型、不选择供应商、不生成音色 ID、不发布 plan.json。现有 writer、Final Bible、cast、导演和 render 门槛不变。机械 beat 分组不等于艺术场景分组，结构通过也不代表文学通过。

## 准备和核验

```sh
python tools/precast.py prepare --project books/demo/project.json --chapters ch01
python tools/precast.py prepare --project books/demo/project.json --chapters ch01,ch02 --skeleton-only
python tools/precast.py validate --project books/demo/project.json --packet artifacts/precast/packets/PACKET.json
```

每批按原文顺序最多两章；可选任务最多六场、12,000 字符。prepare 返回 packet、tasks 路径及 packet_sha256。packet 留在本地，保留完整原文视图、原始字节 SHA、BOM 长度、导演文件 SHA、项目配置 SHA、标题政策、角色/模式和 Unicode/UTF-8 位置。tasks 不含整章原文或段落 text，仅含既有 event/emotion/tension/cues、场景 ID、固定 turn_line/段号/哈希及复核要求；只有它适合交给经授权的模型执行器。

无引号且无归属的行按旁白原文保留；引语必须有明确整行角色或完整 span。unknown、重叠/重复/缺口 span、不能唯一归属的引语拒绝。有效原生行首 narrator/narration 纯空白 span 单独保存为 formatting，保留原文、角色和精确偏移，不发为纯空白 TTS 段、不修改接纳稿。非行首或非旁白纯空白 span 仍需 native 审查。保留原始标点和空白，仅原配置指定的静默标题不进入朗读范围。byte_start/end 对应原始 UTF-8 字节（含 BOM），char_start/end 对应去 BOM 的原文视图；行内 start/end 为 Unicode 代码点。

默认一 native beat 一场；语义范围按原文顺序排列，完整来源另行核对。可显式 `--grouping groups.json` 合并连续 beat，例如 `{"ch01":[["b01","b02"],["b03"]]}`。不能遗漏、重复或重排。`--scenes ch01/sc0001,ch01/sc0003` 选择有固定锚点的任务子集；`--skeleton-only` 不输出模型任务。

原生范围和完整来源覆盖分开：chapter.source_segments 是按原文排列的完整非空白朗读段；formatting 保存单独的行首空白；scenes[].segments 仅包含原生 beat/group 范围内的语义段。范围外已识别的闭章/作者元数据仍保存在 source_segments，并在 coverage_only 标记 editorial，绝不当作回应。读取准备资料时不能只拼 scenes 而丢掉 coverage_only。

真正未覆盖的叙述行默认报出行号并暂停。核实后可显式 `--coverage coverage.json`，格式如 `{"ch01":[{"line":25,"quote":"此处是含原缩进的完整单行原文"}]}`。只能逐行登记尚未分配的原文，全文须精确匹配；不允许覆盖角色、模式、场景或锚点。重复、错误、缺项或多项拒绝。登记后该段只标记 explicit coverage，不扩大 scene.source_range，不能补作该场 response。

共享边界的重叠 beat 需显式合并连续分组；不会自动重写原生分析。分组也不能跨越真正未覆盖的正文来扩大语义范围：须保留独立分组并登记来源覆盖，或继续 hold。旧 packet 的摘要会随新表示变化，需重新 prepare 和独立审核，不复用旧意图批准。

有对应问题的章节可组合使用：`python tools/precast.py prepare --project books/demo/project.json --chapters ch01 --grouping groups.json --coverage coverage.json --skeleton-only`。没有重叠或叙述缺口时无需这两份额外输入；单独闭章行会自动以 editorial 来源覆盖保留。

Python 按原生 turn_line 及明确 cue/span 选择唯一 pivot，不取该行第一个旁白 span。setup 是此前首个有效段，response 是完整后转折正文窗口的末个有效段。独立章/卷结束标记、作者感言标题后的元数据不作锚点，原文字段和段落仍保留。无唯一 pivot/setup/response 时写 abstain，不猜回应。只保留 native tension，不编造 tension_start/end 或艺术 beat 类型。

## 可选意图补丁

契约见 [precast-patch.schema.json](../schemas/precast-patch.schema.json)。手工输入示例：

```json
{"packet_sha256":"<packet digest>","author":"editor","origin":"manual","ledger":null,"scenes":[{"scene_id":"ch01/sc0001","opening_emotion":"试探","closing_emotion":"克制","intent":{"task":"确认","goal":"围绕实际转折与回应的目标","audible":"完整回应中可复核的变化","avoid":"不提前知道答案"}}]}
```

```sh
python tools/precast.py patch --project books/demo/project.json --packet artifacts/precast/packets/PACKET.json --response intent.json
```

scene_id 集须精确等于 packet.allowed_scene_ids。缺场/多场/重复场、过期哈希、额外字段、正文/角色/音色/段号/锚点覆盖均拒绝。文本有界可打印，audible 与 avoid 不同。每次导入和 export 重验当前原文、导演稿、项目配置及标题政策。

没有实时模型路由或通用 Economy 默认；既有执行器的 provider/model、凭据和预算须明确授权。模型原始回复只能是 `{"scenes":[上述意图对象...]}`，不得要求它生成段号、结构或正文。保留原始 UTF-8 回复文件；本地封装在上述输入增加 origin=model、raw_model={path,sha256}、ledger={path,sha256}，author 须与账本中的 model 完全一致。原始回复及封装均逐字留存 candidate。

ledger 引用现有回执 JSON：`{"event":123,"task_sha256":"<tasks.task_sha256>","response_sha256":"<digest(scenes)>"}`。event 须是本项目原生 Ledger 已完成 ok 的 analysis/script/patch 文本事件，task 等于 tasks 的 digest，actor/model 明确。用 execution_control.digest 计算规范 JSON 摘要；文件 ref 的 sha256 是原始字节哈希。本接口只核验已有任务/结果绑定，不授权新调用、不重试/换模型、不把 token 换算实付费用。无既有回执时停止模型导入。

## 独立审核和导出

candidate 状态为 requires_independent_review。review.json 严格包含 target_sha256（candidate digest）、reviewer（不同于补丁 author）、decision=approved、structure（结构/逐字核对依据）和 checks。每个分派场景恰一项：

```json
{"scene_id":"ch01/sc0001","review_span":{"setup_segment":1,"pivot_segment":3,"response_segment":4},"decision":"accept","goal":"实际转折和完整回应的文学判断","audible":"回应中是否真的可听辨","epistemic":"人物此刻所知，不借后文"}
```

```sh
python tools/precast.py export --project books/demo/project.json --packet artifacts/precast/packets/PACKET.json --candidate artifacts/precast/candidates/CANDIDATE.json --review review.json
```

缺审核、同一作者、缺场、错锚点、拒绝或过期 target 都不能导出。文学语义不能靠字符串证明，独立审核须回看本地原文和完整窗口。无意图需求时使用 skeleton-only packet 与 scenes=[] 的手工封装，仍须审核结构。

export 只是 reviewed_preparation_only，不是可渲染/可晋升计划。作为既有编剧输入后仍须正常生成/导入完整 plan，并通过 Bible、cast、source、导演及 render 审批。不得填假音色或占位 delivery_exception。保留引用的回复/回执文件供重验。

离线测试：`PYTHONPATH=tests:tools python -m unittest test_precast`。只使用临时合成章节、已接纳分析和合成账本，无模型/网络/音频调用。实际四章质量与效率仍由 Dot 在部署后独立回放，不以结构测试替代文学验收。


## 显式部分准备（未决发声）

默认 prepare、--scenes 和 --skeleton-only 仍要求完整章节的发话人/模式可用。已被真实 source/final 独立审核接纳的 unknown 模式不应为生成骨架而改写，可显式调用：

```sh
python tools/precast.py prepare --project <project.json> --chapters <chapter-id> --allow-unresolved --skeleton-only
```

Python 等价：prepare(project, [chapter_id], allow_unresolved=True)。仍可提供既有 grouping、coverage；不能借此隐藏缺失来源、重叠或跨语义边界分组。此路径读取原有已接纳稿及哈希，保留原始 text、Unicode/byte offsets、BOM/CRLF 与来源顺序，不写回导演分析。source_segments 中未知 speaker/mode 原样保留并标记 unresolved_vocalization；每条记录 renderable false，chapter.unresolved 和 scene.unresolved 列出精确 segment ID。任一未决项使整个相应 native scene abstain，不生成其意图任务或猜测 audible/inner。没有未决项的场景保留机械准备和原生窗口归属检查；缺文学转折/回应的场景仍 abstain。

输出版本 precast-partial/1，状态 partial_preparation_only；validate 返回 valid_partial_preparation_only，只证明准备包仍与当前来源/接纳稿一致。省略 --skeleton-only 可取得不受影响场景的诊断性任务输入，仍是部分准备，不是完整编剧稿或批准。此阶段不调用任何模型。所有 partial 包均禁止 patch/export（包括无未决场景的显式 partial 包），不能凭改状态或删除标志升级。源/模式问题若有新依据，须另走既有导演 source/final 独立审核，再生成普通严格 prepare 包。原接纳稿的诚实不确定性可继续保留；没有依据时 affected scene 持续 hold。

这是安全准备的边界：不生成 production plan，不分配 unknown 音色，不改变 Final Bible、writer、cast、voice validation 或 render 门槛。部分任务即使后来有文学草稿，也必须依照正常完整流程重新绑定和审核；不能将 partial 的验证回执当作语义通过或渲染授权。
# Read-only mechanical inventory

Before calling a writer or repairing accepted source analysis, run:

```bash
python tools/precast_preflight.py --project "$project" --chapters "$chapter" --limit 100
```

This separate diagnostic collects mechanical holds in one pass: unresolved
speaker/mode, missing assignments on quote-marked lines, ambiguous whole-line
cues, invalid span partitions, scene range overlap, invalid explicit grouping,
grouping across native semantic gaps and uncovered nonempty source lines. An
explicitly justified narration span may contain quotation marks. A missing
assignment is not a claim that the line is dialogue; genuine uncertainty is not
an instruction to guess a speaker or vocal mode.

Use up to two comma-separated chapter IDs per invocation. `--input <private.json>`
accepts one chapter's candidate analysis/body for diagnostics only and always
marks it `unverified_candidate`. A supplied analysis source manifest must match
the current project/chapter/source bytes. Body-only candidates are schema-checked
in current source scope but acquire no acceptance. Default input is the existing
chapter analysis; native validation is checked read-only and its success is
reported separately from preparation readiness.

Optional `--grouping` and `--coverage` use the existing chapter-keyed PRECAST maps.
They are checked, never generated or applied. An exact coverage record removes
only its coverage hold; it does not resolve identity or approve a scene. Grouping
does not excuse source text in gaps between native beat evidence ranges. Heading,
blank-line and editorial-tail handling follows the current native PRECAST policy.

Output is stdout JSON only, with source/analysis SHA, local line/span/group/beat
references, per-kind counts and bounded findings (limit 1–200 per chapter). Counts
can overlap and must not be summed as proven semantic failures. No source prose
or speaker names are copied into findings. No project or artifact writes, provider
calls, models, plans, tasks or approvals are issued. Save the report privately if
needed; it may contain private identifiers.

Even zero findings means `readiness: not_assessed`, `renderable: false` and
`approval: false`. The inventory is not exhaustive: native cross-field attribution,
literary anchors, source-time identity, full PRECAST preparation and all genuine
independent review/Bible/cast/voice/render gates still apply. Unresolved annotations
may legitimately remain in `--allow-unresolved` partial preparation. Source
acceptance and partial preparation are not screenplay readiness.

Minimal private replay: inspect one known held chapter, compare the reported
unresolved versus unassigned lines, supply only independently justified existing
grouping/coverage and rerun. Expect structural findings to clear without changing
unknown attribution. Verify original bytes remain unchanged, then use ordinary
PRECAST/native review to assess the actual remaining hold. Broader candidate counts
remain an inventory, not evidence that every flagged line needs a model repair.

### Explicit author announcements (#37)

The narrowly recognized standalone `作者公告：今晚的更新推迟，感谢支持。`
schedule form is retained verbatim in `nonspoken_source` (line and Unicode
character offsets), not in spoken source segments. Original source bytes/hash
and native analysis remain unchanged. The same offset-preserving validation
view is used for writer fidelity and source comparison. New plan envelopes
bind the exact records; altered/missing records or speaking the notice fail
validation. Existing plans containing these notices require a new reviewed
version; no receipt or approval is transferred automatically.

This conservative recognizer covers explicit dated update postponement notices
with a short thanks/apology closure, standalone extra-chapter/wait announcements
(e.g. `稍晚还会加更两章，大家稍等。`), and bounded reader/platform-currency
donation gratitude (e.g. `谢谢读者甲的两万个平台币打赏。`), including indentation.
Schedule forms may put the chapter count before or after `加更`, combine a date
with `稍晚`/`晚些`, and use `请稍等`. Donation forms permit a bounded ASCII
account handle without `读者`, mixed Arabic/Chinese amounts and `起点币`.
These are whole-line grammar alternatives, not keyword deletion; unknown syntax
and uncertain context still require independent review. Native dialogue/inner/
reported attribution conflicts continue to hold rather than erase the line.
Other author notes, vote requests, mixed
story/editorial lines and ambiguous notifications are not automatically omitted;
hold them for independent scope review. Quoted or narrated notices remain story.
Dot: replay the saved chapter with `precast prepare --skeleton-only` and existing
grouping/coverage, verify exact `nonspoken_source` and surrounding narrative,
then create/review a new writer plan and inspect native render dry-run. Source,
ordered/final semantic review, casting/Bible and render approvals still apply.
No audio or acoustic improvement is claimed.
