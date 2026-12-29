# 从小说原文形成 Final Bible

全书宏观阅读与局部编剧分工可显式使用 [宏观 Bible 路径](MACRO_BIBLE.md)。它先独立审核全书理解，再真实试镜及批准 Bible，逐章原生审核在正式编剧前按需完成。下文保留默认逐章输入路径。

长篇正式制作参见 [V5.1 逐章审核](DIRECTOR_RECONCILE.md)。可从指定章节启用，预分析可并行，接纳必须按序。

本页描述正式制作的前置：从原文逐章提取人物、关系、情绪和声音画像，再由人确认。书可以没有卷；只有真实卷需要卷级分析，可另按章节范围汇总弧光。首章技术测试使用 [audiobook-test](../skills/audiobook-test/SKILL.md)，不要求先分析整书或创建 Bible；模式对照见 [WORKFLOWS.md](WORKFLOWS.md)。

```mermaid
flowchart LR
  A[完整TXT或章节索引] --> B[逐章证据分析]
  B --> C[真实卷或可选章节范围弧光]
  C --> D[全书证据及结构草稿]
  D --> R[人工综合或模型起草]
  R --> O{导演核定总纲}
  O -->|退回| R
  O -->|通过| E[核心试镜、人工选声和疑问处置]
  E --> F[已确认 Bible]
  F --> S[导演复核剧本版本]
  S --> G[增量渲染]
  G --> H[QC和听审反馈]
```

## 1. 标准原文输入：章节必需，卷可选

```text
books/my-book/
  project.json
  novel/
    第一卷/
      001-相逢.txt
      002-风雨.txt
    第二卷/
      001-重逢.txt
```

UTF-8（可带 BOM），每章一个文件。没有卷时直接将章节放在 `novel/`，不必套一层卷目录。完整 TXT 可用 `split-source` 先预演，再 `--apply` 无损拆章；默认匹配独立整行的「第…章/回」，可指定 `--chapter-pattern`。不会从完卷感言推测卷；目录歧义、章号间隙及作者感言的处理见 [接入工作流](WORKFLOWS.md)。不支持直接解析 EPUB/PDF。工具保留原文。

```bash
python tools/audiobook.py init books/my-book --id my-book --title '我的书' --language zh
# 将原文放入 books/my-book/novel，审核目录后建立索引
python tools/audiobook.py index-sources --project books/my-book/project.json --source-dir novel --force
```

目录和章名按数字自然排序，如卷 2 在卷 10 前。输入根目录直接放章节 TXT 时只生成 `id/title/source`；明确的卷子目录才增加 `volume_id/volume_title`。嵌套超过“卷/章”两层会报错。`--force` 明确替换章目录，旧配置备份到 `artifacts/preproduction/project-history/`。新增、重排章节或改名会改变索引，已有分析需按新目录重新核对。

也可直接编辑章节列表。**章节列表顺序即叙事顺序**，不依赖系统目录遍历结果；没有 `volume_id` 表示没有卷，不再生成虚拟 `book` 卷。旧版以虚拟 `book` 汇总的 Bible 应按新索引重新编译确认。

## 2. 逐章提取：情节、人物与声音画像

```bash
# 先看编号原文、抽取提示和输出结构，不调用模型
python tools/audiobook.py analyze --project books/my-book/project.json --chapter volume-001-001 --dry-run
# 正式抽取；对目录中的每章执行
python tools/audiobook.py analyze --project books/my-book/project.json --chapter volume-001-001 --engine auto
```

`analyze` 不需要先选好角色音色。模型读取原文分块，输出 Analysis v1：

| 字段 | 必须提取的内容 |
|---|---|
| `summary` | 本章发生了什么，限制在本章内容 |
| `beats` | 按顺序记录事件、情绪和 1–5 级张力，覆盖起伏及高潮后的释放 |
| `characters` | 人物与别名、性格证据、进入/离开本章时的状态、关系温度和知情边界 |
| `voice_profile` | 声线年龄感、音区、质感、语速与有证据的口音；分清稳定音色和本场情绪 |
| `threads` | 伏笔的埋设、发展、兑现或尚不确定状态 |
| `pronunciations` | 待确认的专名或多音字，记录问题及依据 |
| `uncertainties` | 归属、身份、年龄、动机等不能确定的事项 |

事件、人物、伏笔和发音问题均需 `evidence`：`chapter_id/start_line/end_line/quote`。工具检查行号范围、原句在该范围内是否真实存在，并绑定原文 SHA-256。虚构引文、越界行号和原文已变的旧报告都会被拒绝。

分块默认目标 8000 字符，使用全章连续的原文行号，长单行不硬切。模型请求可用 `--chunk-chars/--timeout` 调整。不会靠重写原文来满足输出格式。已有分析默认不覆盖，明确返工时使用 `--force` 并保留旧版。

这一步的音色是**选声画像**，不是音色 ID。模型不能凭想象生成一个看似可用的 Fish ID。

## 3. 按真实卷或章节范围汇总弧光

无卷书不需要创建卷汇总。可按制作所需的章范围汇总，并用独立 ID 保存：

```bash
python tools/audiobook.py summarize-range --project books/my-book/project.json --range-id opening --from-chapter chapter-0001 --to-chapter chapter-0010 --dry-run
python tools/audiobook.py summarize-range --project books/my-book/project.json --range-id opening --from-chapter chapter-0001 --to-chapter chapter-0010 --engine auto
```

范围按目录顺序包含两端，`scope=range`，保存于 `preproduction/ranges/<ID>.json`。成功发布后登记 `preproduction.ranges`，不改章节卷信息。范围允许重叠，既不是原文卷也不是 worker 批次。`--input`、分层汇总和来源校验与卷汇总相同；预演不登记配置。未建立范围分析不阻止无卷 Bible；已经登记的范围必须有效，变更后要重编译 Bible。主 agent 的预算内脉络资料可引用范围弧光，worker 仍只接收局部上下文。

有真实卷的书使用原有命令：

```bash
# 该卷所有章节分析通过后
python tools/audiobook.py summarize-volume --project books/my-book/project.json --volume volume-001 --dry-run
python tools/audiobook.py summarize-volume --project books/my-book/project.json --volume volume-001 --engine auto
```

卷级分析以有序的章节分析为输入，提取卷的起承转合、情绪峰谷、角色转折、关系变化和伏笔闭环，同时保留原文引用。默认每批 8 个分析，分层汇总直到得到卷级结果，可用 `--batch-size` 调整；预演只生成当前第一层提示，结果里 `later_rounds=true` 表示之后还有汇总层。

输出依赖每份章节分析的 SHA。先前章节报告变更后，旧卷级汇总不能继续作为有效上游，必须重汇总。需要人判断的矛盾不能自动抹平，继续作为 `uncertainties`。

也可使用外部模型或人工整理的 **完整 Analysis v1 JSON**，跳过模型调用：

```bash
python tools/audiobook.py analyze --project books/my-book/project.json --chapter volume-001-001 --input incoming/chapter-analysis.json
python tools/audiobook.py summarize-volume --project books/my-book/project.json --volume volume-001 --input incoming/volume-analysis.json
```

完整报告须含版本、项目/范围身份、当前原文来源哈希；卷级报告还须含当前章节报告的 `inputs` 路径及哈希。字段以 [analysis.schema.json](../schemas/analysis.schema.json) 为准，不接受只给摘要而没有来源的材料。

## 4. 编译全书 Bible 草稿

```bash
# 所有配置章节、真实卷和已登记范围分析均完成后执行，不调用模型
python tools/audiobook.py build-bible --project books/my-book/project.json
```

生成：

- `artifacts/preproduction/final_bible.json`：精简的制作设定、角色身份及分析引用，初始状态为 `draft`。v1.1 不再复制完整章节/卷级总结。
- `artifacts/preproduction/FINAL_BIBLE.md`：可读的声音锁、角色身份、问题处置及资料索引。情节起伏、人物弧光、知情边界和原文证据留在独立的章节/卷级分析文件中。
- `artifacts/preproduction/casting-<bible哈希>.json`：待填写的音色锁、身份映射和疑问处置表。

编译器按原始章目录顺序汇集全书人物状态。缺章、缺真实卷或已登记范围过期时拒绝编译。无卷书 `volumes={}`，范围资料独立保存在可选的 `ranges` 引用表。

### 总导演 V3

新书与需改进叙事脉络的旧书推荐 **`build-bible --director-model --event-chain`**。先识别有明确起因、目标/行动、关键发现、结果与后续因果的完整事件，再处理人物弧光和表演。情绪/张力变化与章节边界不再是事件切分依据。事件可跨章，一章也可有多个事件。无该参数的旧 `build-bible` 与旧模型路径仍可使用和读取，但仅提供传统表演阶段，不是语义事件链。

选择事件驱动模型起草时，先运行下面的预演，检查调用量和授权后再执行第二条命令。已存在草稿时，明确需要归档重建才使用 `--force`。

```bash
python tools/audiobook.py build-bible --project books/my-book/project.json --director-model --event-chain --dry-run
python tools/audiobook.py build-bible --project books/my-book/project.json --director-model --event-chain
```

长书可显式选择复用已登记的真实卷分析。先检查每卷是否充分记录了跨章关系、铺垫与反转，再在预演和执行时都加上 `--reuse-volume-analyses`。预演命令如下。

```bash
python tools/audiobook.py build-bible --project books/my-book/project.json --director-model --event-chain --reuse-volume-analyses --dry-run
```

复用要求真实卷连续且卷报告的有序输入哈希与全部卷内章节一致。模型通过该卷报告了解卷内剧情，另保留阶段转折锚点。无卷章节仍逐章纳入，登记范围保留。交给导演的证据包始终包含全部章卷材料。卷报告可能遗漏细节，复用前应特别核对延迟揭示。无真实卷的项目使用默认路径。

默认模型路径中，每章的情节、角色关系、知情状态、伏笔和疑问均进入材料。真实卷另含已验证的卷分析，无卷章按顺序分组，登记范围只作补充。长卷先分批归纳再卷内合并，随后跨卷综合。每次提示最多 12000 字符，中间答复最多 1800 字符，单条材料过长会报错。现有连续阶段负责定位转折，完整人物和伏笔档案从 `artifacts.director_profiles` 回查。

事件链新增 `artifacts.director_events`（全部事件及其片段、逐 beat 证据 ID、首尾章行锚点和模型节点 SHA），以原文顺序逐包语义归类。后包只携带上一包已核验尾部，显式声明是否续接同一事件；续接片段保留独立证据，不覆盖前包。每个章级 beat 必须有且仅有一次归属，次序不能颠倒，禁止不存在的引用。真实卷复用只缩短普通综合请求，事件链仍逐章使用全部 beat。总纲优先显示事件精华（不足 10000 字符），超长时记录省略事件数，完整链独立保存。原 V3 的关键信息依据与表演阶段仍为辅助资料。局部编剧上下文只提供当下 `SOURCE` 完全可见的 beat 摘要、事件 ID 与行范围；不输入事件结局、尚未发生的因果或未来角色身份。模型归类仍须导演复核意义，哈希和全 beat 覆盖不是艺术或语义正确性的证明。

预演只保存首层提示和本地资料，不替换 Bible。`metrics.min_calls_before_cache` 与 `max_calls_before_cache` 是冷启动调用上下界。`director_leaf_checkpoints` 统计首层已有检查点，执行时再验内容。`director_remaining_calls` 是当前导演范围的调用余额，`director_leaf_shortfall` 仅计算首层缺口。`director_event_packets` 为独立事件包数，含在估计上下界；后包的实际提示和命中情况由其已验证前包结果决定。预演中的后包边界仅为占位，不应直接发送。后续层数依赖实际回答。无分析路由时查看 `director_route_blocker`。模型走现有 analysis 路由和账本，来源、提示、子节点或路线变更会使关联缓存失效。沿用默认额度时，若首层缺口明确或无缓存时最低所需调用超过剩余额度，执行会在首次模型请求前暂停。后续额度不足保留已落盘的节点。长书超出授权时可由导演依照同一材料人工综合。

#### 长篇分阶段授权

需要按阶段放行时，指定本次全书综合的累计调用上限、费用上限和审批人。下面以首批 20 次、供应商额外费用 0 微美元为例。预演得到的 `metrics.director_batch_sha256` 同时是账本批次 ID。检查 `artifacts.director_contract`、首层提示、估计上下界和路线。第二条命令仅在人工核定后执行。

```bash
job=(python tools/audiobook.py build-bible --project "$project" --director-model --event-chain
     --director-calls 20 --max-provider-microusd 0 --approver "$reviewer")
"${job[@]}" --dry-run
"${job[@]}" --approved-director-sha256 "$reviewed_director_sha"
```

事件包、首层、归并层、全书终稿和每次重试共享这笔额度。合同绑定输入树、分组与提示、分析模型及端点摘要、复用选项、上限和审批人。仅此显式审批可超过默认的 20 次。历史导演请求仍占用额度。可信额度、供应商报价、环境上限与单任务重试限制仍会生效。

预算耗尽会暂停并保留已校验节点。按[预算变更](EXECUTION_CONTROL.md#预算变更)追加后，沿用原参数和原 SHA 续跑。变更输入或路由时先重新预演，再核准迁移。已发送但缺少有效结果时先检查 `cost-report`，待核请求先核销。对已结算但答复未通过结构验证的单个节点，可经人工确认带上 `--retry-director-node` 与错误回执中 `metrics.director_current_node` 的值。该参数不释放上次费用，也不允许覆盖有效缓存。

#### 导演审核步骤

1. 复制回执中的 `artifacts.outline_review_template` 到项目内的工作文件，保留项目和三项 SHA。用 `artifacts.director_evidence` 的 `groups` 阅读章卷材料，用 `citations[ID]` 回查分析文件、字段、序号、原文行号与引文。模型路径会预填 `body`，决定仍为 `pending`。
2. 若有事件链，先核验 `artifacts.director_events` 中的事件边界、因果、原文证据与相邻包续接；错误则退回重建（不得手工改动已绑定哈希）。如需修订已有语义结果，预演与执行均加 `--event-feedback "具体事件边界问题"`（最多 500 字符），它会变更事件提示与检查点身份并生成新的事件档案；若已有已管理合同，须按预算迁移流程确认新合同。未修改的普通综合节点仍可复用。填写 `body.theme` 和 `body.narration`，逐项复核 `findings`。全书 4 至 8 项，覆盖事件 `event`、读者认知 `reader`、人物认知 `character` 和表演 `performance`。每项需有 `text`、`axis`、`kind` 和 1 至 4 个 `evidence` ID。用 `fact`、`inference`、`uncertain` 标明判断性质。延迟揭示须核对铺垫、反证及揭示时点，避免让角色提前知情。
3. 按模板原有顺序保留各阶段 `from` 与 `through`，补齐 `subtext`、`delivery` 和阶段内的 `evidence`。在 `resolutions` 中以疑问原文为键记录处理意见，覆盖模型原稿和审定稿的 `uncertainties` 及 `uncertain` 判断。证据不足可明确保留歧义并给出演法。
4. 核定 `core_roles`，保留 `narrator`，补上应重点试镜的角色原名。填写真实的 `reviewer`、`note` 和 `decision`。退回用 `needs_changes`，只归档意见。确认用 `approved`。详见[审稿契约](../schemas/outline-review.schema.json)、[全书解读](../schemas/director-interpretation.schema.json)和[证据判断](../schemas/director-findings.schema.json)。

```bash
python tools/audiobook.py outline-review --project books/my-book/project.json --input director-review.json
```

批准回执中的 `artifacts.outline` 是最多 10000 字符的 V3 总纲，`artifacts.director_brief` 是附原文回查的导演阅读稿，`artifacts.outline_review` 保留审定内容及时间。总纲空间不足时先省略可由档案回查的人物、伏笔摘要。导演材料仅供导演复核，编剧按当前原文窗口获取局部指导。**批准会更新草稿 SHA，请使用这次回执的新选声表**。若需修改已批准总纲，重新编译草稿并核定新版本。旧版可读，正式渲染要求补齐 V3 和新剧本审批，既有批准不会自动转签。

原项目根目录的 `FINAL_BIBLE.md` 不会被覆盖。新通用 Bible 的 JSON 是权威文件，Markdown 是派生阅读副本。

## 5. 自主选声、处置问题并确认版本

新正式制作默认使用 [AI 自主选角 `casting-auto`](AUTONOMOUS_CASTING.md)，按真实 Fish 音色目录和已审定总纲预演，核准精确计划 SHA 与预算后进行候选试音和实际音频盲评。通过后将它生成的 `artifacts.casting_approval` 交给 `approve-bible`；审批仅回放已验证的音频与评估证据，不新增请求。未通过或仍有独立导演疑问时保留待处理状态，不伪造人工结论。

### 可选人工覆盖或旧版兼容

需要显式人工选择时，打开上一步返回的 `artifacts.casting`，填写：

- `reviewer`：复核人。
- `voices`：旁白及所有角色的实际音色 ID、标题与声音描述。音色应经过试听；年龄感或同一人物不同阶段需独立声音角色时，由人明确拆分。
- `aliases`：经确认的身份映射。若合并了两个提取名，删除冗余声部条目并用别名指向保留的规范名。
- `resolutions`：逐项填写提取歧义、身份冲突和发音问题的处置结论。模板中的空白表示尚未处理，不构成批准。

```bash
python tools/audiobook.py approve-bible --project books/my-book/project.json --input 'artifacts/preproduction/casting-<哈希>.json'
```

提交文件绑定当前草稿的完整 `bible_sha256`。缺音色、缺复核人、未处理的问题、悬空或冲突别名、过期来源均会阻断。成功后 Bible 升级为 v1.2，状态为 `approved`；音色与别名写入带 SHA 的索引及逐角色文件，项目与 Bible 引用同一索引，项目绑定这份已确认 Bible 的新 SHA。运行时只读取当前角色的声音锁，详见 [PRODUCTION_QUALITY.md](PRODUCTION_QUALITY.md)。

工具验证引用真实和依赖一致，**不能判断“这条引文足以证明该性格/身份结论”**，也不能证明真实人耳已听过样音。对模型解释、情节覆盖率、音色年龄感和表现力的确认仍属于这一步的人工工作。

## 6. 将 Bible 交给下游，而不是只存一份文档

`init` 和 `index-sources` 默认开启 `preproduction.required=true`：

- `generate/import-plan` 在启动前检查已确认 Bible，未完成时不调用编剧模型。
- 编剧按原文窗口筛选相关人物、规则和已经成立的状态，不注入整章总结或后续章节分析；补充资料有明确预算，详见 [CONTEXT.md](CONTEXT.md)。
- Plan v1 记录 `bible_sha256`；渲染与校验核对同一版本。
- 任意章节原文、上游报告或角色/规则配置变化，都会使旧 Bible 失效。应重做受影响章节分析、对应卷汇总，重新编译并确认 Bible，然后按新版本返工。

`preproduction.required=false` 仅用于已有人工 Bible 的旧项目及后半程示例，保留兼容入口，不代表工具已经替它完成前置分析。正式制作使用默认完整流程；小范围测试显式使用 `set-workflow --mode test`。

当前前置支持直连/CLI 模型抽取和外部 Analysis v1 导入，不自动下载音色、克隆声音或调用付费 TTS 试听，也尚未提供分析分块的断点缓存。
