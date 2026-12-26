# 范围试制与短生命周期的批量制作

先以指定范围的代表性片段确认风格，再放大产量。主 agent 负责理解情节、分派、检查人物弧光与衔接；生产 worker 只负责限定章节的产出，完成后退出。当前批量执行阶段生成标准剧本，后续沿用人工确认 SHA 的渲染、QC、音频听审和交付流程。

```mermaid
flowchart TD
  A[指定卷章范围与已确认 Bible] --> B[挑选高潮 / 张力上升 / 安静反差]
  B --> C[同一原文制作不同风格样本]
  C --> R[导演核定试制剧本并渲染]
  R --> D[实际音频完整听审与风格确认]
  D --> E[主 agent：较广的情节概览与任务分派]
  E --> F1[新 worker：最多两章]
  E --> F2[新 worker：最多两章]
  E --> F3[新 worker：最多两章]
  F1 --> G[进程退出，只回传产物路径与 SHA]
  F2 --> G
  F3 --> G
  G --> H[主 agent：逐章和跨章审核]
  H -->|通过| E
  H -->|定点返工| I[新的 worker 与新的任务标识]
  I --> G
```

## 全书总纲

`build-bible` 默认在本地生成 V2 结构草稿，导演通过 `outline-review` 核定全书解读和 V3 总纲。依据章节交界处的张力、情绪变化和伏笔回收选取至多十个连续阶段，每段记录起点、转折和收束。每个 `at` 记录章节 ID、起行和止行。总纲最多 10000 字符，空间紧张时先合并较弱的分界，保留全书覆盖。省略的人物、伏笔摘要由 `omitted` 计数，可从 `profiles` 查阅独立档案。详见[总纲契约](../schemas/director-outline.schema.json)。

[总导演 V3](PREPRODUCTION.md#总导演-v3) 批准后，导演材料优先列出与本批相交的阶段建议。预算不足可从总纲的 `interpretation` 回查。编剧只接收由当前原文窗口、可见节拍和已知状态生成的局部建议，沿用编剧补充预算、对白口语化开关及逐音色允许列表。V1 总纲继续走原有编剧路径。

回执以 `artifacts.outline` 和 `metrics.outline_sha256` 标明版本。先读取总纲，再按[试镜说明](CASTING.md)选角。更改原文、分析或总纲都会使旧批次失效。旧草稿缺少总纲时先重建草稿并复核选声，不能用旧批准代替新版本确认。

## 1. 从范围选出样本

在完整前期制作和 Bible 确认后：

```bash
python tools/audiobook.py pilot-select --project project.json --from-chapter chapter-001 --to-chapter chapter-020 --count 4 --sample-chars 1600
```

工具读取该范围已校验的章节分析，优先选择最高张力、最大张力上升及安静反差，再补充不同情绪/章节。排序依据来自分析中的张力与原文证据，是供制作人复核的候选，不把数值排名直接当作文学高潮判断。

每个样本绑定原文行号、完整证据和来源 SHA，尽量包含前后衔接行；样本窗口不重叠，也不静默切断证据或长行。默认四个、每个最多 1600 字符，可设 2–8 个和 100–4000 字符。范围不足时回执给出 `shortfall/skipped`，需要扩范围或复核分析；不会编造片段补足数量。

## 2. 制作并比较风格样本

先保存一个简短的风格文件，例如 `styles/restrained.json`：

```json
{"id": "restrained", "direction": "表演克制，重视潜台词与呼吸；高潮有爆发但保留前后收放，旁白不抢角色。"}
```

`id` 最多 80 字符，`direction` 最多 800 字符。每种风格对同一批原文样本进行比较，避免因为片段不同而误判风格。

```bash
# selection 使用 pilot-select 回执的 artifacts.selection
python tools/audiobook.py pilot-build --project project.json --selection 'artifacts/pilots/<id>/selection.json' --sample sample-01 --style styles/restrained.json --dry-run

# 正式生成该样本；也可用 --input 导入外部编写的片段剧本
python tools/audiobook.py pilot-build --project project.json --selection 'artifacts/pilots/<id>/selection.json' --sample sample-01 --style styles/restrained.json --engine auto
```

每次构建创建独立样本项目，保存精确原文、实际提示、Context 回执与样本清单。提示取原章节当前位置的状态与角色资料，风格指令属于必需输入，也计入提示硬上限。样本不会发布为原书整章剧本。

使用回执的 `artifacts.sample_project` 作为 `--project`，章节 ID 固定为 `sample`，先在样本项目针对其剧本 SHA 提交 `review --director --note`，再执行 `render --approved-sha256`、`quality-template` 和 `listen-review`。样本项目中的路径相对于该样本项目目录。渲染及风格批准会核验父项目、原文选段、候选风格及审批。片段不得晋升或交付。逐个听完选定风格的所有样本，比较高潮的爆发力、平静段落的自然度、人物辨识度、情绪连续性及长听疲劳。

准备 `style-feedback.json`，其中样本与听审路径相对于原书项目根目录：

```json
{
  "reviewer": "制作人",
  "style": {"id": "restrained", "direction": "与所选样本完全一致的风格指令"},
  "note": "记录不同风格/参考作品的比较结果与取舍。",
  "samples": [
    {"sample": "artifacts/pilots/<id>/samples/<build>/sample.json", "review": "artifacts/pilots/<id>/samples/<build>/artifacts/sample/renders/<run>/listening/<review>.json"}
  ]
}
```

上例省略了其余样本行；实际输入须覆盖 selection 中的每个样本，每个选择同一风格的一个成品版本。

```bash
python tools/audiobook.py pilot-approve --project project.json --selection 'artifacts/pilots/<id>/selection.json' --input style-feedback.json
```

只有通过全长、八维音频听审的样本才能确认风格；批准绑定样本剧本、run、最终音频、风格、原文/分析与合成模型/参数。换音色、改原文/分析、换模型/合成参数或重录样本，旧确认会失效。后续批量范围必须包含在已试听范围内。

## 3. 主 agent 分派，worker 短周期产出

```bash
python tools/audiobook.py batch-create --project project.json --style-approval 'artifacts/pilots/<id>/approvals/<approval>.json' --from-chapter chapter-001 --to-chapter chapter-020
```

此命令不调用模型。批次与 `director.json` 保留独立的全书总纲引用，批次材料超限也不会挤掉总纲。命令生成 `batch.json`、`state.json`、主 agent 的 `director.json` 以及 worker tickets。编排规则为：

| 层级 | 默认输入与职责 | 限制 |
| --- | --- | --- |
| 主 agent | 卷级概要、范围内章节起伏、人物变化、关系与伏笔索引；分派、复核、返工决策 | 概览完整序列化最多 8000 字符；遗漏项计数并保留最多 6 个回查引用 |
| 每个 worker | 对应章节的逐片段原文、相关角色、已成立的状态、已确认风格 | 每个生命周期最多 2 章，累计提示最多 24000 字符；同一 worker 不跨卷 |
| 单次模型请求 | 精确原文片段及相关补充 | 沿用默认完整提示 12000 字符、补充 3000 字符；不累计先前模型输出或对话 |
| 每波并行 | 默认 1 个 worker，最多 4 个且章节不重叠 | 本波完成后阻止下一波，等待主 agent 审核 |

可用 `--chapters-per-worker` 调为 1–3 章、`--parallel` 调为 1–4；累计输入可用 `--worker-input-chars` 设为 2000–48000 字符。主 agent 概览预算可用 `--supervisor-chars` 设为 2000–16000。短章也不能突破章数上限，长章可能单独成一个 worker；单章本身超过生命周期输入预算会报错，需要显式调整预算。

主 agent 可以按需回查独立资料，掌握比 worker 更广的情节脉络。主概览可能包含后续章节和卷级走向，**不会进入 worker 提示**。原始子任务对话与成品正文也不会被串接成主 agent 或下一个 worker 的长历史；产物以路径、SHA 和审查记录交接。

```bash
# batch 使用 batch-create 回执的 artifacts.batch
python tools/audiobook.py batch-run --project project.json --batch 'artifacts/batches/<id>/batch.json' --dry-run

# 真正启动本波编剧模型调用
python tools/audiobook.py batch-run --project project.json --batch 'artifacts/batches/<id>/batch.json' --engine auto
```

主协调器只安排任务和汇集回执，不调用编剧模型。每个 ticket 启动一个新的 OS worker 进程，分章调用通用生成器；每次模型请求独立，完成分配章数后 worker 进程结束。这里实现的是无会话续接的生产 worker，不依赖某个聊天客户端的 session 删除接口，也不声称删除了模型服务商或客户端自己的日志。字符预算针对受控提示，CLI 自行添加的系统提示/工具定义另计。

并行生成共享已确认的项目快照，使用独立章节锁；修改 Bible、来源索引或制作配置需要独占项目锁。已有不属于本批次的剧本不会被 worker 自动覆盖。当前 worker 产物是含批次、任务、尝试 ID 与风格批准引用的标准 Plan。

## 4. 主 agent 把关，返工也换新 worker

每波结束，主 agent 对照 `director.json` 的 `outline` 引用读取同一版全书总纲，再阅读本批材料、章节产物及必要的原文窗口，检查角色状态、知情边界、情绪进展、跨章衔接和既定风格。主 agent 提交审核记录，不亲自接管生产任务。记录格式见 [batch-review.schema.json](../schemas/batch-review.schema.json)：

```json
{
  "job_id": "worker-001",
  "outline_sha256": "填写 batch.json 的 outline.sha256",
  "reviewer": "main-agent",
  "decision": "needs_changes",
  "note": "记录跨章连续性与风格判断。",
  "chapters": [{"chapter_id": "chapter-001", "plan_sha256": "完整64位SHA", "note": "该章审核意见"}],
  "corrections": [{"chapter_id": "chapter-001", "start_line": 15, "end_line": 16, "at": "sc02#3", "text": "此处先克制，避免提前进入后段高潮强度。"}]
}
```

审核记录须同时绑定总纲 SHA 和每章精确剧本 SHA。缺失或错版时保留待复核状态。`note` 等审查叙述留给主 agent；返工只将显式 `corrections` 传给新 worker，最多 8 条、每条 300 字符，并按章节/原文行窗口生效。每条须完全落在一个分块内；超预算或跨块时，在请求模型前报错。主 agent 仍需保证返工指令在语义上不泄露未来信息。

```bash
python tools/audiobook.py batch-review --project project.json --batch 'artifacts/batches/<id>/batch.json' --input director-feedback.json

# 被退回、失败或中断的任务，使用新的进程和新的尝试 ID
python tools/audiobook.py batch-run --project project.json --batch 'artifacts/batches/<id>/batch.json' --engine auto --retry
```

同一版本连续提交 `approved` 会分别归档，新确认沿用原有效批准引用。已批准任务可提交 `withdrawn` 撤回，仍需覆盖原任务的全部输出、SHA、具名审核人和意见。撤回后停止渲染和派工。复核后可重新批准原稿，或用 `needs_changes` 提交有行号边界的返工意见。独立剧本用 `review --director` 提交 `needs_changes` 撤回。撤回后再批准产生新引用，旧音频不会自动获得新批准。相同剧本已有自动制作范围锁时按[预算变更](EXECUTION_CONTROL.md#预算变更)迁移合同。

退回任务通过局部补丁发布时保留旧剧本历史。失败/中断恢复可以复用本批次已完成且校验通过的章节文件，模型对话历史始终不续接；仍在运行的 worker 持有任务锁，禁止重复启动。全部待审核任务通过后，再运行 `batch-run` 才会安排下一波。

原始批量编剧会复用已校验的分块。批次、提示和原文等输入必须一致。全部剧本获准后，可用 [auto-produce](AUTO_PRODUCE.md) 预演批量合成。核对逐章剧本 SHA、请求和整批限额后，使用本次预演的批次摘要执行或恢复。

主 agent 的剧本审核不代替音频听审。后续按已复核 Plan SHA 渲染，完成 Listening Review 和 `revision-accept` 比较晋升，再 `deliver`。实现和测试未对当前小说执行真实批量模型调用或付费试听；离线集成测试使用本地模拟模型和音频夹具。

2026-12-15 已将退回 worker 改为绑定基稿 SHA 和段落白名单的补丁任务：correction 推荐增加 `at: "sc02#3"`；未指定位置时只能选择被原文行范围完整覆盖的已映射 scene，定位不明则报错。无意见章节直接复用，已有稿不再整章生成；补丁只编辑授权段，未改段落保持原值。渲染、比较晋升、批准快照与回滚见[多轮打磨](REVISIONS.md)。

首次派工固定文本模型。失败与返工合计最多追加两次尝试，单次请求仍受[项目执行预算](EXECUTION_CONTROL.md)限制。主代理只读结构化结果，默认不重复听审。


## 批次授权与中断处理

先核对[执行预算](EXECUTION_CONTROL.md)。批次调用数默认 20，供应商费用上限默认零。使用 `--max-model-calls` 和 `--max-provider-microusd` 指定更具体的授权。同一版已确认 Bible 的同一章节只能归入一个编剧批次。重复建批或缩小范围再建批都会返回原批次 ID，需沿用原批次恢复。审批后不可更换模型和端点。遇到结果不明的调用先查账本和供应商回执，确认后再续跑。
