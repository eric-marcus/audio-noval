# 执行预算与恢复

每本书独立使用 `artifacts/.execution/ledger.sqlite3`。`audiobook.py` 在模型请求前用 SQLite 写事务检查余额并预留，多个本机进程共享同一份额度。成功、失败、缓存、暂停和中断分别可查。失败或中断后无法确定是否已发送的预留继续占用预算。保留整个工作区和账本，换批次不会重置这些上限。

## 谁做什么

| 层级 | 执行者 | 工作范围 |
|---|---|---|
| 0 | Python、FFmpeg | 全轨解码、接缝、响度、峰值、静音、哈希、拼接和调度 |
| 1 | 本地语音工具 | 基频、可选声纹、逐段转写、内容对齐 |
| 2 | 显式指定的文本引擎 | 分析、剧本、指定原文窗口的补丁 |
| 3 | Gemini Flash / Astra | Gemini 负责定点章节听审，Astra 负责单独授权的试镜盲评与重大艺术决策 |

主代理接收工作票回执、风险、成本和未解决问题。默认重复试听为 0 秒。新任务默认一个独立 worker。并行只分配互不重叠的章节。禁止为等进度启动模型、让多个角色重查同一材料或通过换角色增加额度。

`--engine auto` 使用 `AUDIOBOOK_TEXT_ENGINE`，缺省为 `deepseek`。模型按 `AUDIOBOOK_DEEPSEEK_MODEL`、`DEEPSEEK_MODEL`、`deepseek-chat` 的顺序确定。CCode 和 Claude 须分别设置 `AUDIOBOOK_CCODE_MODEL` 和 `AUDIOBOOK_CLAUDE_MODEL`。显式 `--model` 必须匹配，文本通道拒绝 Astra。批次首次派工锁定引擎与模型，重试不自动升级。若运行环境提供 Sol 的兼容接口，可由管理员将其固定为文本模型。仓库不能直接调度 Codex 内部代理，也无法核实供应商的实际定价。

## 预算和暂停

| 范围 | 限额 | 超限处理 |
|---|---|---|
| 选声 | 每角色 3 个不同 ID，单条最长 15 秒 | 暂停扩选，保留原音及裁剪片段各自的 SHA |
| 成品重点听审 | 默认 0 秒。授权后最多 6 处，每处含上下文最多 15 秒，累计不超过成品的 12.5% 和 120 秒 | 剩余片段标待复核 |
| 局部复听 | 同一章同一 run 累计 15 秒，全章另有 60 秒 | 同样音频优先复用，未变片段不再次付费 |
| 定向返工 | 每章节 run 最多两次自动重录，另受批次合成数与轮数限制 | 记录 unresolved，保留最佳候选 |
| Tier 2 和 3 | 同一范围默认合计最多 20 次，单任务含首次最多 3 次 | 返回 partial，禁止自动扩额 |

范围通常为章节 ID，卷和区间汇总按各自 ID 计，试镜盲评按项目计，特批全章按章节与音频 SHA 计。`AUDIOBOOK_MAX_MODEL_CALLS` 只能调低 20 次上限。审批批次的 `--gemini-seconds` 覆盖首次和复听之和。12 分钟成品首次最多 90 秒，复听最多 60 秒，两项都受本批剩余额度约束。全章模型审核只开放给独立的 `machine-qc`，须用户对具体成品授权后同时传 `--full-review-audio-sha256` 和足额秒数。按时间线分段发送，仍受调用数、单请求大小与前两级检查限制。部分覆盖不能算全章通过。

### 平台额度

没有经验证的 Codex 实时余额接口。项目不自动授权额外 credits，也不能阻止平台或独立供应商按已有账户设置计费。未接入读数时额度显示 unknown，仍可执行用户已授权的独立 API 调用。需要看不到额度就暂停的部署请设置 `AUDIOBOOK_REQUIRE_QUOTA_METER=1`，同时在服务商侧关闭超额计费。

可将 `AUDIOBOOK_QUOTA_FILE` 指向由受信任的外部服务维护的只读 JSON 文件。以下仅为格式示意，时间须替换为实际观测时的 Unix 秒数。

```json
{"remaining_percent": 80, "observed_at": 1700000000, "included_only": true}
```

剩余不高于 20% 时停止新的 Tier 2 和 3 调用。已配置的文件缺失、损坏、时间在未来、超过 5 分钟或未确认仅用包含额度时同样暂停。读数由部署者保证真实，代理不得自行填写。已在执行的请求不会被撤回。缓存与本地检查仍可用。

## 后台和报告

把同一条命令的入口从 `tools/audiobook.py` 换为 `tools/background.py`，原有审批和预算参数保持不变。示例使用预演，不发送模型请求。

```bash
python tools/background.py analyze --project books/my-book/project.json --chapter chapter-001 --dry-run
python tools/audiobook.py cost-report --project books/my-book/project.json
```

支持 analyze、generate、batch-run、render、casting-audition、machine-qc、auto-produce。启动回执给出进程和任务目录。读取 `status.json` 查看状态、执行次数及项目累计用量，`task.log` 记录命令日志，`result.json` 保存最近一次结构化回执。相同参数的任务不能同时启动。调度器按分钟检查进度，无需模型轮询。

只有本地额度暂停且配置了读数文件时，调度器才等待新的 ready 读数。支持恢复分析、开启 `--resume-chunks` 的生成、派工前暂停的批处理、机审与已批准的自动制作。带 `--force` 的任务、worker 已失败或服务商拒绝的任务不会自动重放。项目配置改变会停止恢复。进程退出或机器休眠后需外部调度或重新提交相同命令。增量重用依赖原工作区、相同输入、已验证分块和音频缓存。

`cost-report` 输出 JSON 和 `artifacts/.execution/cost-report.md`。命中率按各阶段单位计算，重复率按相同阶段、范围和任务键的非缓存执行次数计算。汇总表分开显示预留、完成和未知费用。文本 token 来自可用的用量回执，绝不换算为 credits。账本中的角色、工作票、时间、目标、目的与规模可用于逐次核对。渲染按预演所需的新增 take 预留，异常时以渲染清单核实实际成功数。账本仅约束经过本项目入口的工作，不覆盖其他终端、独立基准脚本或外部代理。
