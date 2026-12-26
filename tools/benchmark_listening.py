"""Offline A/B review of the blind Fish matrix. No answer key is embedded."""
import json

from pipeline_contract import atomic_write, local_path, sha256
from s3_free import ACTIONS

WORDING_TARGETS = {
    "bridge": "哪段的停顿衔接更像自然交谈？",
    "ending": "哪段句尾更像当面提醒熟人，语气也合适？",
}

TARGETS = {
    "whisper": "后半句是否像贴近耳边的气声低语？",
    "emphasis": "后半句是否听得出重点？",
    "soft": "后半句是否更轻柔，字音仍然清楚？",
    "fast": "后半句是否加快了语速？",
    "slow": "后半句是否放慢了语速？",
    "stress": "后半句是否出现明确重读？",
    "forceful": "后半句是否更有力度？",
    "break": "前后两句之间是否有短暂停顿？",
    "long-break": "前后两句之间是否有明显的长停顿？",
    "inline-emphasis": "进入后半句时，是否有明显强调？",
    "inline-whisper": "进入后半句时，是否转为耳语？",
    ACTIONS["remind"]: "是否像轻声、克制地提醒对方？",
    ACTIONS["question"]: "是否带着轻声追问的语气？",
    ACTIONS["warn"]: "是否能听出坚定的警告？",
    ACTIONS["comfort"]: "是否有温和安抚对方的感觉？",
    ACTIONS["hesitate"]: "是否有欲言又止的迟疑感？",
    ACTIONS["narrate"]: "是否像平静、从容的叙述？",
    ACTIONS["urgent"]: "是否有急迫感，节奏加快？",
    ACTIONS["admit"]: "是否像压低声音、不情愿地承认？",
    ACTIONS["deflect"]: "是否能听出故作轻松、回避问题的感觉？",
    ACTIONS["plead"]: "是否像低声恳求对方？",
    ACTIONS["recover"]: "是否听得出松了口气，又恢复镇定？",
    ACTIONS["resolve"]: "是否平静而坚定？",
    ACTIONS["reveal"]: "是否像缓缓揭开秘密，末尾几字有分量？",
}


def playable(raw):
    """Correct streaming RIFF lengths on a copy. Retain PCM and Fish metadata."""
    if raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        raise ValueError("invalid benchmark WAV")
    pos = 12
    while pos + 8 <= len(raw):
        count = int.from_bytes(raw[pos + 4:pos + 8], "little")
        if raw[pos:pos + 4] == b"data":
            size = min(count, len(raw) - pos - 8)
            return (raw[:4] + (len(raw) - 8).to_bytes(4, "little") + raw[8:pos + 4]
                    + size.to_bytes(4, "little") + raw[pos + 8:])
        pos += 8 + count + count % 2
    raise ValueError("missing benchmark PCM")


def write_page(project, folder, sheet):
    # A copy with a proper duration works from file:// without a local web server.
    files = {}
    for pair in sheet["pairs"]:
        for side in ("A", "B"):
            audio = pair[side]
            key = audio["sha256"]
            if key in files:
                continue
            raw = local_path(project.root, audio["path"]).read_bytes()
            if sha256(raw) != key:
                raise ValueError("benchmark audio changed before export")
            files[key] = f"audio/{key}.wav"
            atomic_write(folder / files[key], playable(raw))
    questions = {**TARGETS, **WORDING_TARGETS}
    targets = {row["target"]: questions.get(row["target"], row["target"]) for row in sheet["pairs"]}
    data = json.dumps({"sheet": sheet, "files": files, "targets": targets}, ensure_ascii=False)
    path = folder / "listen.html"
    atomic_write(path, PAGE.replace("__DATA__", data.replace("<", r"\u003c")).encode())
    return path


PAGE = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>表演盲听 · A/B 对照</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#f3f4f0;color:#172e29;font:16px/1.55 system-ui,sans-serif}
main{width:min(92%,790px);margin:32px auto}
header,footer,.row{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
h1{font-size:25px;margin:0} h2{font-size:20px;margin:0 0 12px}
small,#saved,#count{color:#516960;font-size:14px}
progress{display:block;accent-color:#116a55;width:100%;height:9px;margin:10px 0 22px}
button,input,select,textarea{border:1px solid #c5d1cc;border-radius:10px;background:white;color:inherit;
font:inherit;padding:9px 12px;max-width:100%;min-width:0}
input,select{max-width:100%} select{flex:1}
button,label:has(input[type=radio]){cursor:pointer}button:hover{border-color:#146b52}
button:disabled{cursor:default;opacity:.5}
button:focus-visible,label:focus-within{outline:3px solid #b68b35;outline-offset:3px}
article{padding:clamp(16px,4vw,32px);background:white;border-radius:18px;margin:16px 0;
box-shadow:0 4px 15px #122b2109}
blockquote{margin:14px 0;font:600 clamp(22px,4vw,30px)/1.4 serif;letter-spacing:.02em}
.play{display:grid;grid-template-columns:1fr 1fr;gap:14px}
.play button{height:66px;background:#eaf3ef;border:1px solid #cadecf;font-weight:600}
.play button.playing,button.primary{color:white;background:#115e49;border-color:#115e49}
fieldset{padding:0;margin:20px 0 16px;border:0} legend{padding:0 0 7px;font-weight:600}
.options{display:flex;gap:8px;flex-wrap:wrap}
.options label{border:1px solid #d4dcd8;flex:auto;padding:7px 12px;border-radius:10px;text-align:center}
.options label:has(:checked){background:#e1f1e9;border-color:#115e49;color:#115e49}
input[type=radio]{accent-color:#115e49;margin:0 7px 0 0}
textarea{display:block;width:100%;margin-top:6px;resize:vertical}
footer{margin-top:18px}#msg{color:#a54924;min-height:1.5em;font-size:14px}
#reviewer{width:10em} #target{max-width:100%}
@media(max-width:540px){main{margin-top:18px} .row select{flex-basis:100%}.play button{height:54px}}
</style>
</head>
<body>
<main>
<header><h1>表演盲听 · A/B 对照</h1><span id="count"></span></header>
<progress id="progress" value="0"></progress>
<div class="row">
<label>评审人 <input id="reviewer" autocomplete="off" placeholder="填写姓名"></label>
<select id="target" aria-label="按表演目标筛选"><option value="">全部表演目标</option></select>
<button id="pending">下一道未评</button>
</div>
<article>
<small id="number"></small>
<blockquote id="line"></blockquote>
<p id="variant" hidden></p>
<h2 id="question"></h2>
<div class="play">
<button id="A">▶　播放 A</button><button id="B">▶　播放 B</button>
</div>
<div id="msg" role="status"></div>
<small id="tip">保持音量一致，完整听完两段。只比较听到的差别，不用猜测哪段使用了指令。</small>
<fieldset><legend>哪段更符合目标？</legend>
<div class="options">
<label><input type="radio" name="preferred" value="A">A</label>
<label><input type="radio" name="preferred" value="B">B</label>
<label><input type="radio" name="preferred" value="tie">相当</label>
<label><input type="radio" name="preferred" value="uncertain">无法判断</label>
</div></fieldset>
<fieldset><legend id="quality">所选片段自然且逐字准确吗？相当时请核对两段。</legend>
<div class="options">
<label><input type="radio" name="quality" value="yes">是</label>
<label><input type="radio" name="quality" value="no">否或无法确认</label>
</div></fieldset>
<label for="note">听感依据</label>
<textarea id="note" rows="2" placeholder="具体到字词，记录语气、气息、停顿或错漏"></textarea>
<footer><button id="prev">← 上一题</button><span id="saved" role="status"></span>
<button id="next" class="primary">下一题 →</button></footer>
</article>
<div class="row">
<small id="reminder"></small><button class="primary" id="export">导出评审 JSON</button>
</div>
</main>
<script id="payload" type="application/json">__DATA__</script>
<script>
"use strict";
const {sheet, files, targets} = JSON.parse(document.getElementById("payload").textContent);
const byId = id => document.getElementById(id);
const rows = sheet.pairs, storageKey = "fish-review/" + sheet.protocol_sha256;
if (rows[0].alternative) {
  document.title = document.querySelector("h1").textContent = "对白口语化 · A/B 对照";
  byId("variant").hidden = false;
  byId("tip").textContent = "两种台词的播放顺序随机。先听语气，再对照各自的台词核对字音。";
  byId("quality").textContent = "所选片段是否符合对应台词，且自然、原意不变？相当时请核对两段。";
}
const player = new Audio();
let current = 0, group = rows, failedSave = false;
const complete = row => !!row.preferred && typeof row.natural_and_verbatim === "boolean" && !!row.note.trim();
const pick = row => ({preferred: row.preferred, natural_and_verbatim: row.natural_and_verbatim, note: row.note});
function restore() {
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey));
    if (!saved) return;
    if (typeof saved.reviewer === "string") sheet.reviewer = saved.reviewer;
    for (const row of rows) {
      const a = saved.answers[row.pair];
      if (a && ["A","B","tie","uncertain",""].includes(a.preferred)
          && [null,true,false].includes(a.natural_and_verbatim) && typeof a.note === "string")
        Object.assign(row, pick(a));
    }
    current = Math.max(0, rows.findIndex(row => row.pair === saved.last));
  } catch { failedSave = true; }
}
function progress() {
  const done = rows.filter(complete).length;
  byId("count").textContent = "已评 " + done + " / " + rows.length;
  byId("progress").max = rows.length;
  byId("progress").value = done;
  byId("pending").disabled = done === rows.length;
  byId("export").disabled = done !== rows.length || !sheet.reviewer.trim();
  byId("reminder").textContent = done !== rows.length ? "每题都需选择两项并填写听感依据" :
      !sheet.reviewer.trim() ? "请填写评审人" : "已完成全部对照，导出后可交给 --review";
  byId("saved").textContent = failedSave ? "浏览器无法保存，请勿关闭" : "在本机浏览器保存进度";
}
function save() {
  sheet.reviewer = byId("reviewer").value;
  const answers = Object.fromEntries(rows.map(row => [row.pair, pick(row)]));
  try {
    localStorage.setItem(storageKey, JSON.stringify({reviewer: sheet.reviewer, answers, last: group[current].pair}));
    failedSave = false;
  } catch { failedSave = true; }
  progress();
}
function stop() {
  player.pause();
  for (const side of ["A","B"]) {
    byId(side).className = "";
    byId(side).textContent = "▶　播放 " + side;
  }
}
function play(side) {
  const wasPlaying = byId(side).classList.contains("playing");
  stop();
  if (wasPlaying) return;
  byId("msg").textContent = "";
  player.src = files[group[current][side].sha256];
  byId(side).className = "playing";
  byId(side).textContent = "■　停止 " + side;
  player.play().catch(error => {
    if (error.name === "AbortError") return;
    stop();
    byId("msg").textContent = "无法播放，请确认本页与 audio 目录放在一起。";
  });
}
function show(index) {
  stop();
  byId("msg").textContent = "";
  current = index;
  const row = group[current];
  byId("number").textContent = "第 " + (index+1) + " / " + group.length + " 题";
  byId("line").textContent = row.line;
  byId("variant").textContent = row.alternative || "";
  byId("question").textContent = targets[row.target];
  byId("note").value = row.note;
  byId("next").disabled = index === group.length - 1;
  byId("prev").disabled = index === 0;
  for (const input of document.querySelectorAll("input[type=radio]")) {
    input.checked = input.name === "preferred" ? row.preferred === input.value :
       row.natural_and_verbatim === (input.value === "yes");
  }
  progress();
}
function browse(index) { show(index); save(); }
restore();
byId("reviewer").value = sheet.reviewer;
for (const [key, title] of Object.entries(targets))
  byId("target").add(new Option(title, key));
byId("target").onchange = event => {
  group = event.target.value ? rows.filter(row => row.target === event.target.value) : rows;
  browse(0);
};
byId("reviewer").oninput = save;
byId("note").oninput = event => { group[current].note = event.target.value; save(); };
for (const input of document.querySelectorAll("input[type=radio]")) {
  input.onchange = () => {
    if (input.name === "preferred") group[current].preferred = input.value;
    else group[current].natural_and_verbatim = input.value === "yes";
    save();
  };
}
player.onended = stop;
for (const side of ["A","B"]) byId(side).onclick = () => play(side);
byId("prev").onclick = () => browse(current - 1);
byId("next").onclick = () => browse(current + 1);
byId("pending").onclick = () => {
  const index = rows.indexOf(group[current]);
  byId("target").value = "";
  group = rows;
  for (let i = 1; i <= rows.length; i++) {
    const next = (index + i) % rows.length;
    if (!complete(rows[next])) { browse(next); break; }
  }
};
byId("export").onclick = () => {
  if (!sheet.reviewer.trim() || !rows.every(complete)) return;
  const file = new Blob([JSON.stringify(sheet, null, 2)], {type:"application/json"});
  const link = document.createElement("a");
  link.href = URL.createObjectURL(file);
  link.download = "review-" + sheet.protocol_sha256.slice(0,12) + ".json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
};
show(current);
</script>
</body>
</html>
"""
