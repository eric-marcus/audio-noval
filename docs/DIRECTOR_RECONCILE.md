# V5.1 长篇逐章审核

在项目的 `preproduction` 中设置 `"semantic_review_from": "实际起始章ID"`，从该章起强制使用下列流程。起点之前的成果仍按原契约读取。此设置参与 Bible 签名，已定稿项目切换前应做好版本安排。没有该设置时允许旧版制作，已由新版接纳的章节仍须走新版替换。测试和回放只使用临时项目。

## 上下文听话人假设

描述性指代、昵称或真实问答仍不足以通过既有称呼规则时，可显式提交[上下文听话人证明](LISTENER_PROOFS.md)。它只提名逐行独立裁决，不扩大 canonical 身份或放松直接导入门槛。

## 开篇引语的已接纳前章发话人

source 仍只引用当前章；角色快照的 evidence 和 as_of_line 规则不变。不能把前章引文塞进当前快照。需要纠正开篇重复引语的发话人时，在完成 order 后的 review 请求顶层附加 `speaker_continuity`（不放入 body/changes），并通过 patch/replace 同时更新当前角色快照、role 和 span。当前快照仍引用当前引语；不继承未经当前证据支持的新别名、知识或音色。

证明对象字段：speaker 为明确姓名；analysis 为紧邻已接纳前章原生分析的 `{path,sha256}`；source 为该分析 sources 中的 `{chapter_id,path,sha256}`；prior_evidence 为前章原始单行引文列表；current_evidence 为当前原始单行引文。示例结构（哈希与引文需从实际合成测试资料取得）：

```json
{"speaker":"keeper","analysis":{"path":"artifacts/preproduction/chapters/arrival.json","sha256":"<accepted analysis SHA256>"},"source":{"chapter_id":"arrival","path":"sources/arrival.txt","sha256":"<source SHA256>"},"prior_evidence":[{"chapter_id":"arrival","start_line":1,"end_line":1,"quote":"The keeper speaks."},{"chapter_id":"arrival","start_line":2,"end_line":2,"quote":"“Wait here."}],"current_evidence":{"chapter_id":"loss","start_line":1,"end_line":1,"quote":"“Wait here.”"}}
```

只支持当前开篇第一非空白朗读行（可跳过已配置静默标题），与前章末尾 12 行内一个明确归属的独立引语重复；引用前章至多 6 行。完整引语正文须相同（只允许外层引号/行首尾空白差异），不能靠代词或后来当前行确认身份。前章必须已由分阶段独立审核接纳，原生分析、来源及哈希必须仍匹配。前章已接纳 role/span 必须唯一指向具名 speaker；当前 listener_status 保持 unknown，不推定听话人。

新 review 包包含 `prior_speaker[前章ID]@前章行号列表` 与 `speaker_continuity@当前行`。前者逐行引用前章原文，后者引用当前原文；两者均须新独立审核接受，不能复用 source 审核或由同一作者批准。前章证明与候选完整文档共同绑定 review target，accept 和后续 load 都会重验。字面重复只提名复核，不证明文学语义上的连续性；不相关或含歧义的复述须由独立审核拒绝。直接导入无独立回执的证明会被拦截，其他当前章/未来信息门槛不变。

## 本地客户端交接

每次使用 `python tools/audiobook.py analyze --project 路径 --chapter 章节ID --stage 阶段`。输入路径相对项目根目录。下表中 ref 指上一步返回的完整 `metrics.packet` 对象，包含 path 和 sha256。先读取对应文件，再生成独立的输入 JSON。不要修改原包。

| 阶段 | 参数或输入 JSON 字段 | 结果 |
|---|---|---|
| source | 加 `--dry-run` | 导出只含本章的提示和 metrics.source_key，无模型调用 |
| source | `--input draft.json`，含 source_key、author、body | 校验无历史 ID 的分析正文，输出原文审核包 |
| order | `--input order.json`，含 draft（source ref）、source_review，可选 recall 和 anchors | 只读取已经接纳的完整前缀，输出记忆、伏笔索引、原文及草稿 |
| review | `--input decision.json`，含 order（order ref）、author、action、可选 changes 和 speaker_continuity | 校验整合结果，产生含历史匹配证据 links 的待审包 |
| accept | `--input accept.json`，含 packet（review ref）和 review | 独占项目锁重放当前章，核验前缀、来源及审核，原子发布单章 |

仅 source 阶段省略输入且未指定 dry-run 时会通过既有模型账本请求一次初稿。每章用单独进程，可并行不同章，遵守已有额度和并发限制。单章超过 chunk-chars 默认 8000 字符时先导出再由外部编排。按原文、提示、路由和采样配置复用成功草稿。强制重做会产生新请求。外部客户端负责自己的预算、派发与独立审核，CLI 不会自动发起审核、重试或调用音频服务。所有包仅保存在书项目内。

## 复核与定稿

- body 只含 analysis 正文字段。action 取 unchanged（省略 changes）、patch（用 changes 整字段替换，例如整个 characters 数组）或 replace（changes 给出完整新 body）。
- source_review 和 review 分别绑定各自待审包的 target。独立审核者在原文和该包的基础上填写 reviewer、decision 和 checks。checks 是对象，键取包内 checks 数组的每一项，值是逐条结论数组，每条包含整数 line、该行逐字引文 quote 和 decision（accept 或 reject）。只有 approved 可以继续。作者与审核人不得同名。程序校验字段与绑定，无法认证人员身份或替代语义判断。
- 审核至少涵盖身份、声音、人物知情、公开演法、对话归属、伏笔。warnings 中 lexical_hint 为普通词面提示，不产生额外必填检查。编剧入口将此类命中放在 metrics.lexical_hints，已知姓名和别名的明确揭示边界仍硬拦。须逐条检查同义改写、否定指令、声线和身份的生效时刻。导演私有解释留在私有字段。修改后的公开提示在编剧入口再次筛查。
- 状态 status 保留旧值，优先用 planted、developing、resolved。certainty 表达 confirmed、inferred、uncertain。identity 用 new 或 continue。同名且无明显锚点的 uncertain 只能在有独立审核的流程提议复用，检查 links 后确认。多条同名候选必须消歧，不能猜 ID。
- 角色使用 mode 和 listener_status。听话人未知写 unknown 并省略 to，明确对象写 confirmed、to 和 recipient_evidence。身份不明用 speaker 值 unknown；发话人或表达形式仍未知时需先修订，不能进入编剧或声音分配。混合行用 beat.spans 覆盖整行，按 Unicode 字符从零开始，左闭右开，排除换行。核对剧本的原文顺序和发声者。
- 默认使用滚动前情。长程风险高时在 order 输入设置 `"recall":true`，可提供最多四个本章原文中的 anchors 检索历史事件。只查已接纳前缀，优先返回早期、最新及中间变化，最多 1800 序列化字符。观察 recall_candidates、recall_items、recall_chars 和 thread_reused。检索结果仅供导演复核。

例子仅展示 checks 中的一个键。缺项、错行、引文不存在、任何 reject 均不能通过。重复出现于同一行的风险可能有带方括号的独立键，直接使用包内原键。逐字比对只验证引文存在，相关性由审核人判断。

```json
{"negative_cues@3,8":[
  {"line":3,"quote":"屋里很静","decision":"accept"},
  {"line":8,"quote":"他忽然停住","decision":"accept"}
]}
```

## 恢复和回滚

独立审核未通过时保留失败包，修正当前步骤重新导出，禁止把失败结果作为历史。未接纳的旧包在前缀改变时重新 order，来源未变可复用初稿。

已接纳章节在上游改稿后，先重新接纳原文变动章，再运行 `analyze --memory-impact`。前缀摘要变化仅触发核对。比较滚动前情、伏笔索引、实际召回内容（忽略来源文件摘要）和接续的完整伏笔。内容相同时保留下游回执。普通投递内容变化可沿用现有 `--accept-stale-memory` 人工决定。实际召回 episodes 或接续 links 变化标记 reconcile_required，须重新整合审核。历史 order 和 review 包需要保留。原文、卷摘要和 Bible 的独立依赖校验继续生效。

重复 accept 同一结果不会覆盖，替换不同结果需明确加 --force 并归档旧版。恢复旧内容也需对当前前缀重放和审核。召回可单独关闭。按章发布，不提供跨章事务。性能对比须使用同文本、同预算，统计全部草稿、审核、重做和回放耗时及真实消耗。

## 跨字段复核

新 source 和 review 包都要求独立填写 `cross_field`，逐项引用 beat、行号及判断依据。检查角色快照与别名、场景 POV、事件、cue、同行区间、声音年龄、伏笔结果和章末状态。角色引语、已发生的动作和预期结果分开核对。新提示和审核标准会改变待审包摘要，旧待审包需重新生成，已验收历史不会自动重审。

- 身份未明时使用中性称呼、空 aliases 和 `identity_status=unknown`。焦点快照标 `focal_actor=true`，对应场景标 `focus_status=unknown` 并保持 POV 中性。同场已确认的其他人物可以发话。身份揭示处拆 beat。
- 发话归属未明保留 unknown，在 event 中同样不指名。多句涉及不同归属时拆 beat。程序用证据行、姓名首次字面出现、发话动词及短语筛查冲突。旧式无截止行画像不推断截止行。
- 源文措辞可能和真实语义不同。核查 warnings 的路径、截止行、后文位置及原文，按 warning.check 对应的键给出结论。结构通过不能证明所有推断正确。

## 回归复核与恢复

- 新审核包中每项 checks 都要给出独立判断及原文行号。键名如 `negative_cues@3,8` 要分别提供第 3、8 行的两条结论。即使没有词面警告，也要检查每处否定提示、声音快照截止行和场景 POV。旧字符串说明仅兼容历史回执。程序仍无法认证审核人身份和判断真伪。
- 数量缺单位时保留原数值。针对原文有数字、当前证据范围却没有对应单位的常见中文表达，分阶段审核会产生 unit_unverified 和 numeric_units 检查。结合前情的推算必须标明是推断。传统直接导入遇到该冲突会停止。
- confirmed 听话人需要 cue 当行直接称呼或明确指向的证据，仅出现人名不够。无法匹配时保留 unknown 并省略 to。明确 mode 的单人 cue 默认约束整行声音，混合引语、多人行需标注完整 spans。窗口之外的未知发话人不阻断本次编剧，命中窗口或校验完整剧本时仍须解决，不自动换成旁白。
- 阶段锁冲突在 50、100、200 毫秒后重试，仍繁忙时退出 3，返回 lock_busy、lock_scope、resume_stage 和 retryable。使用原参数及原输入续跑，不重新调用模型生成初稿。旧版待审包需按新提示重新导出，可复用已有正文。
- 历史召回每组只保留首次、最近及最近一次中间变化，仍遍历历史分片并复验依赖。尚无超长篇全流程性能结论。

### 提及、出场与听话人

分阶段分析同时保留原文首次点名和人物档案的证据边界。已点名但尚未出场的人物可以成为谈论对象。描述性字段触发 `mention_only@行号` 时，独立审核者须逐行检查 warning 中的 mention_line 和当前证据，排除身份揭晓、发话归属或人物在场的推断。点名不会提前解锁 POV、别名、音色和表演指令。词面筛查不能识别所有改写。

原文已出现的称谓也可按字面进入描述字段，走同一项 `mention_only` 复核。审核者要核对称谓本身在当时是否可见，不能用后来的档案反推当时已知真名或别名关系。

同一行引文中的省姓直呼、转向具名对象后以第二人称发问等明确线索，可触发 `indirect_address`。逐行复核发话人、动作对象、代词和实际听话人是否一致。只有外貌描述、同场或后文回答时，不得据此确认身份。证据不足时保留发话人和台词，设 `listener_status: "unknown"` 并移除 `to` 和 `recipient_evidence`。程序不会自动改写输入。

同一行明确称呼仍按直接证据检查。姓氏加称谓且已知同姓候选唯一、递物动作紧接引语等情形只进入 `indirect_address@行号`。逐行核对称谓指向、动作对象、代词及引语的实际听话人，证据不足时退回修改为 unknown 并移除 to 与 recipient_evidence。仅同场不能确认听话人。两个检查在 source 和 review 都需独立给出行号和判断依据，缺项不能进入下一阶段。未使用分阶段审核的路径仍严格拦截。

### 书级听话人案例

仅在本书 project.json 的 preproduction.address_cases 数组中登记特殊叙述动作。每项包含 chapter_id、line、speaker、to、quote（完整原文行，不含换行）。仅当章、行、全文、双方完全匹配，双方在该行已有身份依据且当行 recipient_evidence 引文包含双方名字，才提名 indirect_address。独立审核仍须核对，直接导入不享受此例外。新书默认无记录。迁移旧稿中靠扶肩安慰等动作推断的候选前，先人工核实并在本书登记，或保留未知。原文变化后旧登记失效。不要将真实案例和原文加入公共代码。

上一非空白行的具名递物动作（如递到某人面前）或具名定向发言，后接独立一行以“你”开头的单一引语，可提名跨行 `indirect_address`。中间仅可跳过完全空白或仅含空白字符的行，不能越过其他正文。必须在 recipient_evidence 中按实际行号逐行引用前行和当前行的完整原文（含缩进），双方身份在前行已有依据，不得引用后文回答。两行出现第三角色（含别名）、其他发话人或群体“你们”时不适用。只共现人名不能提名。仅模式匹配去除行首尾空白，原文、证据和行号不改写。

特殊相邻动作可在同一本书的 address_cases 增加可选 prior_quote（完整上一非空白行，保留原始缩进），quote 仍是 line 指向的当前发言原始全文。章、行、双方和两行全文必须精确匹配，前行仍需有朝向具名对象的动作线索；其他限制不变。通用路径和本书登记都只产生 `indirect_address@前行,当前行` 必审项（例如 `indirect_address@107,109`），source 和 review 的独立审核必须分别引用并接受两行，缺一行或拒绝任一行均不能继续。无独立审核的直接导入仍严格拦截，不自动确认或改写 to。

### 章节标题朗读范围

默认按全文编剧。若第一行是无需播报的编号章回标题，在 `project.json` 对应的 `chapters[]` 条目中显式设置 `"source_title_line": 1`。仅支持接入模块标准的“第…章/回”格式且后面必须有正文。自定义标题、番外和其它位置暂不自动排除。拆章不自动启用此设置。

编剧 SOURCE 从正文首个非空行开始，保留原始行号。原文、文件 SHA、导演分析与 Unicode 行内坐标保持不变。计划记录此设置，改变设置须重新生成或导入并复核。检查点按编剧窗口校验，发布前按整章朗读范围校验。发声归属按字母数字对齐，独立全文对照另检查标点。

外部 PRECAST 验证器须先核对任务包绑定的原文和导演稿 SHA，再调用
`validate_voices(doc, source, plan, aliases, source_title_line=packet.get("source_title_line"))`。
四参数调用仍要求原有范围。不得从编剧稿自行推断跳过哪些行，也不接受任意正文行白名单。函数通过不代表已完成独立审核、锁声或渲染审批。

## Legacy provenance inventory and non-destructive staged replay

A legacy chapter body and an independent-review file are valuable evidence, not automatically a current semantic receipt. PRECAST (including partial diagnostics) still requires a genuinely accepted staged document. Use the optional read-only inventory first:

```sh
python tools/legacy_director_audit.py --project project.json --chapters chapter-001,chapter-002 --evidence explicit-evidence-refs.json
```

Evidence manifest is an explicit list of `{chapter_id,path,sha256}` local references, never a recursive private archive search. Audit reports are content-addressed under output_dir/legacy-audit; source and analysis inputs are not rewritten. Missing evidence is recorded separately from invalid native receipts and verified current native reviews; render_ready is always false. Unknown attribution remains held even when a native review verifies. A matched old receipt status is explicitly `legacy_provenance_matched_NOT_native_approval`.

The audit recognizes only a conservative flat old evidence convention: chapter_id, author, reviewer (distinct nonempty strings), approved decision, source_sha256 (raw source bytes), body_sha256 (canonical digest of the current BODY_KEYS plus optional closing_state). Other older schemas/receipt hashes, missing fields or differing resolved bodies remain unmapped/gapped, not rejected as worthless and not guessed into approval. Raw file SHA must match before inspection. Hash matches alone cannot prove reviewer independence, actual semantic work or current stage scope. An independent person must examine the actual archived source/draft/resolved-body/review provenance and tell whether it relates to the exact current facts. Do not fabricate a flat receipt to make inventory green; a normalization claim is not original evidence. Current native receipts are verified through normal load_chapter with history/source dependencies, not through this old convention.

### Earlier spoken titles are not actor/voice identity

The same review-only distinction applies to private scene.shift and role.want: a prior literal reference may be discussed as a topic or intended action without establishing that later person as the present actor. It generates a separate mention_only check per affected field/cue. Review must reject actual unsupported interaction, specificity, completion or identity binding. This does not permit a future speaker/to/POV/voice or public play/avoid cue, and does not advance any identity boundary. Direct strict validation without the actual staged review path remains closed. Correct genuine early speaker errors separately; do not rename/alias an unknown person to make these intent fields pass.

An early character traits entry may describe a title/name already literally mentioned in source, before the referenced person's actual identity/appearance evidence. Like knowledge/event descriptions, this creates a mandatory `mention_only@line` independent verdict, never automatic acceptance. The reviewer must distinguish a third party's allegation/reference from a self-identity, relationship or voice claim. Names/aliases/POV/speaker/voice cues do not gain that exception; binding language and direct speech assertions still hold, and strict validation without independent-review warnings still rejects the early reference. This does not advance identity_windows or create a canonical alias.

### Safe reuse uses existing stages, not a receipt adapter

1. Freeze an inventory of original project/source/analysis/receipt hashes. Keep the original 68 legacy files and 20 current-stage documents intact. Counts of files or preliminary reviews are not counts of current approvals.
2. Use a new versioned output timeline. One supported local arrangement is a sibling project configuration **in the same book root**, same book/chapter/source IDs and exact source paths, with a new dedicated output_dir. Move derived *paths* such as preproduction.bible into that output directory as required by Project validation; do not copy/unlock an approved Bible or relax preproduction.required. Preserve production config untouched. The new timeline is migration-only, not production ready. If other configured paths or voice catalogs cannot be safely isolated, stop and identify that configuration dependency.
3. Reuse an exact existing BODY_KEYS body (summary/beats/characters/threads/pronunciations/uncertainties, optional closing_state) as a **proposal**, using `analyze --stage source --dry-run` to obtain current source_key, then source input `{source_key,author,body}`. Do not copy semantic_review, memory/receipt fields, or claim old author review is current. Preserve unknown facts. Do not silently drop legacy thread IDs or modify source to force import: source-only proposal IDs/history may need explicit evidence-grounded reconciliation. Unsupported old body schemas require a documented pending proposal and review, not blind key renaming.
4. Obtain real independent source_review for the exact generated target/checks, then native order against the *new accepted prefix* in chronology; review unchanged/patch/replace only when justified; obtain genuine independent final review for that exact packet; native accept/load. Existing old independent evidence may reduce rereading only where a real reviewer verifies exact facts/current scope, and may be cited as provenance. It is never mechanically re-signed as a new target. No new draft-model generation is required if the reused body is valid; gaps require actual review/correction, not missing approval placeholders.
5. Existing later staged receipts can depend on the original early prefix. Filling an earlier prefix changes ordered/memory/history dependencies. Keep the old 20 receipts in the original timeline; do not copy them into the new one and claim validity. Reuse their source content/evidence where verified, but regenerate/reconcile/review required current targets in the versioned timeline. Native failures are evidence of a dependency gap, not a reason for accept-stale/history overrides.
6. After each genuine accept, verify raw source/original artifact hashes unchanged and audit new readiness. Unknown speaker/mode remains held for writer/voice/PRECAST strict preparation; #19 partial preparation requires an actual staged receipt and is not a legacy bypass. Approved analysis is still not Final Bible/cast/voice/render approval. Promotion or production use is a separate actual readiness decision; this tool neither copies nor promotes artifacts.

DEV validation uses synthetic old conventions and current native stages only. It does not establish that any of the private 32 old review files has qualifying provenance, or that every legacy body can migrate unchanged. Dot must replay small representative chapters, inspect exact evidence gaps and report qualified stages honestly before expanding. No provider/model call, new approval or rendering is performed by the audit.
