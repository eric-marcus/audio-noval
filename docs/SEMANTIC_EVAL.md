# 对话归属离线评测 v1

使用标准库，从仓库根目录运行。工具只读取已整理的 JSON，向 stdout 写一份报告。不会访问模型、批准生产任务或改动账本。自带的十条数据是计分器验算材料，不能作为任何模型的成绩。

```bash
d=tests/fixtures/semantic
python tools/semantic_eval.py --gold "$d/gold.json" --baseline "$d/baseline.json" --candidate "$d/candidate.json"
```

省略 --candidate 可以单独评估一版。需要保存报告时重定向到本书私有目录，使用新文件名，切勿覆盖输入。原文、真实金标、模型答案、角色映射和报告都留在 books/ 下。书和目标使用匿名 ID，genre 使用分类代码，报告会原样展示这些元数据。不要把金标传入模型。

## 输入约定

三个文件各是一个 UTF-8 JSON 数组。每个目标全局唯一，固定到同一版原文的同一处判断。生成输入前由评测者对齐位置、角色 ID、提示可见范围和版本，保存私有对照表。计分器按 id 对齐，不读取原文章节和生产审核包。

金标中的一条记录可以写成

```json
[{"id":"demo-01","book":"b1","genre":"fiction","sample":"challenge","split":"development",
  "gold":{"speaker":{"state":"known","sets":[["a"]]},"mode":"dialogue",
          "listener":{"state":"known","sets":[["b","c"],["team1"]]}}}]
```

- split 取 regression、development 或 holdout。sample 取 random 或 challenge。单次输入禁止同书同时在封存和其他分区，跨批次和改写去重由数据管理员负责。
- gold 至少标 speaker、listener、mode 之一。只考核已标字段。实体状态 known 的 sets 表示多个可接受集合，命中任一完整集合即正确，不计顺序。禁用空集合和重复成员。
- 无依据时用 {"state":"unknown"}。无外部受话人等不适用情形用 {"state":"not_applicable"}。mode 取 dialogue、inner、reported、narration、unknown。无法裁决的金标字段直接写字符串 "disputed"，不计入语义分母，仍检查是否交出合法答案。
- 不能按模型的最终答案反推金标。生产角色的 group、self、代词或版式缺省需在人工对齐时解释清楚。缺少合法答案时留空对应字段，不自动填未知。

基线和候选各自独立，下面是一份答案

```json
[{"id":"demo-01",
  "first":{"speaker":{"state":"known","ids":["a"]},"mode":"dialogue","listener":{"state":"unknown"}},
  "review":{"speaker":"accept","listener":"reject"},
  "final":{"speaker":{"state":"known","ids":["a"]},"mode":"dialogue","listener":{"state":"known","ids":["c","b"]}}}]
```

first 和 final 只填写实际首答和终稿。缺整行、缺阶段或缺字段均计 missing。格式非法的单字段计 invalid。系统超时在私有日志记原因，评分时按缺答。未观测阶段的准确率没有模型解释力，请连同覆盖率一起读。review 仅记录对首答该字段的明确决定 accept 或 reject，普通提示不算拒绝。未审核就省略。重复键、重复目标、外来目标、未知阶段字段或非法金标直接退出并报错。

## 读报告

- groups 始终分开 split、sample、field。dimension 为 all、book、genre。各维度是同一批数据的不同视图，不能相加。macro 按有可裁决目标的书等权计算字段正确率。
- n 和 d 是分子和分母，rate 在分母为零时为 null。accuracy 用全部已裁决目标作分母，缺答和非法答案均未成功。valid 为字段有效率。coverage 按整条目标计算所有已标字段都有效的比例。
- unsupported 是金标未知却明确指认的比例，abstained 是已知却回答未知的比例。mode 中对应确定或未知模式。counts 区分其他状态错误、实体错误和模式错误。
- detected 是已审核且有效的错误首答中被驳回的比例，false_block 是同范围正确首答中被驳回的比例。结合 review_coverage 读。这里只检查驳回与金标是否一致，不能验证审核理由、引文或因果。
- revision 比较同一版本的首答与终稿。paired 比较两个版本同阶段的结果。fixed 为错转对，regressed 为对转错，net 为两者之差除以有效配对数。任一侧缺答或非法计 unpaired。先检查全分母准确率，再看配对变化。cases 按 id 和字段定位具体变化，不输出实体名单。
- 样例的基线首答正确率 6/10，过度未知 1/6，无依据指认 1/4，完成 9/10。候选首答全填未知，正确率 4/10，过度未知 6/6。配对改善 1、退步 4、缺配 1。候选终稿是刻意构造的全对答案，仅供校验。

## 从私有章节快照提取答案

使用 tools/semantic_export.py，每次只处理一本书的一章及一个版本。将以下清单放在该书私有目录，文件路径相对清单。示例中摘要是占位符，须从对应原件取得文件字节的 SHA-256（可用 sha256sum）。原始输入的 source_key 应来自对应历史任务。不同版本即使原文一致也可能有不同的任务键。

```json
{
  "project": "my-book",
  "chapter": "chapter-001",
  "source": "original.txt",
  "source_sha256": "原文摘要",
  "stages": {
    "first": {"path": "draft.json", "sha256": "草稿摘要", "source_key": "原任务键"},
    "final": {"path": "analysis.json", "sha256": "终稿摘要"}
  },
  "targets": [
    {"id":"b1c1t01","line":12,"aliases":{"阿宁":"r1","小夏":"r2"}},
    {"id":"b1c1t02","line":14,"start":2,"end":6,"aliases":{"阿宁":"r1"}},
    {"id":"b1c1t03","line":19,"aliases":{"小夏":"r2"},"groups":{"first":["r3","r4"]}}
  ]
}
```

```bash
d=books/my-book/private-eval
python tools/semantic_export.py "$d/manifest.json" > "$d/predictions.json" 2> "$d/diagnostics.json"
python tools/semantic_eval.py --gold "$d/gold.json" --baseline "$d/predictions.json"
```

只在导出退出码为零后计分。对比两个版本时使用相同目标、原文和局部实体编号，分开导出到不同文件，第二份传给 --candidate。跨章合并数组前保证 ID 全局唯一。生产原件与角色映射不可公开。

- first 支持带 body 和 source_key 的原始草稿或带 source 元数据的 source 阶段包。原始草稿没有书章引用，必须先人工核对原任务来源。工具核对清单摘要和任务键，无法单凭键证明历史归属。不要把最后一次修订稿标成首次模型回答。
- final 仅接受章节分析结构，检查书、章、原文摘要和 semantic_review 引用格式。此处不解析引用文件，不认证批准仍然有效。review 阶段包不能充当终稿。没有观测到的阶段从 stages 中删除。一次只能把两份草稿当两版的同阶段快照比较，不能据此推断审核收益。
- 从原文首行起按 1 编号。未写起止位置时选唯一的 scene.roles 提示，表示该行的角色判断。目标为 beat.spans 时明确指定从零开始的 Unicode 字符区间，左闭右开。混合行的整体提示不等于逐段发话人。片段不借用整行听话人。多条或无匹配均不选，按缺答处理。
- aliases 只用当时可见的称谓，映射到匿名 ID。未知身份须显式 unknown。没有映射的名字保留缺答。listener_status 的 confirmed 使用 to，unknown 保留未知，none 和 self 在“外部听话人”维度均为不适用。group 只可根据当时预测明确的成员提供逐阶段 groups，禁止用金标补齐。若只能确认是群体而不能确定成员，报告 group_unmapped，不能视作模型答错具体人物。
- stderr 按阶段统计未对齐、歧义、冲突和映射缺失。先排查转换损耗，再解读准确率。没有 mode 或 listener_status 的旧记录不会自动填成对白或未知。角色提示的证据是否充分需独立复核。章节批准和整行审核不能自动生成逐字段 accept 或 reject。
