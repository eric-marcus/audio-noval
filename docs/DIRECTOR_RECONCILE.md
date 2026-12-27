# V5.1 长篇逐章审核

在项目的 `preproduction` 中设置 `"semantic_review_from": "实际起始章ID"`，从该章起强制使用下列流程。起点之前的成果仍按原契约读取。此设置参与 Bible 签名，已定稿项目切换前应做好版本安排。没有该设置时允许旧版制作，已由新版接纳的章节仍须走新版替换。测试和回放只使用临时项目。

## 本地客户端交接

每次使用 `python tools/audiobook.py analyze --project 路径 --chapter 章节ID --stage 阶段`。输入路径相对项目根目录。下表中 ref 指上一步返回的完整 `metrics.packet` 对象，包含 path 和 sha256。先读取对应文件，再生成独立的输入 JSON。不要修改原包。

| 阶段 | 参数或输入 JSON 字段 | 结果 |
|---|---|---|
| source | 加 `--dry-run` | 导出只含本章的提示和 metrics.source_key，无模型调用 |
| source | `--input draft.json`，含 source_key、author、body | 校验无历史 ID 的分析正文，输出原文审核包 |
| order | `--input order.json`，含 draft（source ref）、source_review，可选 recall 和 anchors | 只读取已经接纳的完整前缀，输出记忆、伏笔索引、原文及草稿 |
| review | `--input decision.json`，含 order（order ref）、author、action、可选 changes | 校验整合结果，产生含历史匹配证据 links 的待审包 |
| accept | `--input accept.json`，含 packet（review ref）和 review | 独占项目锁重放当前章，核验前缀、来源及审核，原子发布单章 |

仅 source 阶段省略输入且未指定 dry-run 时会通过既有模型账本请求一次初稿。每章用单独进程，可并行不同章，遵守已有额度和并发限制。单章超过 chunk-chars 默认 8000 字符时先导出再由外部编排。按原文、提示、路由和采样配置复用成功草稿。强制重做会产生新请求。外部客户端负责自己的预算、派发与独立审核，CLI 不会自动发起审核、重试或调用音频服务。所有包仅保存在书项目内。

## 复核与定稿

- body 只含 analysis 正文字段。action 取 unchanged（省略 changes）、patch（用 changes 整字段替换，例如整个 characters 数组）或 replace（changes 给出完整新 body）。
- source_review 和 review 分别绑定各自待审包的 target。独立审核者在原文和该包的基础上填写 reviewer、decision 和 checks。checks 是对象，键取包内 checks 数组的每一项，值为具体行号和判断依据。只有 approved 可以继续。作者与审核人不得同名。程序校验字段与绑定，无法认证人员身份或替代语义判断。
- 审核至少涵盖身份、声音、人物知情、公开演法、对话归属、伏笔。warnings 是首次字面出现提示，若出现需另填 future_terms 的判断依据。须逐条检查同义改写、否定指令、声线和身份的生效时刻。导演私有解释留在私有字段。修改后的公开提示在编剧入口再次筛查。
- 状态 status 保留旧值，优先用 planted、developing、resolved。certainty 表达 confirmed、inferred、uncertain。identity 用 new 或 continue。同名且无明显锚点的 uncertain 只能在有独立审核的流程提议复用，检查 links 后确认。多条同名候选必须消歧，不能猜 ID。
- 角色使用 mode 和 listener_status。听话人未知写 unknown 并省略 to，明确对象写 confirmed、to 和 recipient_evidence。身份不明用 speaker 值 unknown；发话人或表达形式仍未知时需先修订，不能进入编剧或声音分配。混合行用 beat.spans 覆盖整行，按 Unicode 字符从零开始，左闭右开，排除换行。核对剧本的原文顺序和发声者。
- 默认使用滚动前情。长程风险高时在 order 输入设置 `"recall":true`，可提供最多四个本章原文中的 anchors 检索历史事件。只查已接纳前缀，优先返回早期、最新及中间变化，最多 1800 序列化字符。观察 recall_candidates、recall_items、recall_chars 和 thread_reused。检索结果仅供导演复核。

## 恢复和回滚

独立审核未通过时保留失败包，修正当前步骤重新导出，禁止把失败结果作为历史。前缀改变时重新 order，来源未变可复用初稿。重复 accept 同一结果不会覆盖，替换不同结果需明确加 --force 并归档旧版。恢复旧内容也需对当前前缀重放和审核。召回可单独关闭。按章发布，不提供跨章事务。性能对比须使用同文本、同预算，统计全部草稿、审核、重做和回放耗时及真实消耗。

## 跨字段复核

新 source 和 review 包都要求独立填写 `cross_field`，逐项引用 beat、行号及判断依据。检查角色快照与别名、场景 POV、事件、cue、同行区间、声音年龄、伏笔结果和章末状态。角色引语、已发生的动作和预期结果分开核对。新提示和审核标准会改变待审包摘要，旧待审包需重新生成，已验收历史不会自动重审。

- 身份未明时使用中性称呼、空 aliases 和 `identity_status=unknown`。焦点快照标 `focal_actor=true`，对应场景标 `focus_status=unknown` 并保持 POV 中性。同场已确认的其他人物可以发话。身份揭示处拆 beat。
- 发话归属未明保留 unknown，在 event 中同样不指名。多句涉及不同归属时拆 beat。程序用证据行、姓名首次字面出现、发话动词及短语筛查冲突。旧式无截止行画像不推断截止行。
- 源文措辞可能和真实语义不同。核查 warnings 的路径、截止行、后文位置及原文，逐项解释 future_terms。结构通过不能证明所有推断正确。

## 回归复核与恢复

- 新审核包中每项 checks 都要给出独立判断及原文行号。键名如 `negative_cues@3,8` 要在同一条解释中逐一引用 L3 和 L8。即使没有词面警告，也要检查每处否定提示、声音快照截止行和场景 POV。仅换行号的重复解释无法通过。程序仍无法认证审核人身份和判断真伪。
- 数量缺单位时保留原数值。针对原文有数字、当前证据范围却没有对应单位的常见中文表达，分阶段审核会产生 unit_unverified 和 numeric_units 检查。结合前情的推算必须标明是推断。传统直接导入遇到该冲突会停止。
- confirmed 听话人需要 cue 当行直接称呼或明确指向的证据，仅出现人名不够。无法匹配时保留 unknown 并省略 to。明确 mode 的单人 cue 默认约束整行声音，混合引语、多人行需标注完整 spans。窗口之外的未知发话人不阻断本次编剧，命中窗口或校验完整剧本时仍须解决，不自动换成旁白。
- 阶段锁冲突在 50、100、200 毫秒后重试，仍繁忙时退出 3，返回 lock_busy、lock_scope、resume_stage 和 retryable。使用原参数及原输入续跑，不重新调用模型生成初稿。旧版待审包需按新提示重新导出，可复用已有正文。
- 历史召回每组只保留首次、最近及最近一次中间变化，仍遍历历史分片并复验依赖。尚无超长篇全流程性能结论。
