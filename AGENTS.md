# Audio Novel Pipeline

首次接手任务请先读 [Agent 操作指南](AGENT_GUIDE.md)。

## 通用项目

新书与工作流集成以 `README.md`、`tools/audiobook.py` 和 `schemas/*.schema.json` 为准。`project.json` 提供书籍、语言、角色、规则和章节索引；通用入口不读取旧版 Bible 的 Markdown 小节，也不使用写死的角色别名。

- 新建：仓库根目录支持多本书，各自独立目录。推荐 `python tools/audiobook.py init-book --id <项目ID> --title <书名>`，在 `books/<项目ID>/` 建 `project.json`、`sources/` 和 `artifacts/`；也可用 `python tools/audiobook.py init <目录> --id <项目ID> --title <书名>` 在任意目录建独立项目。后续命令用 `--project books/<项目ID>/project.json` 指向对应书，各书的原文、剧本、分析和结果互不串文件。
- 通用 skill 集：`skills/audiobook-intake/SKILL.md` 接入原文，`skills/audiobook-test/SKILL.md` 首章技术测试，`skills/audiobook-production/SKILL.md` 编排正式制作；剧本编辑复核与渲染/试听审查分别走 `skills/audiobook-script-generic/SKILL.md`、`skills/audiobook-render-generic/SKILL.md`。接入新书时不得制造卷目录、占位 Bible、假批准或专用适配脚本。
- 原文接入：完整 TXT 用 `split-source` 预演，再 `--apply` 无损拆章；已有章节目录用 `index-sources`。单层目录和拆章结果没有卷字段，只在真实卷目录下设置卷信息；前言与章内作者感言保留来源，编剧前核定朗读范围。
- 宏观阅读分工可显式设置 `preproduction.basis=macro`，按 [宏观 Bible](docs/MACRO_BIBLE.md) 先独立审核全书理解、真实试镜并批准 Bible，再由源文编剧按需完成原生逐章审核。不得伪造宏观阅读、审核或试听证据；旧逐章路径保持默认。
- 正式制作前置：`analyze` 逐章提取带原文证据的情节、人物状态和声音画像 → 真实卷用 `summarize-volume`、章节范围可选 `summarize-range` → `build-bible --director-model --event-chain`（先预演及预算确认）生成事件驱动草稿及选声表 → `outline-review` 审定 → AI 自主真实试镜评估选声（人工可选覆盖）→ `approve-bible` 锁定声音。无卷 Bible 的 `volumes` 为空，范围资料不伪装成卷。详见 `docs/PREPRODUCTION.md`。
- 技术测试用 `set-workflow --mode test --from-chapter <ID> --to-chapter <ID>` 限定最多两章；可导入有推荐依据的自动选声，跳过完整 Bible/风格试制/批量审批，复用通用编辑和增量渲染。固定 `s3-pro-free`，不切付费模型。测试标记写入 plan/run，不能晋升或交付；转正式模式后按已批准 Bible 重新复核导入。不要用 `preproduction.required=false` 或虚构审核数据绕过流程。
- 新建项目默认正式模式，要求已确认的 Final Bible 才能编剧；正式角色音色 ID 来自确认的选声，测试角色音色 ID 可来自真实推荐，不由分析模型编造。原文或上游分析变更会使旧 Bible 失效，正式剧本同时绑定 Bible SHA。
- Bible v1.1 只放制作设定和带哈希的分析引用，章节/卷级资料独立保留。编剧输入经 `context_builder.py` 按原文行范围组装，默认完整提示最多 12,000 字符、补充最多 3,000 字符；不整章注入摘要或全部角色，必需原文/规则超限须报错。详见 `docs/CONTEXT.md`。
- 输入：UTF-8 原文和项目配置，或由外部编剧生成的 JSON 剧本；通过 `generate` / `import-plan` 标准化并校验。
- 输出：`artifacts/<章节ID>/plan.json`、渲染 `run.json` 和命令 Result v1。stdout 只输出一条 JSON；日志写 stderr。
- 听审意见用 Review v1，绑定 plan SHA；真正渲染用 `--approved-sha256` 明确指定人工确认版本。
- 新批准 Bible v1.2 用 `voice_catalog` 索引与逐角色文件锁音色，运行时通过 `project.voices/project.aliases` 按需读取；不要重建全角色字典。精品成品用 Listening Review v1 绑定最终音频 SHA 与 run SHA，八维完整听审后 `deliver` 导出；见 `docs/PRODUCTION_QUALITY.md`。
- 批量前用 `pilot-select/pilot-build/pilot-approve` 按范围试制并确认实际音频风格。主 agent 只管较广情节脉络、分派和审核，不接管生产；`batch-create/run/review` 的 worker 默认每个最多 2 章、累计输入 24000 字符，完成后退出，下个任务新起进程，不续接对话历史。每波须主 agent 审核后继续；返工只传按原文窗口限定的短指令，不转发主概览。详见 `docs/BATCH_PRODUCTION.md`。
- 不要把某本书的人物或制作规则加进通用提示词。

## 默认开发与验证策略

- PR 复核、故障复现、修复验证和证据打包默认使用 [focused-regression](.agents/skills/focused-regression/SKILL.md)。先看实际差异和最小证据，先跑失败用例，再覆盖相邻受影响路径。纯配置变更只检查相关配置和可用性。
- 仅在用户明确要求，或跨模块影响无法由定向测试覆盖、出现无法定位的系统性失败时运行全量回归。先说明必要性和覆盖缺口。提交、推送、修改通用代码本身不触发全量。报告已测范围、结果及未覆盖风险。
- Token 用量、上下文膨胀、成本异常与优化前后比较默认使用 [codex-token-audit](.agents/skills/codex-token-audit/SKILL.md)。仅处理获授权的本地日志，先聚合后定位，避免重复读取大文件。没有可信价格和额度口径时不换算费用或 credits。

完成通用功能改动后，实测并更新 change.md 的当前状态与变更记录。

## 执行预算

遵循[执行控制与恢复](docs/EXECUTION_CONTROL.md)。主代理优先读结构化结果和未解决项，默认不重复听审。长任务交给后台调度器。对成品先做完整声学和本地转写检查，再按授权片段进行艺术评测。额度暂停时保留检查点，禁止自动换模型、扩大范围、重置账本或代填额度。用户明确授权具体成品后才可进行全章模型听审。结束时用 `cost-report` 汇总实耗与未知费用。

## 本地表演实验与云端质检

- 本地测试可以使用 emotion2vec+ Base 的 CPU 特征做短片对照和复听定位。按[本地 setup 与离线验证](docs/LOCAL_EMOTION_BENCHMARK.md)隔离依赖、固定权重并断网验证。人工标注用于校准，Base 暂不接入 L2。
- Codex Cloud 继续使用现有声学与 ASR 检查，以及受授权、预算和覆盖门槛约束的 Gemini 抽检。完整转折窗口无法覆盖时记录证据不足。
