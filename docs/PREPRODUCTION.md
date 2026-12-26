# 从小说原文形成 Final Bible

本页描述正式制作的前置：从原文逐章提取人物、关系、情绪和声音画像，再由人确认。书可以没有卷；只有真实卷需要卷级分析，可另按章节范围汇总弧光。首章技术测试使用 [audiobook-test](../skills/audiobook-test/SKILL.md)，不要求先分析整书或创建 Bible；模式对照见 [WORKFLOWS.md](WORKFLOWS.md)。

```mermaid
flowchart LR
  A[完整TXT或章节索引] --> B[逐章证据分析]
  B --> C[真实卷或可选章节范围弧光]
  C --> D[Final Bible 草稿与选声表]
  D --> E[人工选声和疑问处置]
  E --> F[已确认 Bible]
  F --> G[剧本与增量渲染]
  G --> H[QC和听审反馈]
```

## 1. 标准原文输入：章节必需，卷可选

```text
books/my-book/
  project.json
  novel/
    第一卷/
      001-相逢.txt
      002-风雨.txt
    第二卷/
      001-重逢.txt
```

UTF-8（可带 BOM），每章一个文件。没有卷时直接将章节放在 `novel/`，不必套一层卷目录。完整 TXT 可用 `split-source` 先预演，再 `--apply` 无损拆章；默认匹配独立整行的「第…章/回」，可指定 `--chapter-pattern`。不会从完卷感言推测卷；目录歧义、章号间隙及作者感言的处理见 [接入工作流](WORKFLOWS.md)。不支持直接解析 EPUB/PDF。工具保留原文。

```bash
python tools/audiobook.py init books/my-book --id my-book --title '我的书' --language zh
# 将原文放入 books/my-book/novel，审核目录后建立索引
python tools/audiobook.py index-sources --project books/my-book/project.json --source-dir novel --force
```

目录和章名按数字自然排序，如卷 2 在卷 10 前。输入根目录直接放章节 TXT 时只生成 `id/title/source`；明确的卷子目录才增加 `volume_id/volume_title`。嵌套超过“卷/章”两层会报错。`--force` 明确替换章目录，旧配置备份到 `artifacts/preproduction/project-history/`。新增、重排章节或改名会改变索引，已有分析需按新目录重新核对。

也可直接编辑章节列表。**章节列表顺序即叙事顺序**，不依赖系统目录遍历结果；没有 `volume_id` 表示没有卷，不再生成虚拟 `book` 卷。旧版以虚拟 `book` 汇总的 Bible 应按新索引重新编译确认。

## 2. 逐章提取：情节、人物与声音画像

```bash
# 先看编号原文、抽取提示和输出结构，不调用模型
python tools/audiobook.py analyze --project books/my-book/project.json --chapter volume-001-001 --dry-run
# 正式抽取；对目录中的每章执行
python tools/audiobook.py analyze --project books/my-book/project.json --chapter volume-001-001 --engine auto
```

`analyze` 不需要先选好角色音色。模型读取原文分块，输出 Analysis v1：

| 字段 | 必须提取的内容 |
|---|---|
| `summary` | 本章发生了什么，限制在本章内容 |
| `beats` | 按顺序记录事件、情绪和 1–5 级张力，覆盖起伏及高潮后的释放 |
| `characters` | 人物与别名、性格证据、进入/离开本章时的状态、关系温度和知情边界 |
| `voice_profile` | 声线年龄感、音区、质感、语速与有证据的口音；分清稳定音色和本场情绪 |
| `threads` | 伏笔的埋设、发展、兑现或尚不确定状态 |
| `pronunciations` | 待确认的专名或多音字，记录问题及依据 |
| `uncertainties` | 归属、身份、年龄、动机等不能确定的事项 |

事件、人物、伏笔和发音问题均需 `evidence`：`chapter_id/start_line/end_line/quote`。工具检查行号范围、原句在该范围内是否真实存在，并绑定原文 SHA-256。虚构引文、越界行号和原文已变的旧报告都会被拒绝。

分块默认目标 8000 字符，使用全章连续的原文行号，长单行不硬切。模型请求可用 `--chunk-chars/--timeout` 调整。不会靠重写原文来满足输出格式。已有分析默认不覆盖，明确返工时使用 `--force` 并保留旧版。

这一步的音色是**选声画像**，不是音色 ID。模型不能凭想象生成一个看似可用的 Fish ID。

## 3. 按真实卷或章节范围汇总弧光

无卷书不需要创建卷汇总。可按制作所需的章范围汇总，并用独立 ID 保存：

```bash
python tools/audiobook.py summarize-range --project books/my-book/project.json --range-id opening --from-chapter chapter-0001 --to-chapter chapter-0010 --dry-run
python tools/audiobook.py summarize-range --project books/my-book/project.json --range-id opening --from-chapter chapter-0001 --to-chapter chapter-0010 --engine auto
```

范围按目录顺序包含两端，`scope=range`，保存于 `preproduction/ranges/<ID>.json`。成功发布后登记 `preproduction.ranges`，不改章节卷信息。范围允许重叠，既不是原文卷也不是 worker 批次。`--input`、分层汇总和来源校验与卷汇总相同；预演不登记配置。未建立范围分析不阻止无卷 Bible；已经登记的范围必须有效，变更后要重编译 Bible。主 agent 的预算内脉络资料可引用范围弧光，worker 仍只接收局部上下文。

有真实卷的书使用原有命令：

```bash
# 该卷所有章节分析通过后
python tools/audiobook.py summarize-volume --project books/my-book/project.json --volume volume-001 --dry-run
python tools/audiobook.py summarize-volume --project books/my-book/project.json --volume volume-001 --engine auto
```

卷级分析以有序的章节分析为输入，提取卷的起承转合、情绪峰谷、角色转折、关系变化和伏笔闭环，同时保留原文引用。默认每批 8 个分析，分层汇总直到得到卷级结果，可用 `--batch-size` 调整；预演只生成当前第一层提示，结果里 `later_rounds=true` 表示之后还有汇总层。

输出依赖每份章节分析的 SHA。先前章节报告变更后，旧卷级汇总不能继续作为有效上游，必须重汇总。需要人判断的矛盾不能自动抹平，继续作为 `uncertainties`。

也可使用外部模型或人工整理的 **完整 Analysis v1 JSON**，跳过模型调用：

```bash
python tools/audiobook.py analyze --project books/my-book/project.json --chapter volume-001-001 --input incoming/chapter-analysis.json
python tools/audiobook.py summarize-volume --project books/my-book/project.json --volume volume-001 --input incoming/volume-analysis.json
```

完整报告须含版本、项目/范围身份、当前原文来源哈希；卷级报告还须含当前章节报告的 `inputs` 路径及哈希。字段以 [analysis.schema.json](../schemas/analysis.schema.json) 为准，不接受只给摘要而没有来源的材料。

## 4. 编译全书 Bible 草稿

```bash
# 所有配置章节、真实卷和已登记范围分析均完成后执行，不调用模型
python tools/audiobook.py build-bible --project books/my-book/project.json
```

生成：

- `artifacts/preproduction/final_bible.json`：精简的制作设定、角色身份及分析引用，初始状态为 `draft`。v1.1 不再复制完整章节/卷级总结。
- `artifacts/preproduction/FINAL_BIBLE.md`：可读的声音锁、角色身份、问题处置及资料索引。情节起伏、人物弧光、知情边界和原文证据留在独立的章节/卷级分析文件中。
- `artifacts/preproduction/casting-<bible哈希>.json`：待填写的音色锁、身份映射和疑问处置表。

编译器按原始章目录顺序汇集全书人物状态。缺章、缺真实卷或已登记范围过期时拒绝编译。无卷书 `volumes={}`，范围资料独立保存在可选的 `ranges` 引用表。

### 总导演 V2

从回执的 `artifacts.outline` 查看全书节奏，从 `artifacts.director_profiles` 按姓名或伏笔名查找完整证据档案。人物档案按章节和 `as_of_line` 排序，旧版全章状态放在章末。声音基线取出现次数最多的画像文本，同票取最早记录。画像文字的变化会触发复核提示，实际音色由人工确认。试镜卡保留首末状态，优先抽取中间声音或状态发生变化的位置。

若需要模型综合解读，在生成草稿前先预演，再根据额度执行第二条命令。

```bash
python tools/audiobook.py build-bible --project books/my-book/project.json --director-model --dry-run
python tools/audiobook.py build-bible --project books/my-book/project.json --director-model
```

预演写入档案和提示文件，保留当前 Bible。执行时通过 `analysis` 路由发起一次请求，命中有效检查点时复用结果。已有草稿时须显式 `--force` 归档并重建。回执的 `artifacts.interpretation` 包含主题、旁白风格、各阶段的潜台词与表演建议、待核问题。模型看到总纲选取的证据，导演应对照原文核实推断。系统校验阶段顺序和范围。解读引用进入总纲 SHA，重新批准后方可用于正式制作。

原项目根目录的 `FINAL_BIBLE.md` 不会被覆盖。新通用 Bible 的 JSON 是权威文件，Markdown 是派生阅读副本。

## 5. 人工选声、处置问题并确认版本

打开上一步返回的 `artifacts.casting`，填写：

- `reviewer`：复核人。
- `voices`：旁白及所有角色的实际音色 ID、标题与声音描述。音色应经过试听；年龄感或同一人物不同阶段需独立声音角色时，由人明确拆分。
- `aliases`：经确认的身份映射。若合并了两个提取名，删除冗余声部条目并用别名指向保留的规范名。
- `resolutions`：逐项填写提取歧义、身份冲突和发音问题的处置结论。模板中的空白表示尚未处理，不构成批准。

```bash
python tools/audiobook.py approve-bible --project books/my-book/project.json --input 'artifacts/preproduction/casting-<哈希>.json'
```

提交文件绑定当前草稿的完整 `bible_sha256`。缺音色、缺复核人、未处理的问题、悬空或冲突别名、过期来源均会阻断。成功后 Bible 升级为 v1.2，状态为 `approved`；音色与别名写入带 SHA 的索引及逐角色文件，项目与 Bible 引用同一索引，项目绑定这份已确认 Bible 的新 SHA。运行时只读取当前角色的声音锁，详见 [PRODUCTION_QUALITY.md](PRODUCTION_QUALITY.md)。

工具验证引用真实和依赖一致，**不能判断“这条引文足以证明该性格/身份结论”**，也不能证明真实人耳已听过样音。对模型解释、情节覆盖率、音色年龄感和表现力的确认仍属于这一步的人工工作。

## 6. 将 Bible 交给下游，而不是只存一份文档

`init` 和 `index-sources` 默认开启 `preproduction.required=true`：

- `generate/import-plan` 在启动前检查已确认 Bible，未完成时不调用编剧模型。
- 编剧按原文窗口筛选相关人物、规则和已经成立的状态，不注入整章总结或后续章节分析；补充资料有明确预算，详见 [CONTEXT.md](CONTEXT.md)。
- Plan v1 记录 `bible_sha256`；渲染与校验核对同一版本。
- 任意章节原文、上游报告或角色/规则配置变化，都会使旧 Bible 失效。应重做受影响章节分析、对应卷汇总，重新编译并确认 Bible，然后按新版本返工。

`preproduction.required=false` 仅用于已有人工 Bible 的旧项目及后半程示例，保留兼容入口，不代表工具已经替它完成前置分析。正式制作使用默认完整流程；小范围测试显式使用 `set-workflow --mode test`。

当前前置支持直连/CLI 模型抽取和外部 Analysis v1 导入，不自动下载音色、克隆声音或调用付费 TTS 试听，也尚未提供分析分块的断点缓存。
