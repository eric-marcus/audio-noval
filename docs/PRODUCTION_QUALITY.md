# 精品音频的制作与验收

[场景表演与返工](PERFORMANCE_PRODUCTION.md)说明新剧本的意图审批、合成边界、可选试录、盲听观察和逐场验收。

目标是可长时间聆听、有角色表现与戏剧张力的成品。文本正确、请求成功、音色相似度达标是局部检查；最终版本还要经过表演、叙事节奏与声音完成度的听审。

## 制作过程

1. **前期分析与选声**：独立保留情节起伏、人物弧光、知情边界和引文，Bible 锁定已经确认的制作口径并索引资料。选声时实际试听平静、冲突、低声和长句，对比角色辨识度，确认声音能承受人物弧光。
2. **代表性片段试制**：批量制作前，用 `pilot-select` 从范围中选择高潮、张力上升和安静反差片段，`pilot-build` 对同文制作不同风格样本。实际音频听审后由 `pilot-approve` 确认风格，再允许 `batch-create` 分派。比较多个 take 与目标作品，评价自然度、潜台词、情绪收放和长听疲劳；审美及竞品比较由制作人判断。详见 [BATCH_PRODUCTION.md](BATCH_PRODUCTION.md)。
3. **按场表演设计**：模型只接收当前位置原文、相关角色、规则和预算内资料。方向提示应简短、可表演，描述意图、重音、呼吸与节奏，避免每句高强度情绪。声音描述和当前情绪提示排在可扩展的关系/知情列表之前；原文、事件顺序和说话内容仍须忠实。
4. **选 take 与衔接**：按 run 缓存、比较与定点重录。情绪可以变化，角色身份与发音口径需要稳定。重录后连同前后 run 一起试听，检查呼吸、音量、情绪、空间距离。
5. **声音设计与混音**：决定环境、音乐、空间和留白如何服务叙事，避免遮挡人声。干声可以是审美选择，需要说明实际效果。当前渲染器提供拼接、间隔和响度处理，尚未提供自动配乐、拟音或空间编排。外部制作后，把最终文件放在该章 render 目录，更新 `run.json` 的 `audio/duration` 和各 run 时间位置，再建立听审。
6. **完整听审与交付**：最终音频全长试听，记录八项结果、时间证据和问题定位，确认后导出与该版本绑定的交付副本。

## 按角色核对音色锁

新 `approve-bible` 生成 Bible v1.2，将音色锁保存为 `preproduction/voice-locks/<内容哈希>/index.json` 和逐角色 JSON。项目与 Bible 引用同一索引及 SHA；索引只有规范名、别名、文件路径和 SHA。运行时用名字索引匹配原文，只打开当前角色文件；剧本核对只读取实际使用的说话人。代码核对声音 ID，不向模型传输全书音色表。

批准时仍需完整审核选声表。全书来源/分析的失效检查仍遍历文件哈希，但不再解析所有人物分析。

```bash
python tools/audiobook.py voice-check --project project.json --chapter arrival

# 旧版人工维护、preproduction.required=false 的项目显式迁移存储
python tools/audiobook.py index-voices --project project.json
```

`index-voices` 保留原配置历史，要求所有 ID 已选定，不改变剧本。要求批准 Bible 的旧项目通过重新 `build-bible --force`、`outline-review` 审定总纲和人工 `approve-bible` 转为新结构。旧内嵌配置/Bible 仍可读取，但仍加载内嵌音色表；迁移后才有按角色文件读取的效果。

`voice-check` 证明剧本使用锁定 ID；合成音频听起来是否漂移需要实际听审。

## 绑定最终音频的听审

原 `review` 是绑定剧本 SHA 的审查。Listening Review v1 另外绑定项目、章节、剧本 SHA、`run.json` 文件 SHA 和最终音频文件 SHA。换 take、重录、重混音或修改时间线后，旧听审不能用于新版交付。

```bash
# run-dir 从 render 回执取得，下例为路径示意
python tools/audiobook.py quality-template --project project.json --chapter arrival --run-dir 'artifacts/arrival/renders/<run>'

# 人工完整试听、编辑生成的模板，再登记意见
python tools/audiobook.py listen-review --project project.json --chapter arrival --run-dir 'artifacts/arrival/renders/<run>' --input feedback/listening.json

# 检查交付条件，回执给出 metrics.ready / blockers
python tools/audiobook.py quality --project project.json --chapter arrival --run-dir 'artifacts/arrival/renders/<run>' --input feedback/listening.json

# 导出该版本的交付副本
python tools/audiobook.py deliver --project project.json --chapter arrival --run-dir 'artifacts/arrival/renders/<run>' --input feedback/listening.json
```

模板不预填通过、已试听范围或人工结论；guide 列出 run ID、角色、take、起始秒、时长和听审标准：

| 维度 | 听审内容 |
| --- | --- |
| fidelity | 漏字、多字、重复、发话归属及原文一致性 |
| identity | 角色辨识度、音色/口音稳定，情绪变化时的身份连续性 |
| acting | 意图、潜台词、情绪递进与收放，是否平读或持续用力 |
| pronunciation | 专名、多音字、断句、重音、清晰度 |
| pacing | 推进、呼吸、停顿、张弛和长听疲劳 |
| continuity | run、场景及既有章节/表演参考之间的连续性 |
| sound_design | 空间、环境、音乐和留白是否支持叙事；干声选择的效果 |
| mix | 最终文件可播放、响度、峰值、噪声、削波、接缝和可懂度 |

所有维度需要 `pass`、听感说明和秒数证据；`listened_ranges` 的并集须覆盖全长。问题用 `run_id/start/end` 定位，对应 `render --redo 'sc01#2'`。`needs_changes` 可保存返工意见；未结问题、未通过维度、试听缺口或未人工确认都阻止交付。

`deliver` 复制最终音频、原始字节的剧本/run/听审及清单到章节 `deliveries/<id>/`，复核文件 SHA。原渲染目录随后改变不会覆盖交付副本。

工具校验人工结论的版本、范围和证据完整性，无法证明某人确实听过，也不凭填写表格证明作品有竞争力。真人试制比较、实际播放与听感判断仍是必要制作工作。新增测试使用离线音频夹具，没有进行真人听审、付费 TTS 或声学质量测评。

局部返工流程支持独立候选、批准基线和比较晋升。新版 manifest v3 的 `deliver` 除完整听审外，还要求候选通过 `revision-accept` 成为 current；局部模式冻结增益并核对未改片段 SHA。完整命令、A/B 证据与旧素材接入限制见[多轮打磨](REVISIONS.md)。艺术改善仍须真实试听判断。
