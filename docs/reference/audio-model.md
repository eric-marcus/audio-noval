# Fish Audio S3 Pro 配音偏好与使用指南

> 整理自 Fish Audio 官方文档（2026-12 版）：S3 Pro 模型卡、Emotion Control、Emotion & Expression 最佳实践、Text to Speech 特性页、Pricing & Rate Limits、Drama 3 多说话人示例、中文音素控制。
> 来源见文末。所有标签名、参数名均为官方原文，未经意译。
> 通用项目以 `project.json`、对应 Bible 和 generic skills 为准。S3 Pro Free 专项编译说明见下文。

---

## 一、模型概览

| 项目 | 值 |
|---|---|
| Model ID | `s3-pro`，通过 `model` 请求头传递 |
| 免费版 ID | `s3-pro-free`（同一模型，$0，受 fair-use 限制） |
| 端点 | `POST /v1/tts`、带时间戳的路由、TTS WebSocket |
| 语言 | 68 种，分四个层级 |
| 控制方式 | `[方括号]` 自然语言指令、成对作用域标签、多说话人对话 |
| 音色来源 | Voice Library 任意音色、自建音色模型、即时克隆 |
| 文本规范化 | 默认开启，上下文感知，覆盖 11 种语言并持续增加 |
| 价格 | `s3-pro` $15.00 / 百万 UTF-8 字节；`s3-pro-free` $0 |

### 免费档 `s3-pro-free` 的边界

- 与 `s3-pro` 是同一个模型，走同样的端点，只是把 `model` 换成 `s3-pro-free`。
- 受 fair-use 限制；不具备 TTFA、DPA、ZDR 等企业级保障。
- 项目使用 `latency: "balanced"`，该配置在免费服务上会实际按 balanced 处理。低延迟档在 free API 的可用性与产品口径可能调整，运行配置固定使用 balanced，不依赖低延迟档。
- 官方定位是测试、原型、开发。生产环境建议换 `s3-pro`。

### 榜单表现（截至 2026 年 12 月）

- Artificial Analysis Speech Arena：并列第一
- Artificial Analysis Pronunciation Robustness：第一（专测上下文相关读音、简写、编号、邮箱、专名）
- Cekura TTS benchmark：100% 准确率
- 首帧延迟：`latency: "low"` 约 40 ms，默认 `balanced` 约 60 ms（服务端，不含网络）

---

## 二、控制语法

S3 Pro 有三套控制手段，可以混用。

### 1. 方括号指令（bracket directions）

把指令放在方括号里，位置就是它生效的位置。**不限于固定标签集**，用自然语言描述即可。

```
[whispers sweetly] Don't tell anyone. [laughing nervously] I mean it.
```

自由描述示例：

```
[voice breaking, close to panic] It is going to <emphasis>blow</emphasis>.
[slow, dangerously quiet] Define "not great."
[low, gravelly, tired but in control] Status report.
```

### 2. 成对作用域标签（scoped tags）

只改变被包裹词语的演绎方式。**完整支持集合**（官方模型卡原文）：

```
<whisper>  <emphasis>  <soft>  <fast>  <slow>  <stress>  <forceful>
```

用法：

```
I'm fine. Really. <whisper>Go on without me.</whisper>
```

### 3. 多说话人对话（multi-speaker dialogue）

一次请求生成整场对话。`reference_id` 传一个音色 ID 数组，每轮对话用说话人标签开头：`<|speaker:0|>` 对应第一个音色，`<|speaker:1|>` 第二个，以此类推。

多个说话人时，按音色数组下标使用说话人标签。请求中应使用有权使用的音色。

S3 Pro 的模型卡明确写了它支持多说话人对话，但官方示例挂在 Drama 3 页上。若要保守起见，逐说话人分次合成再拼接（本项目 `fish_audiobook.py` 就是这么做的）稳定性更高。

---

## 三、情绪标签总表

### 使用规则

- **情绪类标签放在句首**效果最好；语气类与音效类标签可以放在任意位置。
- 每句建议只用**一个**情绪；组合使用最多 3 个。
- 支持强度修饰，写成描述即可：`[slightly sad]`、`[very excited]`、`[extremely angry]`。
- 标签不占 token 上限，也不增加延迟。
- 不要加引号，不要用圆括号（圆括号是 S1 的旧语法，API **不会**自动转换）。

### Basic Emotions（24）

```
[happy] [sad] [angry] [excited] [calm] [nervous] [confident] [surprised]
[satisfied] [delighted] [scared] [worried] [upset] [frustrated] [depressed]
[empathetic] [embarrassed] [disgusted] [moved] [proud] [relaxed] [grateful]
[curious] [sarcastic]
```

### Advanced Emotions（25）

```
[disdainful] [unhappy] [anxious] [hysterical] [indifferent] [uncertain]
[doubtful] [confused] [disappointed] [regretful] [guilty] [ashamed] [jealous]
[envious] [hopeful] [optimistic] [pessimistic] [nostalgic] [lonely] [bored]
[contemptuous] [sympathetic] [compassionate] [determined] [resigned]
```

### Tone Markers（6）

```
[in a hurry tone] [shouting] [screaming] [whispering] [soft tone] [emphasis]
```

### Audio Effects（11）

```
[laughing] [chuckling] [sobbing] [crying loudly] [sighing] [groaning]
[panting] [gasping] [yawning] [snoring] [clear throat]
```

### Special Effects（5）

```
[audience laughing] [background laughter] [crowd laughing] [break] [long-break]
```

### 强度阶梯（温和 → 中等 → 强烈）

| 维度 | 阶梯 |
|---|---|
| 正面 | satisfied → happy → delighted |
| 负面 | disappointed → sad → depressed |
| 愤怒 | frustrated → angry → furious |
| 恐惧 | nervous → scared → terrified |
| 兴趣 | interested → excited → ecstatic |

注意 `furious`、`terrified`、`ecstatic`、`interested` 只出现在这张强度表里，不在上面的标签清单中——它们属于自由描述，不是固定标签。

---

## 四、中文专项

### 文本规范化

`normalize` 默认开启，中文属于 Tier 1（原生级）语言，日期、时间、数字、货币、单位、电话、URL、缩写、符号都会按上下文读。

- `[方括号]` 指令、`<|speaker:0|>` 说话人标签、音素标记**保持原样**，不会被规范化。
- `<whisper>` 这类作用域标签本身保留，但标签之间的文字照常规范化。
- 地区标签可用：`zh-TW` 按其基础语言中文处理。
- 关闭方式：`normalize: false`。

### 多音字与专名：音素控制

中文音素用**带声调的拼音**（tone3 pinyin），一个音节一对标签：

```
我是一个<|phoneme_start|>gong1<|phoneme_end|><|phoneme_start|>cheng2<|phoneme_end|><|phoneme_start|>shi1<|phoneme_end|>。
```

要点：

- 每个汉字/音节一个标签对。
- 拼音小写，声调数字写在末尾：`1` 阴平、`2` 阳平、`3` 上声、`4` 去声、`5` 轻声。
- 标点、括号、空格留在标签**外面**。
- 可以只标注有歧义的那个字：

```
请把这个字读作<|phoneme_start|>hang2<|phoneme_end|>。
```

多音字示例（官方原文）：

| 词 | 音素写法 |
|---|---|
| 重庆 | `chong2` `qing4` |
| 重要 | `zhong4` `yao4` |
| 银行 | `yin2` `hang2` |
| 行走 | `xing2` `zou3` |
| 音乐 | `yin1` `yue4` |
| 快乐 | `kuai4` `le4` |

只对已确认读音的项目词条启用音素覆盖。

---

## 五、生成参数

### 采样参数在 S3 Pro 上无效

`temperature`、`top_p`、`repetition_penalty` 会被接受和校验，但**不改变音频**。分块也由服务端自动管理。

这意味着：不要试图靠调参改善音质或稳定性，应该改文本、改标签、改音色。

### 延迟与分块

- `chunk_length` 取 100–300，官方 API 默认 300。
- 但 `s3-pro` 上分块由服务端托管，这个参数不生效。
- 专用 profile 使用 `latency="balanced"`。免费档在调用中正常接受，批处理无需依赖低延迟配置。

### 输出格式

| 格式 | 适用 |
|---|---|
| `wav` | 无损最高质量 |
| `mp3` | 配合 `mp3_bitrate` 取 64 / 128 / 192，平衡体积与质量 |
| `opus` | 高效流式 |
| `pcm` | 低延迟、电话场景 |

长文本用流式写入，避免占内存：

```python
audio_stream = client.tts.stream(text="A very long passage...")
with open("out.mp3", "wb") as f:
    for chunk in audio_stream:
        f.write(chunk)
```

### Markdown 自动清理

S3 Pro 读之前会剥掉 Markdown，所以可以直接把大模型的原始回复丢进去：

| 你写的 | 实际读的 |
|---|---|
| `[text](https://example.com)` | `text` |
| `![alt](https://example.com/a.png)` | 什么都不读 |
| `**text**` / `*text*` | `text` |
| `` `text` `` | `text` |
| `# text` | `text` |
| `- text` | `text` |
| `> text` | `text` |

**陷阱**：裸 URL、有序列表、表格、代码块、`[方括号]`、`<|…|>` 都保持原样。相对链接 `[text](/path)` 里的 `[text]` 会被当成方括号指令，于是**那段文字不会被读出来**。写文稿时要留意。

### 空内容不报错

纯标点（`...`）、纯保留标签、空字符串，`POST /v1/tts` 返回 200 但没有语音：wav 只有文件头，mp3 只有几帧静音。下游要根据时长判断，不能只看状态码。

---

## 六、本项目的实际用法

了解 `fish_audiobook.py` 是怎么把 plan 编译成请求的，能避免误判。

### plan 到请求的映射

默认/旧配置保留历史 `direction` 编译方式。显式选择 `config/s3_free.json` 时启用专用编译器，不默认添加 speaker tag，连续同声段落按 1800 UTF-8 字节预算合并，超限则在 segment 边界拆 run。支持 `delivery.action` 映射成英文方括号提示、对精确唯一文本范围添加成对标签，以及项目配置中的中文 tone3 词典。speaker tag 仅在同一个请求确实需要多说话人索引时打开，目前流水线每个 run 单一音色，默认关闭。

所以：

- `direction` 字段的内容就是 S3 Pro 的方括号指令，写「冷笑」会变成 `[冷笑]`。
- 中文描述的 direction 是否生效，官方只说「可以用自己的语言写指令」，实际效果需要试听验证。
- 本书台词的 `direction` 用具体中文短语；旁白使用 Bible 的提示词表。

### 模型指令示例

可以用 [quiet, restrained reminder] 指导轻声提醒，用 [hesitant] 指导迟疑。专用编译器负责插入提示，剧本正文保持可朗读文本。情绪或动作发生变化时再添加提示，具体效果以实际试听为准。

### 低成本试听流程

1. 用[通用渲染命令](../../README.md#bible-确认后的生成听审与渲染)测试一份已校对的 plan。
2. 听三处：角色切换是否明显、长句换气是否自然、专名读音是否正确。
3. 专用配置可在 `compile.pronunciations` 为确定的中文多音词配置逐字 tone3 音素。词典只加在请求编译结果，plan 正文保持干净。
4. 音色不对，核对该章 `voices` 与 Bible；确认锁定音色后交编剧同步。
5. 确认无误再整卷推进。

---

## 七、价格与限流

### TTS 价格

| 模型 | 价格 |
|---|---|
| `s3-pro`（推荐） | $15.00 / 百万 UTF-8 字节 |
| `s3-pro-free` | $0.00 |
| `drama-3` | $50.00（2026-12-15 前促销 $10.00） |
| `s2.1-pro` / `s2-pro` / `s1` | $15.00 |

换算基准：**100 万 UTF-8 字节约等于 18 万英文单词，或约 12 小时语音**。中文一个汉字 UTF-8 占 3 字节，所以 100 万字节约 33 万汉字。

### 并发限制

| 套餐 | 月费 | 并发请求数 |
|---|---|---|
| Pay as you go | $0 | 5 |
| Starter | $20 | 10 |
| Growth | $100 | 15 |
| Scale | $500 | 50 |

限流按**并发数**算，不是 QPS/QPM。换算公式：

```
QPS ≈ 并发数 / 平均请求耗时(秒)
QPM ≈ 并发数 × 60 / 平均请求耗时(秒)
```

有声书这类长文本合成的参考值（官方示例）：平均占用 60 秒时，5 并发约 5 QPM，50 并发约 50 QPM。

超出并发限制返回 **429，且不带 `Retry-After` 头**，需要自己指数退避。

### 成本估算示例

258 章、约 200 万字，按 UTF-8 3 字节/汉字算约 600 万字节：

- `s3-pro`：约 $90
- `s3-pro-free`：$0，但受 fair-use 约束，且 5 并发下长文本合成会慢

---

## 八、容易踩的坑

1. **圆括号无效。** `(sad)` 是 S1 旧语法，S3 Pro 只认 `[sad]`，而且 API 不会自动转换。
2. **相对 Markdown 链接会吞字。** `[文字](/path)` 里的方括号被当指令，文字不读。
3. **采样参数是摆设。** `temperature` 之类在 S3 Pro 上不改变音频，别浪费时间调。
4. **200 不等于有声音。** 纯标点或纯标签的请求照样返回 200，产物是静音。
5. **批量 profile 固定 `latency: "balanced"`。** 不为降低延迟切付费模型。
6. **标签堆叠。** 每句超过 3 个组合标签，或短句里塞满音效，都会让语气变形。官方明确建议「一响一情」。
7. **提示位置要对应表演起点。** 方括号提示就地控制；持续作用域使用成对标签，避免把提示插在不对应的文本位置。
8. **方言/口音不靠标签。** S3 Pro 没有方言标签，只能靠音色本身。

---

## 来源

| 内容 | 地址 |
|---|---|
| S3 Pro 模型卡（权威） | https://docs.fish.audio/developer-guide/models-pricing/models/s3-pro |
| 情绪标签总表 | https://docs.fish.audio/developer-guide/core-features/emotions |
| 情绪控制最佳实践 | https://docs.fish.audio/developer-guide/best-practices/emotion-control |
| TTS 特性与规范化 | https://docs.fish.audio/features/text-to-speech |
| 多说话人对话示例 | https://docs.fish.audio/features/text-to-speech/drama-3 |
| 中文音素控制 | https://docs.fish.audio/developer-guide/core-features/fine-grained-control/chinese |
| 价格与限流 | https://docs.fish.audio/developer-guide/models-pricing/pricing-and-rate-limits |
