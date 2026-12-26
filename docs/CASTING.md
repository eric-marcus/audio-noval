# 选声与盲听试演

从已完成 `analyze` 的章节提取角色名、别名、声音画像和原文依据。为每个角色使用同一组短试演词比较候选声音。合选时同时考虑表演表现、声音辨识度和有原文支持的同场组合。

## 准备候选音色

`casting-catalog --project books/my-book/project.json` 可只读查询书籍语言对应的 Fish 公共音色，返回项目内的 `catalog` 和 `evidence` 路径。该命令使用 `FISH_API_KEY`，不合成试音。也可以保存已有的 Fish 音色推荐结果或授权音色名单。API 结果中的记录使用 `_id`，MCP 推荐结果可使用 `_id`、`id` 或 `voice_id`。自备音色使用 `user-supplied`，证据文件同样须包含实际音色 ID。每项证据填写项目相对路径和文件 SHA-256。候选库校验会核对该 ID，并拒绝返回状态明确为未训练的音色。

候选库的 `method` 为 `api-recommended`、`mcp-recommended` 或 `user-supplied`。`note` 说明来源和挑选依据。`voices` 中每条有 `id`、`title`、`description` 和 `evidence`。可选的 `roles` 按分析中的角色名设置有序的 `candidates` 和试演词。未设置时以角色画像和音色描述的关键词重合度排序，并保留能让各角色使用不同 ID 的组合。`--max-candidates` 限制每个角色进入试演的候选数，默认和上限均为 3。跨计划沿用项目中已试过的候选名额。试演词建议控制在 10 至 15 秒。超过 15 秒自动截取前 15 秒，保留原件并重新绑定片段 SHA。较短的音频按实际长度计。截断导致必听台词缺失时停止评分，缩短试演词后重新制作，禁止补造时间证据。

试演词由中性情绪和至少一种不同的表达组成。英语和中文有短通用试演词。使用真实书稿台词时在该项添加 `source`，提供 `chapter_id`、`start_line`、`end_line` 和 `quote`，待读文本须在引文内。其他语言需为每个角色提供本地化试演词。`emotion` 支持 `neutral`、`tender`、`hesitant`、`tense`、`urgent`。

系统根据角色证据与情节节拍原文范围的重叠推定同场风险。确知的交锋、对话或场景可写入 `co_scenes`，每项提供 `roles` 和 `source`。角色的分析证据须与该范围相交。候选库及证据结构见契约。[casting-catalog.schema.json](../schemas/casting-catalog.schema.json)

## 预演与试听

先用 `casting-plan` 冻结范围和候选，正式项目显式传入起止章节。技术测试模式可省略章节参数，沿用已设置的范围。后续参数中的产物路径取自上一条命令返回结果的 `artifacts` 字段，均相对于项目目录。

```bash
project=books/my-book/project.json
python tools/audiobook.py casting-plan --project "$project" \
  --input candidate-catalog.json --from-chapter chapter-001 --to-chapter chapter-002
python tools/audiobook.py casting-audition --project "$project" --plan "$casting_plan"
python tools/audiobook.py casting-audition --project "$project" --plan "$casting_plan" \
  --execute --max-requests 12
```

预演报告缓存命中、待合成数和本轮请求预算。确认后 `--execute` 才使用 Fish `s3-pro-free` 生成 WAV，每个候选的一组试演词合在一次请求中。同一模型、语言、编译文本、音色和请求参数复用同一缓存。遇到配额、限流或请求预算时写入当前 `auditions` 清单和剩余数，之后用相同计划续跑。全部试演完成后才能评分。

## 盲听评分与选声

```bash
python tools/audiobook.py casting-score --project "$project" --auditions "$auditions"
python tools/audiobook.py casting-score --project "$project" --auditions "$auditions" \
  --input completed-blind-scores.json
python tools/audiobook.py casting-select --project "$project" \
  --auditions "$auditions" --scores "$scores"
```

`casting-score` 默认生成空白评分表和盲听指南。评审根据盲听编号、角色画像、人物在场景里的状态和关系，以及实际 WAV 评分。每个候选评价角色贴合度、情绪范围、清晰度和跨情绪的身份稳定性，每条试演词须有音频范围和听感。需要区分的同场候选组合均须评分，并写出能听到的差异。评分绑定整份试听清单的 SHA-256，清单同时绑定各 WAV 文件。评分输入结构见契约。[casting-scores.schema.json](../schemas/casting-scores.schema.json)

经授权可用 `casting-score --astra --max-audio-seconds 60` 进行一次有音频输入的 Astra 评审。此操作发送本轮实际试听 WAV 和试演信息，可能产生费用。累计秒数和预估输出预算在请求前校验，候选的服务商 ID 和推荐排序不进入提示。使用 `ASTRA_API_KEY` 或配置允许的 `OPENAI_API_KEY`。已完成的相同评审复用结果。配额或限流时保留已有试听及本次状态，后续可重试或导入评审评分。

`casting-select` 选择整体评分最高的可行组合。所有角色使用不同 ID 和试听音频，同场辨识度须至少为 3，各角色的清晰度须至少为 3。选择结果记录了音色证据、试演 WAV、评分和组合依据。覆盖最多两章时，结果还生成兼容 `set-workflow --mode test --input "$test_casting"` 的选声文件，应按推荐记录里的章节范围导入。正式制作仍走人工选声及 Bible 确认。[正式制作前置](PREPRODUCTION.md)
