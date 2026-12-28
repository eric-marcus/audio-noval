---
name: audiobook-production
description: 通用正式有声书制作：支持无卷章节与真实分卷、章节范围汇总、Final Bible、代表性试制、受预算约束的批量编剧、渲染及听审晋升交付。
---

# 正式制作

审批新表演意图时，每个目标场景都要核对剧情、可听变化和实际执行方式。按整批预算决定是否试录额外 Take，默认关闭。缺少完整观察或两版均不适合时保留未解决项。参见[场景表演与返工](../../docs/PERFORMANCE_PRODUCTION.md)。

只有用户要求正式制作时采用本流程；首章技术测试转 [audiobook-test](../audiobook-test/SKILL.md)。原文先经 [audiobook-intake](../audiobook-intake/SKILL.md) 建立真实章节顺序，无卷书不创建虚拟卷。

1. 按 [PREPRODUCTION.md](../../docs/PREPRODUCTION.md) 逐章提取带来源证据的分析。真实卷用 `summarize-volume`；无卷章节可按有意义的章节范围执行 `summarize-range --range-id <ID> --from-chapter <首章> --to-chapter <末章>`。范围是制作资料，可重叠，不改变卷字段、章号或原文。阶段汇总不是强制的假分卷。
2. 配置目录内各章及真实卷分析齐全后，推荐先用 `build-bible --director-model --event-chain --dry-run` 核对预算，再按已授权额度生成完整事件链。无卷 Bible 的 `volumes` 为 `{}`。以事件起因、行动、发现、结果及后续因果为总纲主结构，人物情绪和表演阶段用于辅助。按 [总导演 V3](../../docs/PREPRODUCTION.md#总导演-v3) 核对完整事件证据、人物知情边界与核心名单，通过 `outline-review` 批准。选角默认按 [AI 自主选角](../../docs/CASTING.md) 走真实试镜与音频评估，保留可选人工覆盖；通过 `approve-bible` 锁声后才编剧。范围汇总、原文或上游分析变更会使旧 Bible 失效；不要伪造审核人、疑问结论、试听证据或声音 ID。
3. 对中文严格 S3 流程，导演与编剧使用[三轮人工听审基线](../../docs/RENDER_CONTRACT.md#0-三轮人工听审现在如何进入生产)。可先运行 `python tools/audiobook.py listening-baseline` 离线核对归档；不需要重新播放既有实验来启用指导，不继承其他音色的控制许可。批量前按 [BATCH_PRODUCTION.md](../../docs/BATCH_PRODUCTION.md) 做章节范围代表性试制、真实音频听审和风格确认。只有用户已授权委派或批量生产时才启用 worker；主 agent 管剧情脉络、派发和每波审核，worker 默认最多两章/24000 字符，新任务启新进程。制作范围由章节顺序和输入预算确定，不要求小说先分卷。
4. 编剧使用 [audiobook-script-generic](../audiobook-script-generic/SKILL.md)：通过 `context/generate/import-plan` 组装有限来源窗口，已有稿只走 SHA 绑定的 `patch-plan`。`validate` 通过后仍须逐句对照原文，检查覆盖、顺序、归属、提示、音色和未决项。复核候选 SHA 与编辑者确认状态后才能进入正式渲染；不能把“可运行”当“已编辑通过”。 对显式转折范围，在渲染预演核对铺垫、转折、回应的段号及实际请求中的转折指令。只有明确记录的编辑例外允许保留自然读法。
5. 渲染与 QC 使用 [audiobook-render-generic](../audiobook-render-generic/SKILL.md)。批次用 `batch-review`，独立正式剧本和试制片段用 `review --director --note`。先核对编辑门和 `render --dry-run`，随后以已复核的精确 plan SHA 渲染候选。逐项检查 run、manifest、模型、配置、失败标记、缓存、成品 SHA 和可解码性；技术检查不等于音频审听。
6. 候选音频按 [PRODUCTION_QUALITY.md](../../docs/PRODUCTION_QUALITY.md) 完成八维全长真实听审，再做 A/B 比较。由授权听审者确认问题已处理、未改处与相邻处已核对后，才执行 `revision-accept` 和 `deliver`。批准版本保留独立快照；返工失败不覆盖旧批准版本；需恢复时 `revision-rollback`。

流程中的独立审核包括 **导演审定总纲 → 剧本编辑复核 → 精确 SHA 渲染 → 音频技术/QC → 人工听审与 A/B 晋升**。任何一门未完成就停在候选阶段，保留具体差异和下一步，不写占位批准。

所有命令使用同一本书的 `--project`；只把实际依据、真实音频和审核结论写入产物。不得为满足阶段要求搭建占位材料。缺少上游时停在准确阶段，报告缺项；不要切换到旧书专用工具绕过约束。

试镜按 [选角流程](../../docs/CASTING.md) 进行。批量剧本完成复核后可用 [auto-produce](../../docs/AUTO_PRODUCE.md) 预演并核准整批预算。按进度文件恢复，核对推荐候选后再进入完整听审。

## 执行预算

遵循[执行控制与恢复](../../docs/EXECUTION_CONTROL.md)。主代理优先读结构化结果和未解决项，默认不重复听审。长任务交给后台调度器。对成品先做完整声学和本地转写检查，再按授权片段进行艺术评测。额度暂停时保留检查点，禁止自动换模型、扩大范围、重置账本或代填额度。用户明确授权具体成品后才可进行全章模型听审。结束时用 `cost-report` 汇总实耗与未知费用。

## [长篇逐章审核](../../docs/DIRECTOR_RECONCILE.md)

新增长篇章节优先从首个待审章配置 semantic_review_from。分章并行准备无前情草稿，按真实已接纳前缀顺序整合。独立检查身份、声线、认知、负向剧透、对话归属和伏笔证据。仅 accept 后进入下一章历史。避免把未确认的认识当作新伏笔。

按[逐章审核](../../docs/DIRECTOR_RECONCILE.md)填写每个 checks 键的逐行结论数组（line、quote、decision）。普通词面提示仅供参考，明确身份揭示边界仍须遵守。特殊动作听话人候选仅登记在本书 preproduction.address_cases，仍需复核。早期改稿先重审变动章，再查 --memory-impact，保留未受影响的已审章节。
