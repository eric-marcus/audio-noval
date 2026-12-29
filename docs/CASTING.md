# 选声与盲听试演

**新正式制作默认推荐 [AI 自主选角（`casting-auto`）](AUTONOMOUS_CASTING.md)**：按角色特有声音画像准备试演、真实合成及原生音频盲评，自动锁定满足必要条件的声线；人工覆盖可选。下文保留手工/旧版试镜入口，不能把推荐结果或手工填写的 ID 当成自主试听通过。

正式项目先完成全书分析、真实卷汇总和 `build-bible`，再提交[总纲审批](PREPRODUCTION.md#总导演-v3)。从回执的 `artifacts.outline` 读取导演总纲，核对人物变化、节奏与伏笔，再制作候选库。技术测试模式只读取已授权的一至两章，可使用通用试词，无需全书分析。两种模式均保留同文盲听、同场组合和人工选声。

## 核心角色与配角

- 旁白固定试镜。正式计划按全书出场章数、证据数排序，从未指定层级的角色中最多选 5 人。自动入选需至少在 2 章、全书 20% 的章节中出场。没有指定核心人物时保留排名第一的人物，即使低于门槛。用候选库中 `roles.<角色名>.tier` 的 `core` 或 `supporting` 显式调整。只为请求章段内出现的核心人物和旁白合成试音。
- 普通配角只列在计划及推荐表的 `supporting`。每条候选要有供应商证据及画像匹配词或显式提名。没有依据时留空并设 `needs_review`。配角不进入盲听评分、同场组合搜索，也不自动锁声。人工复核时检查与核心人物撞声的风险。
- `casting-plan` 返回 `artifacts.audition_cards` 供人复核，卡片含试镜编号、全书前中后状态、声音画像、原文行号和试词。每个候选共用相同试词。卡片和盲听指南不列供应商音色 ID。计划本身包含 ID，勿转发给盲听评审。
- 自动试词在指定章段选取低张力和高张力的短句。旁白使用没有对话标记的叙述行。角色需要引号、姓名或别名、相邻的发言提示和人物证据，当前支持常见中英文写法。仅有一句时用同句比较两种演法。自动归属和情绪是建议，请在试音前逐项核对。无法确认归属、非支持语言或与作品风格不符时，在对应 `roles` 中填入带原文证据的 `trials` 再建计划。正式试镜不会回退到通用试词。

## 准备候选音色

`casting-catalog --project books/my-book/project.json` 可只读查询书籍语言对应的 Fish 公共音色，返回项目内的 `catalog` 和 `evidence` 路径。该命令使用 `FISH_API_KEY`，不合成试音。也可以保存已有的 Fish 音色推荐结果或授权音色名单。API 结果中的记录使用 `_id`，MCP 推荐结果可使用 `_id`、`id` 或 `voice_id`。自备音色使用 `user-supplied`，证据文件同样须包含实际音色 ID。每项证据填写项目相对路径和文件 SHA-256。候选库校验会核对该 ID，并拒绝返回状态明确为未训练的音色。

候选库的 `method` 为 `api-recommended`、`mcp-recommended` 或 `user-supplied`。`note` 说明来源和挑选依据。`voices` 中每条有 `id`、`title`、`description` 和 `evidence`。可选的 `roles` 按分析中的角色名设置有序的 `candidates` 和试演词。未设置时以角色画像和音色描述的关键词重合度排序，并保留能让各角色使用不同 ID 的组合。`--max-candidates` 限制每个角色进入试演的候选数，默认和上限均为 3。跨计划沿用项目中已试过的候选名额。试演词建议控制在 10 至 15 秒。超过 15 秒自动截取前 15 秒，保留原件并重新绑定片段 SHA。较短的音频按实际长度计。截断导致必听台词缺失时停止评分，缩短试演词后重新制作，禁止补造时间证据。

试演词由中性情绪和至少一种不同的表达组成。技术测试可用英语和中文短通用试演词。正式项目人工指定试词须在每项添加 `source`，提供 `chapter_id`、`start_line`、`end_line` 和 `quote`，待读文本须在引文内。其他语言需为每个角色提供本地化试演词。`emotion` 支持 `neutral`、`tender`、`hesitant`、`tense`、`urgent`。

系统根据角色证据与情节节拍原文范围的重叠推定同场风险。确知的交锋、对话或场景可写入 `co_scenes`，每项提供 `roles` 和 `source`。角色的分析证据须与该范围相交。候选库及证据结构见契约。[casting-catalog.schema.json](../schemas/casting-catalog.schema.json)

## 预演与试听

先用 `casting-plan` 冻结范围和候选，正式项目显式传入起止章节。技术测试模式可省略章节参数，沿用已设置的范围。后续参数中的产物路径取自上一条命令返回结果的 `artifacts` 字段，均相对于项目目录。

```bash
project=books/my-book/project.json
python tools/audiobook.py casting-plan --project "$project" \
  --input candidate-catalog.json --from-chapter chapter-001 --to-chapter chapter-002
python tools/audiobook.py casting-audition --project "$project" --plan "$casting_plan"
python tools/audiobook.py casting-audition --project "$project" --plan "$casting_plan" \
  --execute --max-requests 12
```

预演报告缓存命中、待合成数和本轮请求预算。确认后 `--execute` 才使用 Fish `s3-pro-free` 生成 WAV，每个候选的一组试演词合在一次请求中。同一模型、语言、编译文本、音色和请求参数复用同一缓存。遇到配额、限流或请求预算时写入当前 `auditions` 清单和剩余数，之后用相同计划续跑。全部试演完成后才能评分。

## 盲听评分与选声

```bash
python tools/audiobook.py casting-score --project "$project" --auditions "$auditions"
python tools/audiobook.py casting-score --project "$project" --auditions "$auditions" \
  --input completed-blind-scores.json
python tools/audiobook.py casting-select --project "$project" \
  --auditions "$auditions" --scores "$scores"
```

`casting-score` 默认生成空白评分表和盲听指南。评审根据盲听编号、角色画像、人物在场景里的状态和关系，以及实际 WAV 评分。每个候选评价角色贴合度、情绪范围、清晰度和跨情绪的身份稳定性，每条试演词须有音频范围和听感。需要区分的同场候选组合均须评分，并写出能听到的差异。评分绑定整份试听清单的 SHA-256，清单同时绑定各 WAV 文件。评分输入结构见契约。[casting-scores.schema.json](../schemas/casting-scores.schema.json)

经授权可用 `casting-score --astra --max-audio-seconds 60` 进行一次有音频输入的 Astra 评审。此操作发送本轮实际试听 WAV 和试演信息，可能产生费用。累计秒数和预估输出预算在请求前校验，候选的服务商 ID 和推荐排序不进入提示。使用 `ASTRA_API_KEY` 或配置允许的 `OPENAI_API_KEY`。已完成的相同评审复用结果。配额或限流时保留已有试听及本次状态，后续可重试或导入评审评分。

`casting-select` 选择整体评分最高的可行组合。参与盲听的角色使用不同 ID 和试听音频，同场辨识度须至少为 3，各角色的清晰度须至少为 3。选择结果记录了音色证据、试演 WAV、评分和组合依据。技术试跑覆盖最多两章且没有显式标记为 `supporting` 的配角时，结果还生成兼容 `set-workflow --mode test --input "$test_casting"` 的选声文件，应按推荐记录里的章节范围导入。正式制作请把核定的核心角色和配角音色填写到 `outline-review` 批准后生成的选声表，沿用 `approve-bible` 锁声。新角色的声音描述默认只填角色名，复核时请补充持久的音色和演播特征。编剧会看到该描述，请勿复制含后续剧情或单场情绪的完整人物画像。[正式制作前置](PREPRODUCTION.md)


## Source-bound autonomous audition admission

Refs #23 / #27. `casting-auto` preview returns `partial` with exit code 3 and `metrics.unresolved` when any role lacks usable source trials, nonempty compiled text or compatible provider candidates. It retains the inspectable plan and SHA, and does not admit synthesis or audio review for other roles. Supplying that SHA cannot authorize an incomplete plan. The execution entry point repeats the admission check before opening the execution ledger. A complete preview still uses the existing `dry_run` status and exact-SHA budget authorization.

Automatic dialogue trials require supported explicit named speech attribution in the source line. Names occurring only as addressees, mentions, pronouns or suffixes of other names do not establish a speaker. A finite set of adjacent Chinese speech markers includes `答道`, `低声道`, `轻声说`, `沉声道` and their supported traditional forms. Complex attribution remains unresolved and requires suitable genuinely reviewed source material. This lexical extraction does not certify semantic correctness.

A supplied excerpt may cover only part of a longer utterance. The selector now locates that exact excerpt within the cited line range and selects complete original sentences wholly inside it. A long utterance can supply bounded complete sentences of at most 140 characters. It does not expand a narrow excerpt to the rest of the line, cut an unsupported partial sentence or invent missing words. Ambiguous repeated excerpts require narrower evidence. Existing source narration rehearsals remain explicitly labeled, and existing source-bound override checks remain in place.

Inspect unresolved roles and provide suitable actual source evidence through the native reviewed input/catalog workflow. Source, role material or selection changes require a fresh preview SHA and the corresponding current approval chain. An inspectable plan containing empty trials is an unresolved diagnostic artifact. It cannot authorize dispatch or establish successful casting. Separate role hearing, reviewed shared-actor paired discrimination, source/identity/reveal guards and final Bible approval remain required.


Complex source attribution in macro production can use [independently reviewed audition materials](REVIEWED_CASTING.md). Catalog text/source overlap alone does not establish a role attribution review. Unreviewed macro catalog overrides hold; the legacy operator override contract remains unchanged.

## Demographic constraints and descriptive style

Refs #23 / #27. Source-reviewed role profiles supply desired audible sex/age constraints. The planner does not derive them from canonical role names, nicknames, titles or which provider voice looks suitable. Missing demographic facts remain in `profile.unknown`. Ranking can include both male and female voices when no reviewed sex constraint exists. Supply the source-supported role data before narrowing a provider-grounded shortlist.

The demographic lexical screen now distinguishes straightforward assertions from negation, comparison, conditional wording and explicit uncertainty. `年龄待证，不因昵称选童声` and `孩童口吻` do not establish hard child age. `child-like delivery` also remains stylistic. `成年男声，不要选童声` retains the actual adult/male requirements. Negating delivery, as in `not rushed adult female voice`, retains the explicit demographic assertions. A stated unknown for a demographic dimension takes precedence over incidental words for that dimension, while independently established dimensions remain available.

Use clear separate clauses for actual reviewed requirements. For example, `明确成年男声；语气平实` or `female voice; age unknown; clear phrasing` makes the intended distinction inspectable. Only supply such assertions when supported by the source and genuinely reviewed. Do not replace an unresolved statement with a definitive requirement merely to influence filtering. Profiles containing contradictory ages or sexes remain unresolved for that dimension. Contextual relationships, historical descriptions and complex free prose still require review. This remains a finite lexical screen with known language limits.

The same demographic reading is used for role hard-constraint basis and provider metadata screening. A genuinely explicit contradictory provider age or sex remains excluded. Negated or stylistic metadata does not supply a hard contradictory category. Unknown metadata remains eligible for actual auditory verification. Provider metadata is evidence for screening, and the native audio evaluator still needs a passing role-specific identity and requirement verdict. Metadata matching, a previously heard provisional clip or inclusion in a shortlist does not grant casting or Bible approval.

Stable audible quality extraction, candidate source provenance, independently reviewed audition materials, shared-actor discrimination and native audio approval remain unchanged. Updating a macro role profile requires a new actual independent review target, versioned Bible draft and exact casting preview. Inspect `hard`, `unknown`, `basis` and nominated candidate IDs. Changes to those inputs invalidate the previous preview SHA under the existing plan-binding rules. No extra provider call or expenditure is authorized by this diagnostic change.
