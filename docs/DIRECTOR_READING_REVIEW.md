# 导演顺读与分场说戏 · 评审交接

请独立审查 `feature/director-reading` 相对 `4859a79a874871cb7adb01d69b0cb0d4c356275a` 的增量。先看最终文件和完整差异，再用离线测试验证。请按影响排序，列出文件与行号、触发条件、实际结果、期望结果和最小复现。将可复现缺陷与尚需真实书稿验证的判断分开。

## 范围与版本

- 原始导演提交为 [da45e28](https://github.com/eric-marcus/audio-noval/commit/da45e281c7811d499c7e11bf657b08529a33c710)，基于 `47f0359`。评审分支同时继承了 [main 的预算与审批更新](https://github.com/eric-marcus/audio-noval/commit/4859a79a874871cb7adb01d69b0cb0d4c356275a)。仅看原始提交会漏掉两种导演指令共存的处理。
- [查看相对固定基线的完整差异](https://github.com/eric-marcus/audio-noval/compare/4859a79a874871cb7adb01d69b0cb0d4c356275a...feature/director-reading)。合并提交的普通 `git show` 可能只显示冲突解决部分。
- 变更覆盖分析、全书综合、人工审定、编剧与返工的上下文。听审实验、Fish 请求、音色能力库、选声门禁和计费策略均未纳入本次增量。

## 按执行顺序看改动

| 步骤 | 文件与入口 | 行为和约束 |
| --- | --- | --- |
| 1. 接入前情 | [preproduction.py](../tools/preproduction.py) 的 `analyze` 与 [director_reading.py](../tools/director_reading.py) 的 `rolling_memory` | 从已完成的前章选择最近摘要、命中本章姓名或旧别名的人物、未解悬念。上限 1,800 字符、16 份引用、三个未解悬念。输入引用参与检查点摘要，加载时检查顺序、文件哈希及来源。 |
| 2. 区分人物和场次 | [analysis.schema.json](../schemas/analysis.schema.json)、[director_profiles.py](../tools/director_profiles.py)、[director-profiles.schema.json](../schemas/director-profiles.schema.json) | 人物快照增加画像和分对象语气。情节节点增加场景、叙事视角、意图、阻碍、信息差及翻转行。要求动作和翻转行有单行引文。新字段可选，保留旧文档读取路径。 |
| 3. 归纳情绪变化 | [director_outline.py](../tools/director_outline.py) 的 `stage_boundaries` | 保留情绪原词，优先用类别比较和分组。强度相差至少两级也会产生候选分界。张力和伏笔回收仍分别参与。 |
| 4. 结合后文回看 | [director_synthesis.py](../tools/director_synthesis.py) 的 `synthesize_book` 和 [director-revisits.schema.json](../schemas/director-revisits.schema.json) | 可选模型综合从每阶段最多抽一个目标，优先翻转和高张力，总计约 3,200 字符。回看并入最后一次全书请求。模型只能引用给定目标和可见证据，至少一条证据在目标行之后。更长的输入仍可能增加中间归纳轮次。 |
| 5. 导演决定公开内容 | [outline_review.py](../tools/outline_review.py)、[outline-review.schema.json](../schemas/outline-review.schema.json) | `scene_book` 是含私有推断的初稿。导演在审核表编辑或删除 `scene_notes`。批准时复查原文、人物、引用和不确定项。最终以绑定总纲和 Bible 的审批记录为准。 |
| 6. 局部下发 | [context_builder.py](../tools/context_builder.py) 的 `prepare` 和 `support` | 按章节和当前行筛选，只投递 `line/speaker/to/intent/play/avoid`。优先放入 `scene_direction`，超预算中止。再选人物特征、对话对象语气、首条关系与知情信息及状态。编剧和返工使用同一路径。 |
| 7. 与当前主线兼容 | [上下文说明](CONTEXT.md)、[分场手册与考卷](DIRECTOR_READING.md) | 保留原有 `performance_guidance` 的完整区间匹配和可选预算。具体分场指令优先于冲突的通用提示。有分场指令的窗口不再生成规则式 `local_direction`。保留分层预算、预演合同和检查点校验。 |

## 请重点复核

1. **时间边界和剧透**。让早期台词、后文反转和同章相邻台词各带不同标识。分别检查编剧、返工、窗口外相邻原文和整段提示。私有原因、隐藏动机、未来章节与证据 ID 不应随场景卡进入编剧提示。公开字段是人工审核的自由文本，字段隔离无法识别所有语义剧透。
2. **证据和身份**。尝试改掉角色、对话对象、单行引文、翻转行和回看引用。检查同名异人、同一行多个说话人、别名归并后的重复指令，以及跨块引用。引文存在本身不能证明发话人归属或动机正确。
3. **记忆和失效**。尝试修改直接前章及更早的依赖、补录缺章、同名悬念重开、角色隔多章回归。检查是否错误复用、遗漏必要信息或过度失效。顺读扫描已完成前章，传给模型的字符上限不限制本地扫描成本。
4. **预算和兼容性**。分别验证旧总纲、只有固定提示、只有分场卡和两者并存。检查大窗口内多条指令、支持预算归零、卷级复用、管理预算耗尽和恢复。关注同一窗口中没有分场卡的其他台词失去规则提示的影响。
5. **模型质量证据**。五场样题的单元测试使用预制回答，可验证审批及字段流转。真实理解能力要用相同原文、相同可见前情、相同模型和预算进行独立盲评。当前没有真实模型评分或听感提升结论。

## 离线复核

以 `4859a79` 为基线的整合版本全量 267 项通过，包含分场 9 项、主线固定提示 4 项和预算恢复 9 项。早期共享工作区的 271 项包含独立听审改动，测试集合不同。

在已安装仓库依赖的独立检出目录运行。无需真实模型或 Fish 凭据。全量回归中有本机模拟服务。

```bash
git diff --stat 4859a79a874871cb7adb01d69b0cb0d4c356275a HEAD
git diff --check 4859a79a874871cb7adb01d69b0cb0d4c356275a HEAD
python -m unittest discover -s tests -p 'test_director_reading.py' -v
python -m unittest discover -s tests -p 'test_v3_guidance.py' -v
python -m unittest discover -s tests -p 'test_budget_recovery.py' -v
python -m unittest discover -s tests -v
```

重点读 [两卷端到端用例](../tests/test_director_reading.py#L114)。它模拟全书回看，人工改写提案后检查编剧、返工、固定提示共存、窗口隔离和预算不足。另见 [固定提示回归](../tests/test_v3_guidance.py) 与 [预算恢复回归](../tests/test_budget_recovery.py)。实测记录见 [变更日志](../change.md)。
