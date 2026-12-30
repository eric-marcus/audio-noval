# AI 自主选角（正式制作）

已有真实外部试音/独立听审可使用显式、离线且单独标记来源的
[casting-reuse](EXTERNAL_CASTING.md) 准入路径。它不伪造原生派工，不自动补听或合成；
证据不完整仍 hold，只有完整选角通过后才可走原生 Bible 批准。

使用已经审定的导演总纲和仍为草稿的 Bible。`casting-auto` 是新的 AI 自主选角入口，不要求填写人工评分表或指定每个角色的声音。原来的 `casting-plan`、`casting-audition`、`casting-score`、人工 `approve-bible --input` 仍作为显式手工/旧版路径保留；它们不等同于自主听审通过。

## 操作

先使用 `casting-catalog` 检索本书语言的真实 Fish 公共音色，保存返回的 `artifacts.catalog`。较大的音色目录可以按已有目录格式合并多次检索收据（所有 ID 仍必须存在于实际 provider evidence）。在确认 `--model` 是当前配置账户支持音频输入的模型后，用同一批 CLI 参数预演并执行：

```bash
project=books/my-book/project.json
catalog='artifacts/casting/catalogs/<actual>.json'
model='<explicit-audio-capable-model>'
# 下列预算只是示例，按实际授权填写，默认均为 0。
python tools/audiobook.py casting-auto --project "$project" --input "$catalog" \
  --review-engine gemini --model "$model" --max-candidates 6 \
  --max-requests 40 --max-audio-seconds 600 --max-model-calls 40 \
  --max-provider-microusd 0
# 核对上一步 artifacts.casting_plan、metrics.plan_sha256 与预算后执行以下命令。
python tools/audiobook.py casting-auto --project "$project" --input "$catalog" \
  --review-engine gemini --model "$model" --max-candidates 6 \
  --max-requests 40 --max-audio-seconds 600 --max-model-calls 40 \
  --max-provider-microusd 0 --approved-sha256 '<exact-plan-sha>'
# 仅在完整通过且没有独立 Bible 疑问时使用产物（无需人填写角色音色）
python tools/audiobook.py approve-bible --project "$project" --input '<artifacts.casting_approval>'
```

当前只实现 Gemini **原生音频**后端，`--review-engine` 为明确的适配器边界；`--model` 必填，可配置模型名称，不暗中换模型。实际响应 `modelVersion` 和 usage metadata 原样保留。没有宣称普通文本模型或任意 OpenAI-compatible 服务具备音频能力。Gemini 密钥、可信额度与费用报价仍使用项目既有环境变量和执行账本。默认不授权额外供应商费用，不调用真实 API 的预演只建计划。

## 评选与门禁

- 角色画像保留分析引用、原文证据、年龄/性别及明确可听见的声音特征硬约束、审美偏好、未知项。明显矛盾的角色年龄/性别描述不猜定；元数据筛选只使用已验证供应商收据。没有可用元数据的候选仍需听审，不视作匹配。明确音色特征（如童真、清亮、衰老感、中气/共鸣、沙哑、音域、气息虚弱）进入实际听审的必要条件，并要求指出对应试镜时间段。冲突描述留作场景偏好。
- 针对角色从原文选择代表性可归属对白或独立旁白，以场景、情绪、角色画像相关性、章节差异优先，张力仅作补充。核心角色最多四条；普通配角两条。试演文本保留来源和原词，规整空白；明确描述犹豫的、单行有引号的中文角色对白可在试镜中加入一个“嗯，”作为保守口语化，使用现有单语气词证据校验，完整保留原句、试读句和理由。只改变试镜，不修改正式小说原文或剧本；其他情况维持原句，不自由改写小说语义。无明确对白时，可使用证据里的角色相关旁白作为**标明的 rehearsal**，不伪装为角色说过的话。只有一条有效原文时用不同演法，并标记有限素材风险；没有有效素材则明确 unresolved。目录中可以提供已有且经原文验证的试镜素材覆盖。
- 每轮核心角色最多三名候选、普通配角最多两名，同一角色全部候选使用相同试镜台词和 S3 编译参数。每名候选真实合成完整 WAV，不裁掉后半试镜；按实际 PCM 帧修复临时听评分辨率和流式 WAV header，原始响应保留。模型收到无 Fish ID/营销描述/排序的盲槽及真实 PCM 多音频，先独立检查角色身份、必要声音特征与每条试听时间点，再评估贴合度、情绪跨度、清晰度、自然度、跨台词音色一致性。全部维度至少 3/5、所有必要条件明确 pass 才允许选中；弱通过及素材限制记录风险。重要共场角色额外对比真实声音，明显相似则拒绝。非共场的低频配角可复用声音，核心角色不能复用。
- 拒绝所有候选时，自动扩展到本次目录计划中下一批候选；单角色至多 `--max-candidates`（1..6）。六候选池和输入目录都是受明确预演 SHA 约束的，不在运行时偷偷重新索引其他目录或增加付费调用。若合格候选不足、供应商失败或预算耗尽，则保留完整已产生的音频/评分、已选角色与 unresolved，不生成“已通过”的全书审批。进一步外部目录检索需要新的明确计划和授权；同一有效计划可按原 SHA 续跑，复用已完成真实缓存。
- `casting-auto` 选角审批绑定 Bible 草稿、导演总纲、源文件、分析、实际音色目录、声音画像/试镜句、合成 WAV/PCM、真实 Gemini 回执及每条账本记录的 SHA。`approve-bible` 会仅用缓存重新执行选角判断，校验实际 audio/score SHA 与已完成账本回执、角色声音/别名，不产生新请求；任何不一致都会拒绝锁声。独立剧情/身份或发音疑问不由选角器捏造处置，仍需现有导演流程真实解决。人工可用旧式显式审批形式覆盖，但不声称来自自主试听；最终 Bible 仍绑定声音锁。

## 局限与实测

此路径已用离线真实 WAV 绑定及模拟供应商传输测试验证预算、试听回执、拒绝/扩展、缓存、审批回放、篡改音频拒绝、身份及角色声音特征硬约束。未发出真实 Fish/Gemini 请求；不保证任意账户模型可用，不代替人工真实听感，也不承诺艺术质量一定好。当前选角基于有证据的原文句段、保守口语整理和经行号校验的试镜语气词，尚未增加额外的自由改写模型调用，避免编造角色台词。更广泛的声音特征、跨年龄角色、无对白角色以及模型评分真实性，应在用户审核代码后以实际作品的小规模盲听验证。

## 免费听审恢复

`casting-auto` 返回 partial（退出码 3）时检查 `metrics.review_queue`，按角色查看任务、账本事件、已尝试次数和状态。待审不会被记为候选不合格，其他可独立评估的角色继续。整书选角批准仍须全部完成，续跑会按原次序复核同场冲突。

- backoff 表示已收到 HTTP 503。按 Unix 秒 retry_at 等待，在原项目用完全相同的计划、模型、参数和批准 SHA 再运行。首次等待 30 秒，再次 60 秒，第三次失败进入 exhausted。程序不驻留，提前重跑不会发出该请求。
- 每次真实发送均占调用和音频预算，重试必须重新取得可信零费用报价。不切模型，不增加原预算。缓存命中复核原始回执。
- reconcile 表示连接结果不明、进程中断或证据需核对，须按执行账本人工对账，不能仅凭等待时间重发。鉴权、额度、预算等全局问题继续暂停。外部私有日志不自动导入为生产回执。


## 明确批准的共用演员范围（可选）

同一音色 ID 不等于同一人物。正式导演 `outline-review` 可选提供 `casting_voice_groups`，仅允许指定独立角色共用或使用近似声线；**不强制相同 ID**，不自动推断分组，不生成别名、身份合并或未来知识。例如在尚未批准的新 review 中加入：

```json
"casting_voice_groups": [{
  "roles": ["role-a", "role-b"],
  "reason": "经原文与艺术意图独立审定，允许共用基础声线，保留各自表演",
  "evidence": ["<真实 director_evidence 中的 citation ID>"]
}]
```

每组 2–8 个实际人物角色，最多 16 组；不包含 narrator、别名、未知角色或重叠分组。证据 ID 必须属于该导演审核绑定的当前材料；含义与艺术依据仍须真实审核，Python 不据引用自动判断。该字段只存在于私有导演审核和选角计划，不投射给 source-facing writer。仍通过原来的源时间窗口提供各角色局部表演提示。

`casting-auto` 对组内每个角色分别生成/校验自己的原文试镜材料、完整实际音频、硬声音约束及独立盲听评分；不能把同一音频文件复制成另一角色的完成证据。选择可以是相同或不同 ID，仍按每个角色自己的质量门槛判断。组内每对角色还必须接受真实双音频对照（即使不共场），在各自方向下评价**表演刻画的区分与适配**而非要求不同声纹，沿用 3/5 门槛、两条带时间听觉观察及缓存/账本绑定。相同声纹不是自动失败，缺失/不确定/不合格表演也不是通过。组外原有核心/共场角色的音色冲突与辨识度要求不变。

先以更新后的真实导演审核按现有流程批准，再用原 catalog、明确模型与授权预算预演 `casting-auto`。检查新的计划 SHA、组范围、试镜材料、pair 列表和预算后，按文档原命令执行；最后仍只以完整 `casting_approval` 走 `approve-bible`。每次对照占用既有听审预算，程序不自动增加调用/音频/费用限额。顺序贪心选择并不保证全局艺术最优；不通过就保留 unresolved，不能据组关系代填合格分数。

已有批准记录不可原地修改或搬签。改变分组需按现有 `build-bible` / `outline-review` 重新批准草稿，会改变计划绑定；不要把旧计划缓存或私有外部试音重新标成新原生回执。没有此字段的旧计划保持原行为和字节结构。旧 `casting-plan`/`casting-select` 的全角色不同 ID 规则保持不变；这个可选范围由 `casting-auto` 实现。

DEV 只验证合成数据与模拟传输；具体作品的同音色/近似音色、年龄经历和表演差异，仍由 Dot 用真实音频独立验收。此功能不表示已经完成实际试音或可开始正式剧本。


## Timbre criteria versus breathing policy

Stable audible traits are hard checks only when their role-profile occurrence is affirmative. A clause such as `不追求零呼吸或人工削弱所有气声` is a negative processing/preference statement, not a requirement for breathy/airy vocal texture. `自然换气，不打断叙述。` describes delivery; it creates no breathy hard trait. `嗓音具有气声，明确要求轻柔空气感。` remains an affirmative breathy-timbre requirement. Natural inhalation/exhalation frequency and stable airy timbre are different hearing questions.

The bounded lexical extractor handles scoped negative goals, contrastive clauses, optional/unconfirmed wording and ordinary breath-sound compounds. It does not rewrite original criteria or change existing preference/evidence retention; only affirmative matches contribute hard traits and their basis. Separate positive requirements survive negative clauses about another trait, and genuine hard-trait conflicts still reject a candidate. Sex/age extraction, provider IDs, audition requests, scoring thresholds, receipts, approval and Bible gates are unchanged. This is not a general semantic parser: complicated negation, reported criteria or unclear scope need honest director clarification and independent review, not automatic acceptance or a fabricated hard preference. State stable required timbre affirmatively and keep optional delivery/processing policy in a separate clear clause.

Private replay for #38: use the saved criteria bytes and their original evidence to preview/extract again, inspect both `profile.hard` and `profile.basis`, and compare the exact unchanged profile/preferences. The reported negative sentence must not create `voice_breathy`; a genuine positive control must still do so, with its hard hearing gate. Review the artistic director's actual revised criteria through the existing approval path if changed. Do not edit old plans/takes/reviews or copy approvals onto a newly derived plan hash. Existing clips can be considered only through the current exact-provenance/review workflow; a criteria repair alone does not authorize their reuse or selection. Keep prior failed narrator hearing held. No new synthesis or voice-design provider is required to verify this extraction fix, and it makes no claim to reduce audible breaths or improve TTS acoustics.
