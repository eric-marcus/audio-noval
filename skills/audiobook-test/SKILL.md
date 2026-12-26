---
name: audiobook-test
description: 通用首章技术测试：完整 TXT 接入后，限定一至两章，自动选声、编辑、免费 s3-pro-free 渲染和局部返工；不要求全书 Bible 或正式制作审批。
---

# 首章技术测试

测试目标是验证真实链路与暴露问题。沿用通用 `tools/audiobook.py`、既有配置和增量缓存，不为测试创建假卷、全书分析、Bible、导演批准、batch worker 或模拟听审。

## 最小路径

1. 用 [audiobook-intake](../audiobook-intake/SKILL.md) 接入原文，核对首章边界。复用已有索引。整书只做结构识别，深入处理限定目标章。
2. 查看本章有限原文窗口。需要结构化情节、人物与声音画像时执行 `analyze --project <配置> --chapter <章ID> --dry-run` 后分析该章；支持外部完整 Analysis JSON 导入。分析须带真实原文证据，不能为通过 schema 编造报告。单纯技术链路测试可直接依据该章原文编辑，无需先生成分析文件。
3. 用户授权自动推荐时，通过可用的 Fish 只读选声 MCP/API 查询旁白和本章实际说话人的音色；复用返回的真实 ID。没有查询能力、凭据或免费模型权限时据实报告阻塞，不构造 ID。保存一份 `test-casting.schema.json` 格式的选声记录：`method`、推荐依据 `note`、`voices` 和 `aliases`。例如结构为 `{method:"mcp-recommended",note:"实际推荐依据",voices:{narrator:{id:"真实返回ID"}},aliases:{}}`；这是格式说明，不能作为真实选声证据。
4. 明确测试范围并导入选声：

   ```bash
   python tools/audiobook.py set-workflow --project <配置> --mode test --from-chapter <首章ID> --to-chapter <首章ID> --input <选声记录相对路径>
   ```

   最多两章；模型锁定 `s3-pro-free`，配置或选声记录不一致时阻断。不要改成 `preproduction.required=false` 绕过流程。
5. 编辑走 `generate --dry-run` 检查窗口预算后调用现有引擎，或用 agent 编辑本章并 `import-plan --input <相对JSON路径>`。输入契约见 `schemas/plan.schema.json`。通用命令会补来源和测试标记。保持原文内容、顺序、发话归属；旁白逐字保留，台词只去外层引号；疑问显式记录。已有稿只用 `patch-plan` 定点修改，不反复整章生成。
6. `validate` 后 `render --dry-run`，检查模型、实际 run 数、缓存和待合成数。显式 `review_span` 的铺垫、转折和回应可从 `delivery_trace_review` 核对到实际请求，确认转折段已编译出结构化提示或已记下具体编辑例外。既有授权允许自动测试时，复核剧本后记录真实文件 SHA，以 `render --approved-sha256 <该SHA>` 绑定本次精确输入。测试中记录该参数为版本约束。全部章节命令都须传 `--project <配置> --chapter <章ID>`。[场景表演指南](../../docs/SCENE_DIRECTION.md)
7. 检查实际成品可解码、时长、响度、run 完整性；有工具就核查免费调用和花费。再次 dry-run 检查缓存复用。真实听过才写试听结论，无法听审时明确仅完成技术验证。QC 可选，缺依赖不阻止技术样本生成。

## 局部迭代与停止

文本/归属/提示问题走带 SHA、段落白名单和锚点的 `patch-plan`；字对人对的合成问题只 `--redo <run>`，选已有候选用 `--select`。依照 [REVISIONS.md](../../docs/REVISIONS.md) 做预演和缓存核对。没有批准基线的技术样本不宣称具有正式版本的冻结混音保证。

免费模型报认证、配额或服务错误时停止，不自动换付费模型，不为“跑通”反复重试。key 只通过进程环境或安全凭据渠道注入，不能写入选声 JSON、脚本或文档。

交接只保留原文、索引、实际选声、剧本、渲染缓存/记录和音频。测试模式不允许正式 Bible 批准、批量生产、听审批准、版本晋升或交付。需转正式制作时执行 `set-workflow --mode production --project <配置>`，再走 [audiobook-production](../audiobook-production/SKILL.md)；旧测试稿及缓存可作参考素材，必须按正式 Bible 生成/复核新稿，不能直接把测试标记删除后宣称验收。

汇报：范围、模型、实际请求/缓存、产物路径、技术验证、待试听问题；不要把测试扩大为全书制作。

需要比较候选时使用 [试镜流程](../../docs/CASTING.md)。按测试范围运行章节分析、盲评和同场合选，把推荐的 test_casting 文件交给 set-workflow。保留试听未覆盖项。合成和 Astra 评分分别按授权预算执行。
