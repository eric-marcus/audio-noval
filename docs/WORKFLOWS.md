# 原文结构与制作目标

长篇正式制作参见 [V5.1 逐章审核](DIRECTOR_RECONCILE.md)。可从指定章节启用，预分析可并行，接纳必须按序。

[场景表演与返工](PERFORMANCE_PRODUCTION.md)说明新剧本的意图审批、合成边界、可选试录、盲听观察和逐场验收。

书可以有卷，也可以只有章节。章节列表规定叙事顺序；`volume_id/volume_title` 只表达原书实际的卷。章节范围分析与批量任务是制作资料，不向原文添加卷名或改章号。

| 模式 | 必需材料 | 允许结果 |
|---|---|---|
| 技术测试 | 真实原文、明确一至两章范围、可用音色、实际 API 权限 | 带 test 标记的剧本和音频、技术验证与问题记录 |
| 正式制作 | 完整项目范围的证据分析、真实卷分析、登记过的范围分析、[导演审定总纲](PREPRODUCTION.md#总导演-v3)、确认 Bible 与声音锁、风格试制和剧本审批 | 受版本与听审约束的候选、批准快照和正式交付 |

## 接入完整 TXT

```bash
python tools/audiobook.py init books/example --id example --title '书名' --language zh
# 将完整 UTF-8 原文放在项目内的 full.txt，保持原始字节
python tools/audiobook.py split-source --project books/example/project.json --input full.txt
python tools/audiobook.py split-source --project books/example/project.json --input full.txt --apply
```

预演不写章节文件或改项目配置，只保存标准命令回执。默认章标题识别独立整行的「第…章/回」，支持中文与阿拉伯数字；不匹配卷感言。可用 `--chapter-pattern` 指定其他整行规则。命名组 `number` 可检查相同写法的重复章号；全为阿拉伯数字时还检查顺序和间隙。中文数字的语义顺序、不同写法的等值关系尚不解析，须核查。没有 `number` 组时章号检查不可用。

重复章号会拒绝，常见于目录与正文重复或章号重置；应先检查结构并改进规则。号段缺失在预演中报告，应用时必须核查后显式 `--allow-number-gaps`。该开关不允许重复或倒序。

应用生成 `sources/chapters/chapter-0001.txt` 等文件，以及 `source-map.json`：原文 SHA、每段的原文件字节区间 `[start_byte,end_byte)`、原文行区间与 SHA。保留 BOM、CRLF、末尾无换行及正文原句；从实际输出文件按顺序拼回验证原始字节。原文不修改，已有目标目录不覆盖，旧配置进入 history。失败时项目配置保持原版；已写出的目标目录须检查后换新目录重试，不静默删除。

首章前的内容独立保存；作者感言或番外落在章区间内时保持原样。索引保证无损，不声称识别了每一段是否该朗读。拆章后先检查首尾和可疑边界，再进入编辑。

## 首章测试

使用 [audiobook-test](../skills/audiobook-test/SKILL.md)。选声记录遵循 [test-casting.schema.json](../schemas/test-casting.schema.json)，记录实际查询方式与推荐依据，无审核人字段。

```bash
python tools/audiobook.py set-workflow --project books/example/project.json --mode test --from-chapter chapter-0001 --to-chapter chapter-0001 --input casting.json
python tools/audiobook.py generate --project books/example/project.json --chapter chapter-0001 --dry-run
# 用现有模型生成，或将本章编辑 JSON 交 import-plan；不必先分析全部章节
python tools/audiobook.py import-plan --project books/example/project.json --chapter chapter-0001 --input chapter-plan.json
python tools/audiobook.py validate --project books/example/project.json --chapter chapter-0001
python tools/audiobook.py render --project books/example/project.json --chapter chapter-0001 --dry-run
python tools/audiobook.py render --project books/example/project.json --chapter chapter-0001 --approved-sha256 '<实际plan SHA>'
```

`--input` 路径相对于配置目录。已有可用音色可省略选声导入；新项目必须实际选声，`null` ID 不能渲染。可先 `analyze` 本章，让有限上下文使用已校验的本章证据；这不要求创建全书 Bible。默认输入预算仍生效。

test 模式锁定 `s3-pro-free`，限制章节范围；剧本和 `run.json` 记录范围及选声来源哈希。选声记录被改或与当前声音配置不一致时拒绝；范围外命令、付费模型、正式批准和交付均阻断。测试与正式制作共用合成请求、缓存、补丁和 FFmpeg 路径。凭据缺失或免费模型失败是实际阻塞，不应伪造成功或切模型。

试音前可用已分析的章节生成[试镜计划与同场选声表](CASTING.md)。测试音频可用 [machine-qc](MACHINE_QUALITY.md) 检查，默认不发送音频给 Gemini。

## 转入正式制作

```bash
python tools/audiobook.py set-workflow --project books/example/project.json --mode production
```

该操作恢复 `preproduction.required=true`，保留测试材料和缓存供参考，不自动批准或迁移测试剧本。无卷书完成当前项目章节的证据分析即可编译 Bible；范围汇总可选，真实卷才必须汇总。范围命令见 [PREPRODUCTION.md](PREPRODUCTION.md)。正式新稿须绑定已批准 Bible；仍带 test 标记的旧稿拒绝校验。重新编辑时先对照原测试稿，复核后按正式入口导入，尽量复用有效素材。

正式制作按 [audiobook-production](../skills/audiobook-production/SKILL.md) 做风格试制、批量编剧、听审与版本晋升。技术可播放与艺术验收是不同结果；不要为让某个阶段显示通过而补造 Bible、worker、审核记录或选声数据。

正式流程在生产编排之外保留两项独立审查：[编剧编辑复核](../skills/audiobook-script-generic/SKILL.md) 对照原文、角色归属和声音提示，确认精确 plan SHA；[渲染与音频审查](../skills/audiobook-render-generic/SKILL.md) 检查技术产物并组织真实试听、A/B 和晋升。前一阶段通过不代表后一阶段通过，TTS 成功也不代表声音验收。


## 转折场景试制与复核

使用同一段原文做局部试制时，在剧本中登记铺垫、转折和回应的段号。两版固定发话归属、声音、分段与混音设置。普通读法的对照版可记录编辑例外，导演版在转折段记录可编译的段级指令。预演阶段核对实际请求、转折锚点和剧本 SHA，技术通过后才合成。人耳是否听出符合情节的转折，交给匿名试听判断。

章节艺术复核按成品时间轴定位完整的转折范围，仍受已有预算、审批和本地检查约束。必要的前后文装不下时，保留证据不足的回执，并交人工对照完整短场。仅听到转折句的结果可以用于该句的表演判断。
