# 执行预算与恢复

每本书独立使用 `artifacts/.execution/ledger.sqlite3`。`audiobook.py` 在模型请求前用 SQLite 写事务检查余额并预留，多个本机进程共享同一份额度。成功、失败、缓存、暂停和中断分别可查。失败或中断后无法确定是否已发送的预留继续占用预算。保留整个工作区和账本，换批次不会重置这些上限。

## 本地客户端与职责

本版将文本入口改为两个独立的 Chat Completions 兼容客户端。配置 `SOL_BASE_URL`、`SOL_MODEL`、`SOL_API_KEY` 供剧本生成、执行和定向返工使用。配置 `LUNA_BASE_URL`、`LUNA_MODEL`、`LUNA_API_KEY` 供分析与整理使用。地址填实际服务根路径，客户端追加 `/chat/completions`。外部地址必须用 HTTPS，回环地址可用 HTTP。密钥只放在进程环境里。

`--engine auto` 按职责选定唯一通道。显式指定 sol 或 luna 必须与职责匹配。禁止在普通文本路由中配置 Astra。批量工作票在创建时锁定 Sol 的模型和端点摘要，派工和 worker 都会复核。后台任务保留其实际使用的路由摘要。旧批次缺少这些约束时应重新预演和批准。切换端点需要新审批。仓库无法验证供应商在模型别名背后的实际部署。

Python 和 FFmpeg 负责本地质检。章节艺术片段仍交 Gemini Flash。Astra 的自动入口只用于已授权的选角盲评，人物弧光或重大艺术分歧留给导演单独决策。主代理读取结构化结果，不自动重复听审或将同一任务发给两位执行者。

## 预算和暂停

| 范围 | 限额 | 超限处理 |
|---|---|---|
| 选声 | 每角色 3 个不同 ID，单条最长 15 秒 | 暂停扩选，保留原音及裁剪片段各自的 SHA |
| 成品重点听审 | 默认 0 秒。授权后最多 6 处，每处含上下文最多 15 秒，累计不超过成品的 12.5% 和 120 秒 | 剩余片段标待复核 |
| 局部复听 | 同一章同一 run 累计 15 秒，全章另有 60 秒 | 同样音频优先复用，未变片段不再次付费 |
| 定向返工 | 每章节 run 最多两次自动重录，另受批次合成数与轮数限制 | 记录 unresolved，保留最佳候选 |
| Tier 2 和 3 | 同一范围默认合计最多 20 次，单任务含首次最多 3 次 | 返回 partial，禁止自动扩额 |

范围通常为章节 ID，卷和区间汇总按各自 ID 计，试镜盲评按项目计，特批全章按章节与音频 SHA 计。`AUDIOBOOK_MAX_MODEL_CALLS` 只能收紧上限。显式核准的[长篇导演批次](PREPRODUCTION.md#长篇分阶段授权)使用审批后的累计上限，其余范围仍至多 20 次。审批批次的 `--gemini-seconds` 覆盖首次和复听之和。12 分钟成品首次最多 90 秒，复听最多 60 秒，两项都受本批剩余额度约束。全章模型审核只开放给独立的 `machine-qc`，须用户对具体成品授权后同时传 `--full-review-audio-sha256` 和足额秒数。按时间线分段发送，仍受调用数、单请求大小与前两级检查限制。部分覆盖不能算全章通过。

### 双重准入与批次上限

文本和音频模型请求默认暂停。有效缓存、本地处理和固定的 Fish 免费合成仍可用。服务商和 Codex 必须分别提供可信读数。路径通过环境指定，以下仅展示字段，时间戳需要来自外部计量服务。两个读数均须在最近 300 秒内，禁止使用未来时间或由代理自行填充。

- `AUDIOBOOK_QUOTA_FILE` 读取 `{"observed_at":1700000000,"included_only":true,"remaining_percent":80}`。只有明确限制在包含额度内且剩余超过 20% 才放行。
- `AUDIOBOOK_PROVIDER_FILE` 读取 `{"observed_at":1700000000,"providers":{"sol":{"authorized":true,"remaining_microusd":50000,"max_request_microusd":1000}}}`。按需分别提供 sol、luna、gemini、astra 的记录。上限与余额均为整数微美元。只有供应商保证本次请求为零费用时才能设置零上限。非零报价还需要批次授权，独立命令不能自行消费。配置文件由部署者保护，程序不会修改平台账户，也不会将 token 或音频秒数换算成 credits。

`batch-create` 与 `auto-produce` 支持 `--max-model-calls` 和 `--max-provider-microusd`，默认值分别为 20 和 0。前者创建编剧批次，后者需要核对预演摘要后传 `--approved-batch-sha256`。两种批次各有独立 ID。自动制作的合成次数、Gemini 秒数、调用数及费用在同一 SQLite 写事务中核对并预留。各类工作按实际占用的维度扣减。审批条款和已有预留不能由重启或重放重置。失败和未知结果仍占用额度。账本只协调共享此项目数据库的进程。账户级硬上限需要供应商和平台另行保障。

### 预算变更

`cost-report` 的 `metrics.batches` 按实际发生的批次列出用量。`metrics.budgets` 的 `origin` 标识预算来源，`cumulative` 是该来源的累计用量。同一来源只看一次累计值。`budget_changes` 提供审批摘要。编剧批次取 `batch.json` 的 `id`，自动制作取 `batch_sha256`，总纲取 `director_batch_sha256`。

三个操作都要求审批人、原因与项目内唯一的操作 ID。先不带确认参数预演。核对回执 `metrics.change` 的原版本、范围、路由、已结算、待核占用、增量和可用余额，再把 `metrics.change_sha256` 作为确认参数。以下示例仅为已有批次追加 5 次调用。

```bash
change=(python tools/audiobook.py batch-amend --project "$project" --batch-id "$batch"
        --operation-id "$operation" --approver "$reviewer" --reason "$reason" --add-calls 5)
"${change[@]}"
"${change[@]}" --approved-change-sha256 "$reviewed_change_sha"
```

- `batch-amend` 可组合 `--add-calls`、`--add-microusd`、`--add-syntheses` 和 `--add-gemini-seconds`。只允许非负整数且至少一项为正。原合同保持不变，继续运行原命令。审批 20 次，已结算 12 次，另有 3 次待核，追加 5 次后可用 10 次。额度追加不授权全章听审或增加单项重试次数。
- `batch-cancel` 省略上述增量参数。确认后冻结新派工与新发送。已进入发送状态的请求组可能继续完成，待核部分仍占用额度。原审批和成品记录保留。已取消的范围不能靠重新创建批次恢复余额。
- `batch-migrate` 要求待核清零。更换编剧模型时按当前配置预演，不传 `--to`。核对新旧路线和单请求报价上限，未知报价显示为 `null`，实际发送仍需可信授权。通过后从 `metrics.change.migration.contract` 取得新批次文件。已批准章节留在原批，待审输出先审，失败任务、返工基线及尝试次数沿用。含复用与返工的混合任务先在原批完成。部分成功的普通任务可先批准已返回的连续章节，再迁移剩余章节并用 `batch-run --retry` 恢复。
- 总纲和自动制作迁移先按当前累计上限生成目标预演，再传 `--to <目标预演SHA>`。合同内容相同、需要替代已取消合同的情况，在预演和新执行命令中都传 `--successor-of <旧批次ID>`。自动制作要求同一组章节与剧本 SHA，使用相同设置和审批的章节可保留进度。撤回后重新批准的章节重新验证并组装，可复用有效音频资产，旧听审与验收不自动继承。改变剧本 SHA 须另行审批对应范围。

每次操作都在 SQLite 写事务里复核审批版本、占用和范围。相同 ID 和确认 SHA 重放返回原结果。若其他进程先改变用量或审批，重新预演。迁移先写目标快照，再原子切换账本归属。中断后重放原操作，未获得账本授权的文件无法派工。保留原批次、账本和检查点。

### 人工核销

`cost-report` 的 `metrics.batches` 显示各批次累计占用，`metrics.pending_requests` 列出待核销事件。先向供应商确认请求是否执行，再由授权操作员运行以下命令。回执引用须唯一，不要放入密钥。

```bash
python tools/execution_control.py --project "$project" --event "$event" --receipt "$receipt" --status ok --microusd "$actual"
```

`ok` 确认已执行并按回执核减预留费用，不会补造业务输出。`unsent` 只允许释放尚未标记发送的预留。`retry` 表示明确授权另一次尝试，之前的预算仍保留。不得将结果不明的请求当作未发送。重复提交一致的回执不再次扣减。

## 后台和报告

把同一条命令的入口从 `tools/audiobook.py` 换为 `tools/background.py`，原有审批和预算参数保持不变。示例使用预演，不发送模型请求。

```bash
python tools/background.py analyze --project books/my-book/project.json --chapter chapter-001 --dry-run
python tools/audiobook.py cost-report --project books/my-book/project.json
```

支持 analyze、generate、batch-run、render、casting-audition、machine-qc、auto-produce。启动回执给出进程和任务目录。读取 `status.json` 查看状态、执行次数及项目累计用量，`task.log` 记录命令日志，`result.json` 保存最近一次结构化回执。相同参数的任务不能同时启动。调度器按分钟检查进度，无需模型轮询。

只有本地额度暂停且配置了读数文件时，调度器才等待新的 ready 读数。支持恢复分析、开启 `--resume-chunks` 的生成、派工前暂停的批处理、机审与已批准的自动制作。带 `--force` 的任务、worker 已失败或服务商拒绝的任务不会自动重放。项目配置改变会停止恢复。进程退出或机器休眠后需外部调度或重新提交相同命令。增量重用依赖原工作区、相同输入、已验证分块和音频缓存。

`cost-report` 输出 JSON 和 `artifacts/.execution/cost-report.md`。命中率按各阶段单位计算，重复率按相同阶段、范围和任务键的非缓存执行次数计算。汇总表分开显示预留、完成和未知费用。文本 token 来自可用的用量回执，绝不换算为 credits。账本中的角色、工作票、时间、目标、目的与规模可用于逐次核对。渲染按预演所需的新增 take 预留，异常时以渲染清单核实实际成功数。账本仅约束经过本项目入口的工作，不覆盖其他终端、独立基准脚本或外部代理。


任务目录保留任务标识、路由摘要、项目摘要、累计尝试、最后错误和恢复条件。自动恢复只适用于可信平台额度恢复。认证异常需先修复凭据，供应商拒绝需核实授权，缺失回执或调度中断需先核销。人工处理好阻塞后，可在操作名前加 `--retry-job` 重新启动同一任务。每个任务最多三次启动，成功的同一任务不会重放。后台进程不能在机器关机后自行唤醒。


显式 `review_span` 的艺术复核按实际连续时间窗计量，包含铺垫、转折、回应及期间的间隙。缺少完整证据或秒数不足时，该片段标记为待复核，禁止为它预留或发送截短的音频。既有单片、单章、批次及供应商费用限制继续生效。
