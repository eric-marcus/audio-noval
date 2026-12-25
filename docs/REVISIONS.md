# 保留已确认成果的多轮打磨

制作分成四个独立对象：内容缓存保存不可覆盖的 take；每次候选的 manifest 保存各个 run 实际选用的 take；批准版本保存完整音频、干声、处理后片段、剧本、run、听审与比较记录；`versions/current.json` 指向当前批准版本。内容相同可以复用音频，场景选择互不传播。

```mermaid
flowchart LR
  P[当前剧本 + SHA] -->|段落白名单补丁| Q[修订剧本]
  A[当前批准版本] -->|继承选 take 与增益| C[独立候选]
  Q --> C
  T[不可覆盖的 take 缓存] --> C
  C --> L[全长八维听审 + 目标 A/B + 相邻与未改处复核]
  L -->|revision-accept| V[批准快照 + 更新 current]
  V -->|revision-rollback| A
```

## 1. 只改明确授权的段落

`patch-plan` 读取 [Plan Patch v1](../schemas/plan-patch.schema.json)。补丁同时绑定当前剧本文件 SHA、段落白名单和原文锚点；逐段只允许修改 `speaker/text/direction`，删除 direction 用 `null`。不支持插入、删除或重编号 scene/segment，确保多轮返工仍能使用稳定位置。未编辑的段落与 scene 元数据原样保留，音色只按实际角色补齐或移除，旁白仍须回源。

```json
{
  "base_plan_sha256": "填写当前完整64位SHA",
  "allowed": ["sc02#3"],
  "edits": [{"at": "sc02#3", "anchor": "该段现有正文中的连续文本", "changes": {"direction": "压住怒意，句尾稍松"}}]
}
```

```bash
python tools/audiobook.py patch-plan --project books/my-book/project.json --chapter chapter-001 --input patch.json
python tools/audiobook.py patch-plan --project books/my-book/project.json --chapter chapter-001 --input patch.json --apply
```

默认只输出候选和影响报告，`--apply` 校验后归档旧稿并发布。旧 SHA、错误锚点、越界修改、重复编辑和无实质改动均拒绝。发布后的新 plan SHA 仍须人工复核后才能渲染。

批量退回走相同的补丁机制：新 worker 只接收基稿 SHA、指定段落、有限原文窗口、短返工指令和本次输入预算；不回传主 agent 的全局概览。correction 推荐明确填写 `at: "sc02#3"`。仅按原文行定位时，必须完整覆盖带来源映射的 scene，不能因与一个大分块部分相交就放开该分块的全部段落；无法确定则要求显式 `at`。生成时记录的 `source_range` 是保守的原文分块范围，不声称具备逐句对齐精度。无修订意见的章节直接复用精确原文件；有意见的章节也不能返回整章 plan。

## 2. 从批准基线渲染候选

```bash
python tools/audiobook.py render --project books/my-book/project.json --chapter chapter-001 --dry-run --scope sc02#3
python tools/audiobook.py render --project books/my-book/project.json --chapter chapter-001 --approved-sha256 '<新版plan SHA>' --scope sc02#3
python tools/audiobook.py render --project books/my-book/project.json --chapter chapter-001 --approved-sha256 '<plan SHA>' --redo sc02#3 --scope sc02#3
python tools/audiobook.py render --project books/my-book/project.json --chapter chapter-001 --approved-sha256 '<plan SHA>' --select sc02#3=2 --scope sc02#3
```

通用入口自动使用当前批准版本；可用 `--baseline-version artifacts/chapter-001/versions/<版本>/version.json` 明确声明，且须与 current 一致。更换基线先显式回滚。直接使用 `fish_audiobook.py render` 时，基线参数为 `--baseline-manifest`。

已有基线时，新增、删除、合并、拆分或重新选 take 的 run 都必须落在 `--scope` 匹配的范围内。run 会按相邻同说话人分组，因此修改一个 segment 可能使多个 run 合并或拆分；预演会分别列出改变、移除、需合成、需后期和需复核的 run。dry-run 与真正渲染使用同一影响计算。首次合成相同内容的多个位置只生成一个素材，随后各自固定选择。

局部模式复制未改的处理后 WAV，并核对 SHA，冻结原批准版本的逐角色增益和 master 增益；最终文件仍须重新拼接、编码，其 SHA 可以变化，下游绝对秒数也可能移动。前后邻接位置会进入复核范围。新角色、装配参数/采样率变化或峰值超出原余量会阻止局部模式；明确使用 `--global-remix` 才全章重做后期并扩大比较/听审范围。全局重混也不会自动放开正文和 take 的编辑范围。

缓存只追加 take，以现存最大编号加一分配，单个内容键加锁；音频和逐 take SHA 元数据不覆盖。新候选与显式选择不写共享 `selected`。未建立基线的位置可复用最早的完整、校验通过的素材，这是候选素材复用，仍须听审和晋升才能成为批准选择。

指定重录失败时，即使能回用旧音频生成可播放候选，结果仍为失败/partial，`rework_status=failed`，不能听审批准、晋升或交付；它不会改动原批准版本。无可用素材时也不会把删减后的拼接当作完整成品。

## 3. 比较后显式晋升

先用 `quality-template/listen-review` 完成[八维全长听审](PRODUCTION_QUALITY.md)，再生成比较模板：

```bash
python tools/audiobook.py revision-template --project books/my-book/project.json --chapter chapter-001 --run-dir artifacts/chapter-001/renders/<候选>
python tools/audiobook.py revision-accept --project books/my-book/project.json --chapter chapter-001 --run-dir artifacts/chapter-001/renders/<候选> --input artifacts/chapter-001/renders/<候选>/comparisons/<模板>.json
python tools/audiobook.py revision-current --project books/my-book/project.json --chapter chapter-001
```

[比较记录](../schemas/revision-acceptance.schema.json)绑定精确基线版本和候选 run 文件 SHA，`review` 指向候选音频的完整听审。每个改变/移除的 run，以及全局重混涉及的全部 run，都须填写原问题 `problem`、成功标准 `criterion`、A/B 结论、说明和两版各自时间线中的证据。新增 run 没有旧侧证据，移除 run 没有新侧证据；已有侧必须提供覆盖该 run 的有效秒数，新侧还须落在听过的范围内。首次建立基线也必须写目标与验收标准，并完整听审。

`decision=approved`、实名 reviewer、说明、`unaffected_verified=true`、`neighbor_verified=true` 都不可省。每个目标须为 `improved` 或明确接受的 `accepted_tradeoff`；仍有 open 问题、退步、漏比较、证据越界或版本已过期均阻止晋升。模板不预填任何通过结果。首次批准会创建基线，此后的候选都必须从当前基线继承。

晋升复制自包含批准快照，校验其 plan/run/audio/manifest 和片段 SHA，最后在章节锁内核对 current 未变化才更新指针。批准对象的结构见 [Audio Version v1](../schemas/audio-version.schema.json)。`deliver` 对新版渲染还会核对 run 已成为当前批准版本；单纯通过候选听审不能跳过比较晋升。

这些约束确保范围、版本和证据齐全；表演是否更好、情绪是否有递进、是否耐听，仍由真实试听和导演判断。相似度 QC 仅为筛查建议，不能自动替代艺术判断或比较结论。

## 4. 回滚与交付批准快照

```bash
python tools/audiobook.py revision-rollback --project books/my-book/project.json --chapter chapter-001 --version artifacts/chapter-001/versions/<祖先版本>/version.json --note '新版情绪承接不如旧版，恢复上一批准版'
python tools/audiobook.py deliver --project books/my-book/project.json --chapter chapter-001 --run-dir artifacts/chapter-001/versions/<当前版本>/render --input artifacts/chapter-001/versions/<当前版本>/review.json
```

回滚只能选择当前批准历史中的祖先；校验快照、来源和当前角色锁后，归档现行剧本、恢复旧剧本的精确字节和 current 指针，并保存理由。批准快照自带交付所需音频，即使临时候选目录已删除也可交付。比较记录和原 run 保留最初送审路径，实际读取批准快照中的音频，并继续核对原音频 SHA。

直接指定当前批准快照的 `render` 目录时，交付使用其封存剧本，因此可以一边保留尚未接受的工作稿，一边交付当前批准版。基线引用、批准历史和候选采用哈希及项目内路径，项目整体移动目录后仍可继续比较和渲染。

manifest v2 不具备冻结增益、干声/片段 SHA 和独立场景选择，不能直接冒充新基线。首次接入可用 `render --legacy-manifest <旧manifest相对路径> --global-remix`，同时提供正常的 `--approved-sha256`：工具验证完整旧 manifest、run 顺序及逐位置的内容/音色/请求键，然后按其各自的 take 从指定缓存取素材，忽略共享 selected。所有素材齐全时无需新 TTS；它会重新导出并建立新的片段 SHA，须完整听审和首次晋升。已建立批准基线后禁止再次从旧 manifest 覆盖。

也可用 `--select` 逐 run 明确选取旧 take。带逐 take SHA 的新缓存可自动复用；历史缓存不带逐 take 元数据时必须通过上述显式导入或选择确认。旧 run 的原听审/交付接口保留兼容，但不会生成新版批准历史，也不获得新版局部保真保证。
