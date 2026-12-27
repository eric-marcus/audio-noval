---
name: audiobook-intake
description: 通用小说原文接入：完整 UTF-8 TXT 无损拆章，或索引现成章节目录；支持没有卷的书，检查目录歧义并选择测试或正式工作流。
---

# 原文接入

先确认用户要测试首章还是正式制作，以及输入是完整 TXT 还是现成章节文件。用户已经说明的目标直接采用。新书使用独立 `project.json`，不读取旧书 Bible、角色表或旧书专用 skills。

## 完整 TXT

1. 使用 `python tools/audiobook.py init <项目目录> --id <项目ID> --title '<书名>' --language zh` 建立项目。原始 TXT 放在该项目目录内，保持原始字节；已有项目不要重复初始化。
2. 执行 `python tools/audiobook.py split-source --project <项目目录>/project.json --input '<相对原文路径>'`。默认只预演，不调用模型、不写章节文件；检查章节数、首尾标题、章号间隙及重复标题错误。默认规则匹配独立整行的「第…章/回」，不从完卷感言或正文台词推断卷。
3. 需要不同格式时，查看少量标题及边界窗口，再使用锚定的 `--chapter-pattern`。可提供命名组 `(?P<number>...)` 检查章号。目录与正文重复、章号重置或无明确标题时停在接入阶段，先确定可复用的识别规则；不写书籍专用切分脚本，不让模型重写全文。阿拉伯章号可检查顺序及间隙，中文数字目前只检查相同写法重复，须人工核查顺序。
4. 检查通过后加 `--apply`。发现间隙必须先查原文；只有已核实允许缺号才加 `--allow-number-gaps`。目标目录默认 `sources/chapters`，已有目录拒绝覆盖。
5. 核对 `source-map.json`：原文 SHA、逐片段字节区间、行区间与 SHA；工具从实际拆分文件拼回并验证与原文逐字节一致。卷字段留空。按 span_id、number、production_index 和 chapter_id 对照来源与生产目录。独立识别的作者说明及卷末标记只归档，番外和缺标题章保留生产，章内夹注仍须人工核定。核查预演 source_counts 和 source_exceptions，不以编号连续代替完整性验证。

遇到无编号说明、书末标记或误识别，用项目内的 `--source-overrides boundaries.json` 预演并在 apply 时传入同一文件。格式如 `{"sha256":"原文文件 SHA256","lines":{"12":"author_note","20":"extra","32":"closure"},"expected_counts":{"extra":1}}`。键为从 1 开始的原文行号，另支持 chapter 和 body（取消该行边界）。可选 expected_counts 单独核对 chapter、extra、author_note、closure 数量。卷末后有未分类正文时须先补边界。拆章可能改变生产 ID，已有项目请先对照旧映射，勿沿用旧审批。

## 现成章节目录

`python tools/audiobook.py index-sources --project <项目目录>/project.json --source-dir <相对目录> --force`

目录直接放章节 TXT 时为无卷结构；明确的卷子目录才生成 `volume_id/volume_title`。按数字自然排序，章节列表就是叙事顺序。不要把单层目录名当作小说卷名。不要把完整 TXT、前言文件和拆分章节混放进待扫描目录。

## 交接

- 测试：转到 [audiobook-test](../audiobook-test/SKILL.md)，只指定首章或最多两章。
- 正式制作：转到 [audiobook-production](../audiobook-production/SKILL.md)。只有真实卷才用卷汇总；可选章节范围汇总不改变原书结构。

汇报原文 SHA、章数、有无真实卷、边界风险和下一步范围。接入阶段不创建假分析、假 Bible、批准表或试听验收记录。通用命令不足时改进工具及回归测试，避免增加一次性适配层。
