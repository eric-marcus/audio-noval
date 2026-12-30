# 上下文听话人：显式假设和独立裁决

仅在原生身份/时序已成立，但直接称呼规则不足时使用。此接口不建立全局昵称/描述别名，不推定新角色，不自动确认听话人。现有 direct、same-line、adjacent 和本书 address_cases 规则不变；无显式证明仍按原规则拦截，不为通过而降为 unknown。

在 `analyze --stage source --input draft.json` 的输入**顶层**添加 listener_proofs（不放进 body）。也可在 ordered 的 `--stage review` 请求顶层添加/替换该数组；缺省继承 source/order 包的证明，显式 [] 仅移除证明，不能绕过正常听话人检查。

```json
{"project_id":"harbor-demo","chapter_id":"arrival","source_sha256":"<original UTF-8 bytes SHA256>","line":3,"speaker":"周宁","to":"林青","kind":"referent","referent":"蓝衣少年","identity_evidence":[{"chapter_id":"arrival","start_line":1,"end_line":1,"quote":"周宁与林青坐在桌前，林青穿着蓝衣。"}],"evidence":[{"chapter_id":"arrival","start_line":2,"end_line":2,"quote":"周宁看向蓝衣少年。"},{"chapter_id":"arrival","start_line":3,"end_line":3,"quote":"“你要走吗？”"}]}
```

数组每项绑定项目、章、原始来源字节 SHA、当前行、精确 canonical speaker/to，以及两类完整单行原文证据（保留缩进，不含换行）。identity_evidence 至多六行，须位于当前 cue 或更早，并覆盖当前角色快照已有身份依据。除下述 unresolved_speaker、observed_listener、observed_speaker 的受限观察外，双方须已按原生规则具名稳定可知，不能把通用代词当 canonical ID、不能用当前后文或未见/unknown 身份补名。已经验证的 #17 speaker_continuity 仍只在其原有限定处生效，不扩展到新听话人身份。

每章最多 128 项不同 cue/speaker/to 假设；这是资源上限，不是自动认可或审核预算。原 8 项上限不足以表示整章的多个待审听话人。每项仍分别产生两类逐行必审项，不能以抽样或全章一次 accept 代替。缺少证明的其它角色仍须满足原生规则。

`as_of_line` 是人物整份描述快照的时间边界，不等于名字首次出现行。早期原文出现姓名并不能使后期状态、知识、声音描述在早期成立。早期 cue 应提供真实的当时快照（保留可证的描述身份，不借后文补 canonical 名称），或诚实 hold；此接口不回写快照、不放宽 identity_windows，也不把名字字符串视为语义身份认证。

evidence 是完整局部窗口：含当前行和至少上一非空白行，跨度最多 16 个原始行，不能跳过窗口里的任何非空白行；未来最多到 cue+8。referent 必须在 cue 及以前窗口中原样出现。它只是让独立读者裁决描述/昵称与既知人物的关系，不把字符串写入 aliases。

`kind:"question_response"` 则不提供 referent，cue 须确为问句；完整窗口须包含后续明确对白。候选分析中首个后续对白行必须唯一归属 to；缺失回应、unknown 或竞争回答者先拦截。后文可用于独立对话裁决，**不得**放进 role.recipient_evidence，也不能证明 cue 时尚不可知的身份。recipient_evidence、人物知识、声音、别名和其它 native 时间规则继续执行。

回答前问或向同一听话人继续发话（含反问、无需后续回应）可显式使用 `kind:"dialogue_context", "anchor_line":2`，不提供 referent。anchor_line 须早于 cue，且在同一完整窗口内，指向候选分析里紧邻的上一对白行：回答要求该行发话人为当前 to、原文确有问号，且没有指向第三人的 confirmed 听话人；继续发话要求该行与当前 speaker/to 相同且 confirmed。该行的 span/role 发话人必须一致。不能跳过中间的已声明对白或未标注的引号原文；带引用的叙述也保守 hold，可换用确有来源的其它证明或报告不足。没有这样的锚点不会自动改成 unknown 或构造昵称。前一 confirmed 假设本身仍须原生证据或其自己的完整独立裁决；本接口不能让未审锚点自证。

这只是让局部对话关系进入独立审查，不能机械地断言相邻发话一定是回答或反问一定延续。独立读者必须对照完整窗口，核定先前问题的实际对象、接续关系、修辞语义和所有竞争人选；证据不足应拒绝或保持歧义。仍使用下面完全相同的两轮逐行裁决和 source/order/accept/load 哈希重验。无需新增 API、模型调用或付费服务。

### 非问句回应与实际听众

形式请求、自我介绍等非问句也可能引出回应；惊讶短答可能夹在请求与实质答复之间。表演、模仿或假想话语中的称呼也不一定是当前说话人的真实听众。对此不要编造问号、昵称、下一位答话人或改写原角色。可显式提名 `kind:"interaction", "relation":"response"` 或 `"relation":"audience"`，并提供早于 cue、位于完整窗口内的 `anchor_line`；不提供 referent，其余身份、来源和逐行证据字段照旧。

response 的 anchor 须是当前 to 的已声明对白，若其听话人 confirmed 则须为当前 speaker；不要求问号。中间只能有这两人的已声明对白，不能藏掉第三人或未标注的引号发言。完整的请求—惊讶—答复都须进入窗口和逐行独立审查。audience 的 anchor 可为原文叙述/动作，不要求该动作先有对白 role，也不要求后续一定出现听众答话；不能从某个姿势正则或仅人名共现自动确认方向。它是明确待审的来源关系提议，独立读者必须核定真实互动及排除竞争/无依据的对象。动作或后续反应不证明尚未出现的身份，不能改变 cue 前知识边界。

interaction 的每一条 identity/context 裁决（source_review 和最终 review 都包括）除下面原有字段外，还须提供 `actual_speaker`（严格匹配原 role 的 speaker）、`speech_scope:"actual"`，并在 rationale 中增加两个非空理由字段 `audience` 和 `embedded_speech`。前者说明真实听众的来源依据并排除其它在场对象；后者区分实际发话与引用/模仿/假想内部的说话人和称呼，没有嵌套话语时也明确说明。resolved_to 仍是实际听众，不是模仿台词内部的对象。通用 accept、旧四项理由、内部引用对象代替实际对象、缺项、歧义或拒绝均不接纳。新 listener_targets 带 speaker/relation 并与审核目标一起绑定，不能复用旧回执。

这条路径没有给代码增加文学语义识别能力：完整来源包可以提名，但不能证明人物关系；真正的独立语义审核仍须有依据地裁决。若独立读者无法分清真实说话人/听众，或只有人名共现、无支持的指向猜测，应拒绝或保持歧义。不能为了通过而自动填写这些字段。本功能不拆改 accepted body、不把引述内人物添加为实际 speaker，也不创造 aliases。

## 两轮独立审查

### 可观察听众、未知真实身份

原生人物快照已允许中性描述和 `identity_status:"unknown"`。它可表达眼前某个人，不等于已知 canonical 身份。若来源足以唯一定位该当地听众，可显式使用 `kind:"observed_listener"`：to 精确匹配本章一个 unknown 身份快照的中性描述（如原文“青衣少女”），aliases 必须为空，不能在 project.aliases 中映射到其它人物；该描述必须逐字出现在 cue 及以前被 identity_evidence 引用、且被快照依据覆盖的来源行。快照全部证据和 as_of_line 都不能晚于 cue。identity_evidence 在此证明当时的可见人物，不证明真实姓名；已知 speaker 的当时身份证据仍须提供。

referent 是局部窗口中实际使用的称谓/描述（如“姑娘”），不能仅为通用代词；不提供 relation/anchor_line。保留原 role 的 dialogue、confirmed 方向和非未来 recipient_evidence。数组仍绑定书、章、原始 SHA、cue、完整窗口与单项审核，不创造跨章人物 ID，不把后来出现的姓名回填到早期 to，也不将两名相似人物合并。只允许独立读者确认“当时此处所指的是这个可观察人物”；多个同样描述的人都可能时必须保持歧义。原文没有确切描述、现有中性标签包含猜测或注释时，应纠正尚未接纳的来源提议或 hold，不能给已接纳稿静默改名。

每行 source 和最终 review 裁决须有原四项及 audience、embedded_speech、uncertainty 七项理由，actual_speaker 精确匹配原角色、speech_scope 为 actual，并显式设置 `listener_scope:"source_local", "canonical_listener":null`。resolved_to 是原本地描述。缺少 null 字段、填入未来姓名、全局范围、竞争对象或拒绝/歧义均不能接纳。若 speaker 本身未知，仍须保持 speaker unknown，并额外声明 speaker_status unresolved，沿用未知发话人的冲突 span/role 检查。

本路径不分配声音，不改变 writer/cast/render 的发话归属、Final Bible 或其它制作检查。仅观察到听众不能授权其发话，也不能生成 alias；未来身份揭晓须独立按原生时序处理。已知实际 speaker 的准备资料只使用其原有发话归属；unknown speaker 仍在原生 attribution/voice/PRECAST 门槛 hold。审核理由必须真实来源于原文，不能把填满字段当作语义唯一性的证明。

### 未知发话人、已知听话人

听话人可知不代表发话人可知。已有原生唯一姓氏/称谓规则可处理部分 unknown speaker 情形，继续使用，不必改写。超出原生规则、但原文仍支持听话人时，可显式使用 `kind:"unresolved_speaker", "speaker":"unknown", "to":"林青", "referent":"蓝衣师兄"`。不提供 anchor_line/relation。原角色必须本来就是 speaker unknown、mode dialogue、listener_status confirmed，recipient_evidence 非未来且准确；不把 mode unknown/inner、自言自语或群体对象变成已知外部听众。referent 必须是 cue 及以前完整窗口中的原样称谓/描述，不能只是通用代词，不能借未来身份或后续回应给听话人补名。identity_evidence 此时只证明 to 的当时稳定身份；没有也不需要虚构 speaker 的身份依据。

该 cue 的所有非旁白 span/role 必须仍为 unknown dialogue；不允许同一行藏入已知发话人或冲突模式。复杂混合发话行若不能在此粒度明确绑定，保守 hold。该机制不自动建立匿名角色、别名或声音。缺少证明或无独立回执的直接导入仍沿原生规则处理。

两轮每条 identity/context 裁决都须保留原四项理由，并增加 audience、embedded_speech、uncertainty 三项理由；明确已知听众的依据、排除竞争对象，区分内部引用，并说明为什么发话人仍然未明且不能据此命名/配音。同时要求 `actual_speaker:"unknown", "speech_scope":"actual", "speaker_status":"unresolved"`；resolved_to 只能是所提已知听话人。缺字段、补造发话人、歧义、竞争对象或拒绝裁决不能通过。title/gesture 的语义唯一性仍由真正独立读者判断，字符串出现不等于语义认证。

source/order/最终 review/accept/load 可保存这一经过双重审核的来源观察，但不把分析已接纳误当成可编剧/可发声。原生 attribution、writer voice validation、PRECAST、cast/render 入口保持原规则：unknown speaker 仍会 hold，不能分配 unknown 音色或替换成 narrator。若后续有当时可用的新依据，须按原有 reconciliation/最终独立审核重新提出发话归属；听话人证明本身不提供此依据。

source/order/review/accept 仍按[逐章审核](DIRECTOR_RECONCILE.md)走。登记证明只产生假设包，不发布 confirmed 状态。新增动态必审项：

- listener_identity[i]@身份行号列表：核对 cue 前身份依据。
- listener_context[i]@上下文行号列表：逐行裁决指代、所有竞争人选及实际问答。

包中的 listener_targets 给出每项精确 to 和 cue 行号。source_review 和最终 review 都必须由不同于该阶段 proposer/author 的 reviewer 给出新裁决；普通 accept 文本、旧审核或缺项不够。每个必审行在原有 line/quote/decision 之外还必须包含：

```json
{"line":2,"quote":"周宁看向蓝衣少年。","decision":"accept","resolved_to":"林青","identity_cutoff":3,"competing_targets":[],"rationale":{"identity":"说明 cue 前已知身份，不能借后文补名","referent":"对照完整来源解释描述，并排除每个真实竞争者","dialogue":"解释实际发话/回应为何支持该听话人","epistemic":"后续回答只用于审查，不代表当时人物/读者已知未来身份或事实"}}
```

quote 须是该行完整原文；identity_cutoff 必须是 cue 原行号，resolved_to 必须匹配所提身份。竞争者仍未排除时列在 competing_targets 并拒绝/保持歧义；非空 competing_targets、ambiguous/reject、错行/错目标/裁剪引文、缺理由或同一作者均不能通过。代码不声称能自动判定文学语义的唯一指代：两个蓝衣人物都合理时，独立审核必须如实标记歧义，不得伪造空竞争列表。

证明与分析、source/order 引用及 review target 一同哈希绑定；accept 会重放，load 会重验书/章/来源、身份及裁决。过期来源、后见身份或直接导入无独立回执的 listener_proofs 都拒绝。该机制不改变原文或自动重写角色，只允许有来源且被独立裁决的原提议继续；不触发模型或渲染。

离线测试：`PYTHONPATH=tests:tools python -m unittest test_listener_proofs test_reconcile test_speaker_continuity test_precast`。全部为临时合成输入，技术通过不代替真实章节的独立语义裁决。


### 时间版本与同一行的独立台词

observed_listener 可保留同一中性描述的多个 unknown 快照。按 as_of_line（缺省证据最后行）选 cue 前最新版本，identity_evidence 须覆盖该版本的原文描述；更晚版本保留但不能证明早期身份。重复时间点或任一版本的已知身份/别名冲突仍 hold。多个版本是否真为同一当地人物仍须独立读者核定；同描述的不同人物不能伪装成时间序列。

混合行可在证明中提供 speech_span：{start:0,end:12,quote:"精确台词切片"}，使用原始行的零基 Unicode 半开区间，必须严格匹配已有的一个 dialogue span 及其 speaker。每条 source/final identity/context 审核行都须回填完全相同的 speech_span，同时 quote 仍引用完整原始行。两项不能互换。没有 span 的旧证明仍保留整行冲突保护；有 span 只限定该项裁决，不把另一段的 unknown 发话人变为已知，不放宽原生全行覆盖或 cue/span 一致性。相同 line/speaker/to 的重复角色仍保守 hold；本接口不自动拆段或改写原稿。发话归属未决仍禁止进入声音制作。


### 因果事件、群体与转述

若原文只有敲门等可观察事件，未逐字给出“敲门者”一类人物标签，observed_listener 可额外提供 observation（完整单行 chapter_id/start_line/end_line/quote）。该行须在 cue 及以前，同时列入 identity_evidence 与完整 evidence 窗口，并被所选 unknown 快照依据覆盖。标签只能是对事件参与者的中性来源描述，不是姓名或跨章 ID。保留空 aliases、无全局映射、source_local 与 canonical_listener null 等限制。代码不从敲门声判断人数或具体对象，不能凭后续回答回填身份；没有可证的唯一互动关系就保持歧义。

每条 source/final 裁决除原七项理由外，须增加 observation 理由，并重复精确 observation 对象，独立解释事件为何支持当前回应方向、为何排除其它参与者及哪些事实仍未知。仅有声音不等于已知人物，填写字段也不等于完成真实语义审查。

未知 speaker 对已知对象发话可沿用 unresolved_speaker；前文有群体时，审查必须核对完整窗口。原生 listener_status unknown 并省略 to/recipient_evidence 是真正歧义的正确表达，不应为继续生产而伪称 confirmed。

mode reported 表示转述，不自动把历史引用中的受话人作为当前外部听众。若无当前听众，使用 listener_status none、省略 to/recipient_evidence，在有原文证据的 event/surface 等内容字段保留历史称呼/被劝告对象；保留原文及 reported 模式，不添加现在的 dialogue 或虚构声音。已存在的实际受话人信息不应删除，而应放在准确的来源时境里。若确有当前听众，其方向仍须按独立来源规则审核。以上转述表示无需放宽验证器。


### 可观察本地发话人、稳定已知听话人（#36）

原文能确定“此处戴帽旅人在对林青说话”，并不意味着已知旅人的 canonical 身份或声音。字面直接称呼已有原生支持，无需仅为通过而添加证明；若确需上下文裁决，可使用顶层 listener_proofs 的 `kind:"observed_speaker"`，speaker 保留原文可观察描述，to 使用当时稳定可知姓名，referent 必须精确等于 speaker。不添加 observation、anchor_line 或 relation，不改为 canonical 人物，不把明确的听话人降为叙事未知。

其余来源绑定和完整窗口沿用本接口：project/chapter/原始 SHA、cue、非未来 identity_evidence、完整原始单行 quote；speaker 须有 cue 前可用的最新 unknown 快照，所有同描述版本都须保持 unknown、空 aliases、唯一快照时间，无全局 alias 映射；所选快照依据及 identity_evidence 须包含原文原样描述。to 仍必须满足稳定已知身份与原生时序。双方均未知、未观察到该人物、通用代词、同描述多人不唯一、借未来姓名、竞争发话或不确定 mode 均不能据此成立。

角色保留 dialogue、confirmed、精确 recipient_evidence。没有 speech_span 时，该行所有非旁白发话标注须保持同一本地 speaker/dialogue；如使用已有 speech_span，必须匹配一个实际原生精确台词区间，审核也须回填，不放宽原生完整覆盖或 cue/span 一致性。

source 与 final 的每条 identity/context 裁决除既有 identity/referent/dialogue/epistemic 四项外，还须有 audience、embedded_speech、uncertainty 七项完整理由，并显式给出：

```json
{"actual_speaker":"戴帽旅人","speech_scope":"actual","speaker_scope":"source_local","speaker_status":"observed_identity_unknown","canonical_speaker":null,"competing_speakers":[]}
```

这些字段补充既有 resolved_to、identity_cutoff、competing_targets、line/完整 quote/accept，不替换它们。独立读者必须真正分别排除发话人与听话人歧义，不能机械填空数组。两名相似本地人物仍有竞争时保持 ambiguous/reject；任何非空竞争列表、canonical 名称回填、缺项/拒绝/同作者或过期裁决均 hold。Python 只验证来源绑定和完整审核，不判定文学指代唯一性。

私有回放：仅在未接纳的 source draft 或有依据的 ordered 纠正中选择该 kind，保留原描述与接受前后源字节；检查生成的 listener_targets 和全部必审行，完成真实独立 source/final 审核，再 accept/load。不能给旧证据改名或复制批准。接纳只记录来源关系：不建立角色身份、声线、跨章连续性或 alias；严格 PRECAST 对未批准 speaker 继续 hold，allow-unresolved 仍是部分准备，不能当成可编剧/可渲染。真实十二项关系须由 Dot 私有逐项回放并验收。
