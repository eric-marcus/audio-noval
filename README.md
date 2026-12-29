# Audio Novel Pipeline

将 UTF-8 小说原文制作成有角色表演、叙事张力与连续听感的多角色音频作品。支持完整 TXT、无卷章节目录和真实分卷；原文结构与制作批次独立。

按目标使用通用 skill 集：

| 目标 | Skill | 工作流 |
|---|---|---|
| 原文接入 | [audiobook-intake](skills/audiobook-intake/SKILL.md) | 完整 TXT 无损拆章或现成章节建索引，不推测卷 |
| 首章技术测试 | [audiobook-test](skills/audiobook-test/SKILL.md) | 最多两章 → 自动推荐选声 → 编辑 → 免费渲染 → 局部迭代 |
| 正式制作 | [audiobook-production](skills/audiobook-production/SKILL.md) | 逐章证据分析 → 真实卷/可选范围汇总 → Bible 确认 → 风格试制 → 批量制作 → 听审晋升交付 |

正式制作由编排 skill 协调，但保留独立审查阶段：[audiobook-script-generic](skills/audiobook-script-generic/SKILL.md) 负责剧本编辑与逐句复核；[audiobook-render-generic](skills/audiobook-render-generic/SKILL.md) 负责渲染、技术 QC、人工听审与 A/B 晋升。编辑通过和音频通过是两次不同的审查，不会因生成或渲染成功而自动成立。

测试复用通用工具，不要求全书分析、不制造批准材料；plan/run 保留测试标记，不能作为正式成品交付。详见 [WORKFLOWS.md](docs/WORKFLOWS.md)。正式前期操作见 [PREPRODUCTION.md](docs/PREPRODUCTION.md)，精品制作与音色锁索引见 [PRODUCTION_QUALITY.md](docs/PRODUCTION_QUALITY.md)。

范围试制与多 worker 批量入口见 [BATCH_PRODUCTION.md](docs/BATCH_PRODUCTION.md)：自动从指定范围选出张力峰值、爆发上升与安静反差，实际样本听审后确认风格；主 agent 管理较广情节脉络并逐波审核，worker 默认最多两章后退出，新任务启用新进程，不续接对话历史。

通用入口是 `tools/audiobook.py`。它不依赖某本书的角色名、Bible Markdown 章节或固定目录结构。当前支持 Fish Audio 合成，文本模型通过 Sol 和 Luna 的兼容端点调用。剧本和听审格式独立于服务商；其他 TTS 服务商需要新增渲染适配器。

## 试镜、表演和自动质检

- [选角与盲听试镜](docs/CASTING.md) 支持 `casting-catalog` 查询、分析驱动的试镜计划、缓存试演、盲评与同场角色合选。
- [场景表演](docs/SCENE_DIRECTION.md) 记录情绪变化、潜台词和关键句，并在提示预算内复用前章演绎经验。
- [执行预算与恢复](docs/EXECUTION_CONTROL.md) 说明模型路由、项目账本、额度暂停、后台任务和 `cost-report`。支持[长篇总纲分阶段授权](docs/PREPRODUCTION.md#长篇分阶段授权)和[批次预算追加、取消与迁移](docs/EXECUTION_CONTROL.md#预算变更)。
- [三级机器质检](docs/MACHINE_QUALITY.md) 用 `machine-qc` 检查最终音频，支持本地 ASR 和有预算的 Gemini Flash 重点听审。
- [多章制作](docs/AUTO_PRODUCE.md) 用 `auto-produce` 预演、绑定批次审批、断点续跑和定向重录，输出供人工听审的候选。默认新合成和 Gemini 音频输入预算均为零。

## 安装

需要 Python 3.10+（Linux/macOS；章节锁使用 `fcntl`）。渲染另外需要 `ffmpeg`、`ffprobe` 和 `FISH_API_KEY`。声音 QC 推荐 Python 3.11 或 3.12，并安装独立的 QC 依赖。

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# 需要声音 QC 时：pip install -r requirements-qc.txt
```

文本任务按职责分别使用 Sol 与 Luna。首次使用请配置[本地端点、双重额度授权与批次预算](docs/EXECUTION_CONTROL.md)。模型调用在额度缺失或过期时暂停。密钥通过环境注入。

## 新建一本书

仓库根目录支持同时维护多本书，每本书一个独立目录，原文、剧本、分析和渲染结果都落在各自目录下。推荐用 `init-book` 直接建到 `books/<id>/`：

```bash
python tools/audiobook.py init-book --id my-book --title '我的书' --language zh
```

生成 `books/my-book/project.json`、`books/my-book/sources/` 和 `books/my-book/artifacts/`。也可以在任意目录建独立项目：

```bash
python tools/audiobook.py init books/my-book --id my-book --title '我的书' --language zh
```

`init-book` 默认写到仓库根目录，可用 `--root <目录>` 覆盖 books 父目录。后续所有命令用 `--project books/<id>/project.json` 指向对应书，互不串文件。

编辑 `books/my-book/project.json`：用 `split-source` 接入完整 TXT，或用 `index-sources` 扫描已有章节。全书宏观阅读与源文编剧分工可选择[宏观 Bible 路径](docs/MACRO_BIBLE.md)。角色和音色不用预先手填齐，初始 narrator ID 为 `null`。新项目默认正式模式，分析模型提出声音画像，先通过[事件驱动总导演](docs/PREPRODUCTION.md#总导演-v3) 核定全书事件链及精华总纲，再通过[AI 自主真实试镜](docs/CASTING.md) 筛选角色声音（人工可选覆盖），确认后由 `approve-bible` 锁声及别名；首章测试显式选择 test 模式。章节 ID 使用英文、数字、下划线或连字符；标题和说话人支持 Unicode。

所有文件路径相对于 **project.json 所在目录**，与调用命令时的目录无关。原文是 UTF-8 `.txt`，一条章节记录对应一个文件。路径不能逃出项目目录，输出目录不能包含原文或项目配置。某章的 source 引用缺失时命令会报错并指出章节 ID 与缺失路径。

```json
{
  "schema_version": "1.0",
  "id": "my-book",
  "title": "我的书",
  "language": "zh",
  "output_dir": "artifacts",
  "preproduction": {"required": true, "bible": "artifacts/preproduction/final_bible.json"},
  "context": "供模型参考的故事背景",
  "rules": ["旁白逐字保留原文，台词不改事实和专名"],
  "voices": {
    "narrator": {"id": "填写真实音色ID", "title": "旁白"},
    "角色甲": {"id": "填写另一真实音色ID", "description": "沉稳、语速略慢"}
  },
  "aliases": {"甲先生": "角色甲"},
  "render": {"provider": "fish", "model": "s3-pro-free"},
  "chapters": [{"id": "chapter-001", "title": "第一章", "source": "sources/chapter-001.txt"}]
}
```

`render.config` 可指定相对路径的 Fish 请求及后期参数 JSON；省略时使用渲染器默认值。通用 CLI 固定使用配置中的音色，不自动选声，不接受环境变量偷偷替换音色。

Fish S3 Pro Free 专用配置见 [config/s3_free.json](config/s3_free.json)。显式设置该配置后，plan 的可选 `delivery` 会编译为 S3 Pro 控制语法，支持短动作提示、唯一文本片段上的成对标签及中文 tone3 词典；渲染预演会固化编译后 payload，执行前校验 SHA 一致。每个 run 按 UTF-8 字节预算切分，静音/错误 WAV 不进入缓存。已有项目不会被静默迁移。专项编译单测用 `.venv/bin/python -m unittest tests.test_s3_free -v`。

## 跑通不调用 API 的示例

仓库提供自写的英文最小示例，显式使用 `preproduction.required=false` 的既有设定兼容模式。音色 ID 是演示占位值，仅用于导入、校验和预演；新书使用默认开启的完整前置流程。

```bash
python tools/audiobook.py inspect --project examples/minimal/project.json
python tools/audiobook.py generate --project examples/minimal/project.json --chapter arrival --dry-run
python tools/audiobook.py import-plan --project examples/minimal/project.json --chapter arrival --input input-plan.json
python tools/audiobook.py validate --project examples/minimal/project.json --chapter arrival
python tools/audiobook.py render --project examples/minimal/project.json --chapter arrival --dry-run
```

重复导入会拒绝覆盖；确需替换时传 `--force`，旧 plan 按内容 SHA 存入 `history/`。输入 plan 的说话人别名会映射到配置中的规范名；已声明但与项目不同的音色会报错。

## Bible 确认后的生成、听审与渲染

```bash
# 分块生成；生成完仍需人工对照原文和选声
python tools/audiobook.py generate --project books/my-book/project.json --chapter chapter-001 --engine auto

# 校验结果返回 metrics.plan_sha256；人工复核的是这个版本
python tools/audiobook.py validate --project books/my-book/project.json --chapter chapter-001

# 预演返回 runs/cached/to_synthesize，不请求 API，也不要求安装 ffmpeg
python tools/audiobook.py render --project books/my-book/project.json --chapter chapter-001 --dry-run

# 独立正式剧本由导演提交 Review v1。批次剧本走 batch-review
python tools/audiobook.py review --project books/my-book/project.json --chapter chapter-001 --input feedback.json --director --note '<导演的复核依据>'

# 仅在导演批准后传入已复核的完整 SHA。真正执行会调用合成服务
python tools/audiobook.py render --project books/my-book/project.json --chapter chapter-001 --approved-sha256 '<SHA256>'

# run-dir 使用 render 结果中的 artifacts.run_dir
python tools/audiobook.py qc --project books/my-book/project.json --chapter chapter-001 --run-dir 'artifacts/chapter-001/renders/<运行目录>' --takes
```

`--timeout` 控制单次模型调用超时。初编可加 `--resume-chunks` 复用相同提示下已校验的分块；已有稿返工用 `patch-plan` 绑定 SHA 和编辑白名单。渲染保留 run/take 素材缓存与独立位置选择；已有批准基线后，`--redo 'sc01#2'` 或 `--select 'sc01#2=1'` 同时需要 `--scope 'sc01#2'`。新候选完整听审后经 `revision-accept` 显式晋升才能交付；支持批准快照和祖先回滚，详见[多轮打磨](docs/REVISIONS.md)。
通用编剧现按原文行分块，`--chunk-chars` 为硬上限，保留原始空白和重复内容；单行超限会要求明确拆行或调整预算。上下文只取当前角色、相关规则和有时间位置的状态，不注入整章/全书摘要。默认完整提示最多 12,000 字符、补充资料最多 3,000 字符；配置、检查及回查见 [CONTEXT.md](docs/CONTEXT.md)。

可显式使用[实验性离线 PRECAST](docs/PRECAST.md)从已独立接纳的导演章节导出逐字骨架和可选意图任务。它不调用模型、不发布计划，也不替代现有编剧、Final Bible、选角或渲染审批；意图补丁须独立审核。

剧本审查使用 [review schema](schemas/review.schema.json)：记录当前 plan SHA、reviewer、决定及带位置的问题。问题类别固定为 `voice_drift/emotion/pronunciation/pacing/missing_text/speaker/other`。提交后存为独立回执，不自动改稿或花费额度。`approved` 不能含 `open` 问题。成品另用 [Listening Review](schemas/listening-review.schema.json)，通过 `quality-template/listen-review/quality/deliver` 绑定最终音频、run 和八维完整听审，重录或换 take 后须重新确认。

```json
{
  "schema_version": "1.0",
  "project_id": "my-book",
  "chapter_id": "chapter-001",
  "plan_sha256": "替换为64位plan哈希",
  "reviewer": "editor",
  "decision": "needs_changes",
  "issues": [{"at": "sc01#2", "category": "emotion", "status": "open", "note": "句尾收住，避免过度激动"}]
}
```

```bash
python tools/audiobook.py review --project books/my-book/project.json --chapter chapter-001 --input feedback.json
```

QC 相似度是筛查信号，不能证明情绪正确、字词完整或声音合适。当前校验会检查来源哈希、锁定音色、唯一场景 ID、非空正文、旁白回源和部分重复问题；**不会认证台词含义、漏句或整章叙事完整性**。这些需要人工复核。普通 `review` 保存反馈。正式单章和试制片段须有 `review --director --note` 的具名批准，批次须有 `batch-review`。提交 `needs_changes` 的独立导演复核可撤回对应批准。执行时校验剧本、原文、Bible、总纲、导演决定和渲染配置。直接预演可从 `metrics.director_blocker` 查看缺项。只有限定章范围的 test 模式允许跳过，测试产物禁止晋升和交付。

[下一轮制作方案与流程图](docs/NEXT_PRODUCTION_PLAN.md) · [独立听审 CLI 任务书](docs/LISTENING_OPTIMIZATION_BRIEF.md)

## 标准输入和输出

| 合约 | 作用 | 文件 |
|---|---|---|
| Project v1 | 书籍、角色、规则、章节索引和路径 | [project.schema.json](schemas/project.schema.json) |
| Analysis v1 / v1.1 | 独立保存章节/卷级分析；v1.1 支持按原文行标注人物状态时间点 | [analysis.schema.json](schemas/analysis.schema.json) |
| Bible v1.1 / v1.2 | 分析引用、身份与问题处置；v1.2 外置音色锁；兼容旧版内嵌 Bible v1 | [bible.schema.json](schemas/bible.schema.json) |
| Director Outline v3 / Outline Review v1 | 带证据的全书解读、导演决定、核心角色与版本绑定 | [director-outline.schema.json](schemas/director-outline.schema.json) / [outline-review.schema.json](schemas/outline-review.schema.json) / [director-findings.schema.json](schemas/director-findings.schema.json) |
| Context v1 | 按原文片段组装的编剧输入、预算、实际长度、取舍及回查引用 | [context.schema.json](schemas/context.schema.json) |
| Voice catalog / lock v1 | 姓名索引与逐角色音色锁，运行时只读取用到的角色 | [voice-catalog.schema.json](schemas/voice-catalog.schema.json) |
| Listening Review v1 | 绑定最终音频与 run 的八维听审、全长覆盖与定点返工 | [listening-review.schema.json](schemas/listening-review.schema.json) |
| Pilot selection / Style approval v1 | 原文证据选样、同文风格试制与范围内音频确认 | [pilot-selection.schema.json](schemas/pilot-selection.schema.json) / [style-approval.schema.json](schemas/style-approval.schema.json) |
| Batch / Director review v1 | 有生命周期与输入上限的并行分派、逐波审核与按行返工 | [batch.schema.json](schemas/batch.schema.json) / [batch-review.schema.json](schemas/batch-review.schema.json) |
| Plan Patch / Revision acceptance / Audio Version v1 | SHA 与段落白名单、逐目标 A/B 晋升、可回滚的批准快照 | [plan-patch.schema.json](schemas/plan-patch.schema.json) / [revision-acceptance.schema.json](schemas/revision-acceptance.schema.json) / [audio-version.schema.json](schemas/audio-version.schema.json) |
| Casting v1 | 人工音色锁、身份映射及疑问处置，绑定 Bible SHA | [casting.schema.json](schemas/casting.schema.json) |
| Plan v1 | 来源哈希、章节身份、说话人、正文及语气 | [plan.schema.json](schemas/plan.schema.json) |
| Review v1 | 版本绑定的人工复核/听审反馈 | [review.schema.json](schemas/review.schema.json) |
| Run v1 | 渲染结果、导演审批引用、模型/配置、时长、响度、逐 run 时间轴 | [run.schema.json](schemas/run.schema.json) |
| Result v1 | 每条 CLI 命令的状态、产物路径、指标和错误 | [result.schema.json](schemas/result.schema.json) |

除 `--help`/参数解析错误外，每条命令 **stdout 只输出一个 JSON**，运行日志走 stderr；退出码 `0` 是成功或预演、`1` 是失败、`2` 是参数解析错误、`3` 表示部分失败或执行暂停。业务返回对象也持久化到 `artifacts/results/`。产物路径相对项目根目录；`init`/`init-book` 的 `artifacts.project` 返回新配置的绝对路径。

```json
{
  "schema_version": "1.0", "operation": "render", "status": "dry_run",
  "project_id": "my-book", "chapter_id": "chapter-001",
  "artifacts": {"plan": "artifacts/chapter-001/plan.json", "result": "artifacts/results/<唯一运行回执>.json"},
  "metrics": {"plan_sha256": "...", "runs": 40, "cached": 39, "to_synthesize": 1},
  "errors": []
}
```

```text
project.json
sources/                         # 原文，工具只读
artifacts/
  preproduction/
    chapters/<chapter-id>.json    # 分块分析合并，原文行号/引文/来源 SHA
    volumes/<volume-id>.json      # 卷级人物弧光、情节起伏与章节依赖 SHA
    final_bible.json              # 精简 Bible；角色/设定及带哈希的分析引用
    voice-locks/<sha>/index.json  # Bible v1.2 / 项目引用的音色索引
    FINAL_BIBLE.md                # 可读制作设定副本
    casting-<sha>.json            # 待人工填写的选声与疑问处置模板
  results/<operation>-<id>.json   # 命令回执，失败也保留
  usage.jsonl                    # 生成端模型调用统计
  .run-cache/                    # 各章节共享的合成 take
  <chapter-id>/
    plan.json                    # 标准剧本（含原文 SHA-256）
    review.md                    # 派生校对副本
    history/<sha256>.json         # 替换前的旧剧本
    reviews/<id>.json             # 人工反馈
    prompts/<id>/chunk-001.txt    # 实际发送或预演的提示
    prompts/<id>/chunk-001.context.json  # 每块上下文、预算及省略记录
    contexts/<id>/context.json    # context 命令的定向预览
    contexts/<id>/excerpt.json    # lookup 命令的原文回查
    deliveries/<id>/delivery.json # 精确音频、run、剧本及完整听审的交付副本
    renders/<唯一运行目录>/
      plan.json                  # 本次合成的版本快照
      run.json                   # 通用 Run v1
      manifest.json              # Fish 详细执行清单，版本 2
      timeline.md
      *.mp3
      scenes/*.wav
      qc.json / qc.md             # 执行 QC 后生成
```

同一章的变更使用文件锁串行执行；Fish 合成还使用项目级渲染锁，避免不同章同时写共享 take 缓存。`plan.json` 原子替换，`review.md` 是派生文件，以 plan 为准。新生成的 plan 默认使用正文分段及配置的语言，不嵌入 Fish 标签，服务商控制标签在渲染时编译。

## 测试

```bash
python -m unittest discover -s tests -v
```

测试在临时项目中验证原文证据、卷级依赖、跨卷人物时间线、人工选声、Bible 门禁及失效、未来章节隔离，并覆盖原有剧本、听审和渲染适配。模型及 TTS 调用使用桩，不消耗 API 额度。实音频 QC 需要另装 QC 依赖和准备音频。
