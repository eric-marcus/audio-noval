"""Local paired listening and acoustic report. No automatic artistic ratings."""
import html
import json
from statistics import median

import s3_free
from benchmark_listening import TARGETS, WORDING_TARGETS
from execution_control import digest
from pipeline_contract import atomic_write
from preproduction import relative

FIELDS = (("span_s", "发声跨度 · 秒"), ("active_s", "活跃帧 · 秒"), ("gap_s", "最长停顿 · 秒"),
          ("lufs", "响度 · LU"), ("f0_hz", "基频 · Hz"), ("voiced_s", "有声帧 · 秒"))


def review_summary(project, folder, doc, result):
    votes = result["metrics"]["votes"]
    allowed = result["metrics"]["writer_controls"]
    lines = ["# Fish 表演控制盲评", "",
             f"共 {sum(votes.values())} 组。指令版胜出 {votes['preferred']} 组，原声胜出 {votes['plain']} 组，"
             f"相当 {votes['tie']} 组，无法判断 {votes['uncertain']} 组。", "",
             "每项须所有对照均选中指令版且勾选自然准确，重复录音的 PCM 也须各不相同。"
             "暂缓项保留原票。实验性指令仅供研究。结果限本项目的受测音色、语言与配置。", "",
             "| 指令 | 听辨目标 | 指令版 | 原声 | 相当 | 不确定 | 指令版胜出且自然准确 | 编剧使用 |",
             "|---|---|---:|---:|---:|---:|---:|---|"]
    for name, s in sorted(doc["scores"].items(), key=lambda item: (-item[1]["wins"], item[0])):
        state = ("可用" if name in allowed else "暂缓" if s["withheld"] else
                 "仅实验" if s["effective"] else "未通过")
        lines.append(f"| `{name}` | {TARGETS[s3_free.ACTIONS.get(name, name)]} | {s['preferred']} | "
                     f"{s['plain']} | {s['tie']} | {s['uncertain']} | {s['wins']}/{s['pairs']} | {state} |")
    path = folder / ("summary-" + digest(doc) + ".md")
    atomic_write(path, ("\n".join(lines) + "\n").encode())
    result["artifacts"]["review_summary"] = relative(project, path)


def write_report(project, folder, measurements, table, result):
    samples = {}
    for row in measurements:
        samples.setdefault(row["control"], []).append({"file": "audio/" + row["sha256"] + ".wav",
                                                        "text": row["compiled"], "line": row["line"] + 1,
                                                        "take": row["take"]})
    wording = bool(samples.keys() & WORDING_TARGETS.keys())
    content = []
    for control, values in table.items():
        if control == "plain":
            continue
        category = "局部" if control in s3_free.TAGS else "动作" if control in s3_free.ACTIONS else "实验"
        question = {**TARGETS, **WORDING_TARGETS}[s3_free.ACTIONS.get(control, control)]
        cells = []
        for metric, _ in FIELDS:
            deltas = values.get(metric, {}).get("paired_deltas", [])
            if len(deltas) != len(samples["plain"]):
                cells.append("<td>—</td>")
                continue
            value = median(deltas)
            consistent = all(x > 0 for x in deltas) or all(x < 0 for x in deltas)
            tooltip = " / ".join(f"{d:+.2f}" for d in deltas)
            cells.append(f'<td title="{tooltip}" class="{"consistent" if consistent else ""}">{value:+.2f}</td>')
        label = {"bridge": "句中衔接", "ending": "句尾语气"}.get(control, control)
        content.append(f'<tr><th><button data-name="{control}" data-label="{label}" data-question="{html.escape(question)}">'
                       f'<small>{category}</small>{label}</button></th>{"".join(cells)}</tr>')
    headers = "".join(f"<th>{label}</th>" for _, label in FIELDS)
    page = PAGE.replace("__HEADERS__", headers).replace("__ROWS__", "".join(content))
    labels = {
        "TITLE": "同一音色，口语化对白对照" if wording else "同文同声，表演对照",
        "NOTICE": ("两版均无表演标签。句中衔接包含逗号，措辞和节奏一同变化。" if wording else
                   "下表公开指令名称，准备做盲评时请先进入盲听页。"),
        "BASE": "原句" if wording else "自然读法",
        "ITEM": "改写方式" if wording else "控制项",
        "DIFF": "改写版减原句版" if wording else "指令版减自然版",
    }
    for key, value in labels.items():
        page = page.replace(f"__{key}__", value)
    page = page.replace("__RUNS__", str(len(measurements))).replace("__PAIRS__", str(len(samples["plain"])))
    page = page.replace("__DATA__", json.dumps(samples, ensure_ascii=False).replace("<", r"\u003c"))
    path = folder / "report.html"
    atomic_write(path, page.encode())
    result["artifacts"]["acoustic_report"] = relative(project, path)


PAGE = """<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>表演实验室 · 中文对照</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f5f6f2;color:#192f29;font:15px/1.6 system-ui,sans-serif}
main{width:min(1100px,94%);margin:30px auto}h1,h2,p{margin:0 0 8px}h1{font-size:30px}h2{font-size:21px}
header,.row{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}
a{color:#126450}small{font-size:12px;letter-spacing:.07em;margin-right:10px;color:#667871}
article{background:#123d35;color:white;border-radius:16px;margin:20px 0;padding:20px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:20px;margin-top:12px}
audio{width:100%;height:40px;margin-top:10px}code{display:block;overflow-wrap:anywhere;color:#bfe4d1}
select{font:inherit;padding:6px 10px;border:0;border-radius:8px;background:#e2f4ea;color:#123d35}
section{overflow:auto;border-radius:12px}table{border-collapse:collapse;background:white;width:100%;white-space:nowrap}
td,th{border-bottom:1px solid #e3e9e6;text-align:right;padding:9px 14px;font-variant-numeric:tabular-nums}
th:first-child{text-align:left;position:sticky;left:0;background:white}thead th{color:#52685e;font-size:13px}
.consistent{font-weight:700;color:#0b7150}tr.selected td,tr.selected th{background:#d9f1e6}
button{font:inherit;font-weight:600;cursor:pointer;text-align:left;border:0;color:#13483f;background:none;width:100%}
button:hover{text-decoration:underline}footer{margin:18px 0;color:#50665f}
@media(max-width:660px){.grid{grid-template-columns:1fr;gap:10px}th,td{padding:7px 8px}}
</style><main>
<header><div><small>FISH AUDIO　/　S3 PRO FREE</small><h1>__TITLE__</h1></div>
<a href="listen.html">进入 A/B 试听 →</a></header>
<p>__RUNS__ 条录音，每项 __PAIRS__ 组配对。__NOTICE__</p>
<article id="compare"><div class="row"><h2 id="question"></h2><select id="take" aria-label="选取试词和轮次"></select></div>
<div class="grid"><div>__BASE__<code id="baseText"></code><audio id="base" controls></audio></div>
<div><b id="label"></b><code id="cueText"></code><audio id="cue" controls></audio></div></div></article>
<p>点击__ITEM__试听。数值为__DIFF__的配对差中位数。<b class="consistent">绿色粗体</b>表示各组同向，悬停可查看逐组变化。</p>
<section><table><thead><tr><th>__ITEM__</th>__HEADERS__</tr></thead><tbody>__ROWS__</tbody></table></section>
<footer>发声跨度从第一个活跃帧到最后一个活跃帧，包含句内停顿。最长停顿取其中连续低能量帧的最大时长。有声帧按可测基频估计。整句指标不能证明局部位置、字音准确或表演自然。<br>
<a href="measurements.csv">原始测量 CSV</a>　<a href="paired-deltas.json">逐组差值 JSON</a>　<a href="protocol.json">试验参数</a></footer>
</main><script id="samples" type="application/json">__DATA__</script><script>
const el=id=>document.getElementById(id), samples=JSON.parse(el("samples").textContent);
let selected;
samples.plain.forEach((s,i)=>el('take').add(new Option('试词 '+s.line+' · 第 '+s.take+' 次',i)));
function show(btn){
  selected=btn;
  document.querySelectorAll('tbody tr').forEach(r=>r.classList.toggle('selected',r.contains(btn)));
  const name=btn.dataset.name;
  el('question').textContent=btn.dataset.question;
  el('label').textContent=btn.dataset.label;
  for(const [id,k] of [['base','plain'],['cue',name]]){
    const sample=samples[k][el('take').value];
    el(id+'Text').textContent=sample.text;
    el(id).src=sample.file;
  }
}
for(const a of document.querySelectorAll('audio')) a.onplay=()=>el(a.id==='base'?'cue':'base').pause();
for(const b of document.querySelectorAll('button')) b.onclick=()=>{show(b);el('compare').scrollIntoView()};
el('take').onchange=()=>show(selected);
show(document.querySelector('button[data-name=slow]')||document.querySelector('button'));
</script></html>"""
