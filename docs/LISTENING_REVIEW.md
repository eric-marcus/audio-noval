# 听审复核与交接

## 2026-12-27 实验项目检查点

实验项目目录为 `books/s3-control-lab/`。第三轮公开材料见[对照音频与听审归档](../examples/listening/round3/README.md)。

| 轮次 | 协议前缀 | 缓存和 PCM | 审核状态 |
|---|---|---|---|
| 控制项 | 96feadb28461 | 100 条，100 个不同 PCM | 96 票。指令 61，原声 3，相当 30，无法判断 2 |
| 语气词 | 59bfdd065860 | 12 条，12 个不同 PCM，其中 4 条与首轮缓存键和 PCM 均相同 | 8 票均选改写，2 条待复核 |
| 四版本 | 1056ca271275 | 48 条，48 个不同 PCM，总时长 95.153 秒 | 已导入 48 票及 6 对复听，8 条录音仍待复核 |

`artifacts/benchmark/listening-checkpoint.json` 记录分支、提交、三份协议、重合录音、原票 SHA、异议和项目成本。第二轮票 `1afa21…` 需回听“呃”前是否多读“哦”，票 `8226db…` 需区分对“嗯”的偏好和自然度。保留原票，单独记录导演处置。项目累计 108 次合成，440 次缓存事件，待核 0，108 次金额未知。实际人工分钟未上报。

第三轮完整协议为 `1056ca2712755fff56be0fff916600d76a752ef23380a3229440f58deacc2be6`，模型限定 `s3-pro-free`，本次上限 48 条。见[第三轮试听与原票回收](FACTORIAL_REVIEW.md)。换版本、声音或请求预算均需重新预演。已导入 48 票并保留原始记录，逐句结论、六对定点复听和五个局部候选见[第三轮听审结果](ROUND3_RESULTS.md)。当前累计 156 次实验合成金额未知，待核为 0。

## 能力库

`python tools/audiobook.py control-library --project "$project" --speaker narrator` 返回当前条件、证据、决定、可用项及本地索引 SHA。保留原项目旧条件下的历史判断。实测可用 fast、soft、warn、urgent，暂缓 slow、recover、long-break。单句表演指令、语气词、四版本及完整场景独立记账。

1. 跨书前从供应商资料核实模型和具体音色修订号，填写项目的 `benchmark_versions.model` 和 `benchmark_versions.voices[实际音色ID]`。旧数据先保存 inspect 返回的 `metrics.index`，再修改配置。实验项目目前未核实版本，未做真实迁移。版本化协议和录音缓存会使用新键。
2. 迁移用 `--action migrate --input "$index" --approved-sha256 "$sha" --reviewer "$name" --note "$verification"`。核对原协议、缓存回执、实际录音、原票和评分，逐项比较旧状态与迁移后状态，差异会停止发布。旧档保留。只在版本核实意见足以覆盖历史录音时使用。
3. 获准分享后，来源项目用 `--action export --reviewer "$name"` 在本机生成摘要包。只含本地试验的协议和评审摘要、音频及 PCM 哈希、胜场和暂缓信息、来源与授权人。不会复制录音、自由备注、原票或其他书的导入包。目标项目按授权取得文件后用 `--action import --input "$packet" --approved-sha256 "$packet_sha" --reviewer "$name"`。必须从可信来源独立核对文件 SHA，哈希不证明签署者身份。项目内显式导入，重复导入不增加证据或合成。目标项目保留独立的禁用和解禁决定。
4. 同一控制的多批评审按协议、原票和录音去重。暂缓优先，正反相冲时保留待核。用 `--action disable` 或 `--action release` 加 `--control "$cue" --approved-sha256 "$basis" --reviewer "$name" --note "$reason"`，basis 取自 `metrics.controls[控制项].basis`。解除只覆盖当次已审证据，必须有正向试验。仅实验性指令仍不进编剧清单。未知音色无允许项。

## 同章盲评

先完成[选声](CASTING.md)和导演审稿。历史基线注明原始版本和形成过程，缺少现行批准时先补审。正式对照使用同一章全文，必须包含两名以上对白角色，三处重点窗口按原文行号从 1 起算。保存项目相对路径的 `pair.json`，路径和行号按实际材料替换。

```json
{
  "mode": "chapter",
  "max_redos": 2,
  "windows": {"setup": [1, 3], "dialogue": [4, 9], "reveal": [10, 12]},
  "baseline": {"origin": "历史剧本的可追溯来源", "run_dir": "artifacts/chapter-001/renders/old", "rework": []},
  "candidate": {"origin": "新版导演审稿来源", "run_dir": "artifacts/chapter-001/renders/new", "rework": []}
}
```

```bash
python tools/audiobook.py chapter-comparison --project "$project" --chapter "$chapter" --input pair.json --dry-run
python tools/audiobook.py chapter-comparison --project "$project" --chapter "$chapter" --input pair.json --asr-command "$asr_json"
python tools/audiobook.py chapter-comparison --project "$project" --chapter "$chapter" --input pair.json --review ballot.json
python tools/audiobook.py cost-report --project "$project"
```

- 各侧 `rework` 每次填写 `run_id` 和 `note`，使用同一个重录上限。须人工核对历史返工记录，命令检查提交的次数和位置。预演缺成品的一侧可省略 `run_dir`，按该侧当前已批剧本调用渲染预演。两边都未制作时请分别提供各自项目配置。中文估时按每分钟 240 字，其他语言暂按每分钟 150 词估算。已有成品按两版总时长给出最少净听时间。
- 可在一侧用 `project` 指向本书目录下独立样本的项目配置，该侧的渲染路径相对其项目，须同章 ID 和完全相同的原文。换音色另用 `mode=voice`，取同稿同分段、每版不超过 15 秒的独立短片项目。技术样本只可作短片选声对照。正式两版核对导演批准、原文顺序覆盖、版本、音色与混音配置。覆盖检查仅忽略空白和排版引号，语气词用 original 回查。当前需完整朗读，未接入删节例外。
- 采用[本地 ASR 命令](MACHINE_QUALITY.md)的 JSON 参数数组。全章声学和转写均通过才发布盲听材料。失败时查看两份 QC 报告，返工后再提交。此入口不调用云端评委，不批准全章模型听审。
- 只向本地评审展示 `blind/`，按 01、02 顺序完整听，核对原文与八维量表。另存 template.json 为 ballot.json。每侧填实听秒数、听审范围、每维 pass 或 fail、意见和起止秒，问题用匿名 run 编号。observations 在 reveal、continuity、naturalness、fatigue 各填起止秒、具体依据和是否有问题。最终给出 approved 或 needs_changes，填写具名导演、偏好 01、02、tie 或 uncertain 及理由。映射及报告在 `private/`，保留在本机。
- 复核报告记录两版 SHA、重复原录音、返工、缓存、人工分钟和项目累计账本。累计费用不等于单章增量，缺价不补零。两版合格且各有独立录音、新版明确获选、反转、声音连续性、自然度和听觉疲劳四项均无问题时才建议扩大试制。其余按阻断、退步或证据不足处理。报告只适用于本次样本，不自动晋升或交付。
