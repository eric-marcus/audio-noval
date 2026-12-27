"""Offline two-session dialogue review. Condition labels stay in the local scorer."""
import html
import io
import json
import re
import wave
from collections import defaultdict
from itertools import product

from benchmark_listening import playable
from execution_control import digest
from pipeline_contract import atomic_write, local_path, read_json, sha256, write_json
from preproduction import file_ref, relative

SIDES = ('left', 'right')
EDGES = ('AC', 'BD', 'AB', 'CD', 'AD')
DIMENSIONS = {'natural': '自然度', 'meaning': '保留原意', 'accurate': '逐字准确', 'fit': '符合场景'}
OUTCOMES = {'tie': '相当', 'uncertain': '无法判断'}


def _nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def _audio(project, ref, seen):
    if not isinstance(ref, dict) or not _nonempty(ref.get('path')):
        raise ValueError('invalid factorial audio reference')
    raw = local_path(project.root, ref['path']).read_bytes()
    if sha256(raw) != ref.get('sha256'):
        raise ValueError('factorial audio SHA mismatch')
    # Strip ancillary chunks (including identifying metadata) and fix streaming lengths.
    try:
        with wave.open(io.BytesIO(playable(raw)), 'rb') as stream:
            params = stream.getparams()
            pcm = stream.readframes(stream.getnframes())
    except (wave.Error, EOFError) as exc:
        raise ValueError('invalid factorial WAV') from exc
    if not pcm or len(pcm) != params.nframes * params.nchannels * params.sampwidth:
        raise ValueError('empty or incomplete factorial PCM')
    fingerprint = sha256(pcm)
    if fingerprint in seen:
        raise ValueError('duplicate factorial PCM; independent recordings required')
    seen.add(fingerprint)
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as out:
        out.setparams(params)
        out.writeframes(pcm)
    return buf.getvalue()


def _matrix(project, batch, trials):
    if not isinstance(batch, str) or not re.fullmatch('[0-9a-f]{64}', batch):
        raise ValueError('invalid factorial protocol SHA')
    if not isinstance(trials, list) or len(trials) != 48:
        raise ValueError('expected 48 factorial recordings')
    matrix, files, seen = defaultdict(dict), {}, set()
    for row, (line, take, arm) in zip(trials, product(range(6), (1, 2), 'ABCD')):
        if (not isinstance(row, dict) or type(row.get('line')) is not int or type(row.get('take')) is not int
                or (row['line'], row['take'], row.get('arm')) != (line, take, arm)
                or not _nonempty(row.get('scene')) or not _nonempty(row.get('text')) or 'control' not in row
                or (row['control'] is not None if arm in 'AC' else not _nonempty(row['control']))):
            raise ValueError('invalid factorial line, take, arm or script')
        clip = _audio(project, row.get('audio'), seen)
        files[row['audio']['sha256']] = clip
        matrix[line, take][arm] = row
    for (line, take), rows in matrix.items():
        first = matrix[line, 1]
        if (len({r['scene'] for r in rows.values()}) != 1 or rows['B']['control'] != rows['D']['control']
                or rows['A']['text'] != rows['B']['text'] or rows['C']['text'] != rows['D']['text']
                or rows['A']['text'] == rows['C']['text'] or any(
                    rows[a][k] != first[a][k] for a in rows for k in ('text', 'scene', 'control'))):
            raise ValueError('inconsistent factorial script or control across arms or takes')
    return matrix, files


def _schedule(batch, matrix):
    pairs, key = [], {}
    for (line, take), rows in matrix.items():
        for index, edge in enumerate(EDGES):
            session = 3 if edge == 'AD' else 1 + (line + take - 1 + index // 2) % 2
            token = digest([batch, line, take, edge])
            arms = edge if int(token[0], 16) % 2 else edge[::-1]
            sides = {side: rows[arm]['audio']['sha256'] for side, arm in zip(SIDES, arms)}
            pair = digest([token, session, sides])
            pairs.append({'pair': pair, 'session': session, 'take': take, **sides})
            key[pair] = line, edge, dict(zip(SIDES, arms))
    return sorted(pairs, key=lambda p: (p['session'], p['pair'])), key


def _publish(folder, batch, pairs, matrix, files):
    # Never serialize trial objects or cache paths into the listening bundle.
    sheet = {'protocol_sha256': batch, 'reviewer': '', 'extra': False, 'pairs': pairs}
    clips = {r['audio']['sha256']: {'scene': r['scene'], 'text': r['text']}
             for rows in matrix.values() for r in rows.values()}
    for code in sorted(files):
        atomic_write(folder / 'audio' / (code + '.wav'), files[code])
    write_json(folder / 'blind.json', sheet)
    payload = json.dumps({'sheet': sheet, 'clips': clips, 'dimensions': DIMENSIONS},
                         sort_keys=True, ensure_ascii=False).replace('<', r'\u003c')
    atomic_write(folder / 'listen.html', PAGE.replace('__DATA__', payload).encode())


def _validate(review, batch, pairs):
    if (not isinstance(review, dict) or set(review) != {'protocol_sha256', 'reviewer', 'extra', 'pairs'}
            or review['protocol_sha256'] != batch or not _nonempty(review['reviewer'])
            or type(review['extra']) is not bool or not isinstance(review['pairs'], list)):
        raise ValueError('named factorial review for this protocol required')
    expected = {p['pair']: p for p in pairs if review['extra'] or p['session'] != 3}
    for row in review['pairs']:
        if not isinstance(row, dict) or not isinstance(row.get('pair'), str):
            raise ValueError('invalid factorial ballot')
        original = expected.pop(row['pair'], None)
        if (not original or set(row) != set(original) | {'preferred', 'ratings'}
                or type(row['take']) is not int or type(row['session']) is not int
                or any(row[k] != v for k, v in original.items())
                or row['preferred'] not in (*SIDES, *OUTCOMES)
                or not isinstance(row['ratings'], dict) or set(row['ratings']) != set(SIDES)):
            raise ValueError('duplicate or invalid factorial pair, take, SHA or preference')
        for side in SIDES:
            rating = row['ratings'][side]
            if (not isinstance(rating, dict) or set(rating) != set(DIMENSIONS) | {'note', 'flag'}
                    or not _nonempty(rating['note']) or type(rating['flag']) is not bool
                    or any(rating[k] not in ('yes', 'no', 'uncertain') for k in DIMENSIONS)):
                raise ValueError('incomplete factorial quality rating or note')
    if expected:
        raise ValueError('missing factorial ballots')


def _conflicts(review):
    by_audio = defaultdict(list)
    for row in review['pairs']:
        for side in SIDES:
            by_audio[row[side]].append({'pair': row['pair'], 'side': side, **row['ratings'][side]})
    for audio, entries in sorted(by_audio.items()):
        reasons = [k for k in DIMENSIONS if len({r[k] for r in entries}) > 1]
        if any(r['flag'] for r in entries):
            reasons.append('flag')
        if any(all(r[k] == 'yes' for k in DIMENSIONS) and
               re.search(r'不太自然|不自然|漏字|多读|错读|误读|读错|改了原意', r['note']) for r in entries):
            reasons.append('check_note')
        if reasons:
            yield {'audio_sha256': audio, 'reasons': reasons, 'observations': entries}


def _score(review, key, matrix, conflicts):
    groups = defaultdict(dict)
    for row in review['pairs']:
        line, edge, arms = key[row['pair']]
        vote = arms.get(row['preferred'], row['preferred'])
        ratings = {arms[side]: rating for side, rating in row['ratings'].items()}
        groups[edge, line][row['take']] = {'pair': row['pair'], 'vote': vote, 'ratings': ratings}
    scores, details = {}, []
    for edge in EDGES if review['extra'] else EDGES[:-1]:
        counts = dict.fromkeys((*edge, *OUTCOMES), 0)
        issues = {arm: {k: {'no': 0, 'uncertain': 0} for k in DIMENSIONS} for arm in edge}
        scores[edge] = {'votes': counts, 'issues': issues, 'consistent': 0, 'candidates': {}}
        for line in range(6):
            takes = [groups[edge, line][t] for t in (1, 2)]
            for turn in takes:
                counts[turn['vote']] += 1
                for arm, rating in turn['ratings'].items():
                    for field in DIMENSIONS:
                        if rating[field] != 'yes':
                            issues[arm][field][rating[field]] += 1
            winner = takes[0]['vote']
            agrees = winner == takes[1]['vote']
            scores[edge]['consistent'] += int(agrees)
            hold = any(matrix[line, t][a]['audio']['sha256'] in conflicts for t in (1, 2) for a in edge)
            candidate = None
            if (not hold and agrees and winner in tuple(edge)
                    and all(turn['ratings'][winner][k] == 'yes' for turn in takes for k in DIMENSIONS)):
                candidate = winner
                scores[edge]['candidates'][str(line)] = winner
            details.append({'line': line, 'scene': matrix[line, 1]['A']['scene'], 'edge': edge,
                            'takes': takes, 'consistent': agrees, 'director_review': hold, 'candidate': candidate})
    return scores, details


def _cell(value):
    return html.escape(value).replace('|', '&#124;').replace('\n', ' ').replace('\r', ' ')


def _summary(doc):
    lines = ['# 对白盲听结果', '', f"评审人　{_cell(doc['reviewer'])}　协议 `{doc['protocol_sha256']}`", '',
             'A 原句，B 原句加指令，C 改词，D 改词加同一指令。仅限本音色、本句和该直接对照。'
             '不可推断总冠军，不写入表演能力或跨书规则。备注如有冲突，请交导演复核。', '',
             '|对照|前者|后者|相当|无法判断|两遍选择一致的句数|', '|---|---:|---:|---:|---:|---:|']
    for edge, score in doc['scores'].items():
        a, b = edge
        votes = score['votes']
        lines.append(f"|{a}/{b}|{votes[a]}|{votes[b]}|{votes['tie']}|{votes['uncertain']}|{score['consistent']}/6|")
    lines.extend(['', '## 逐句复核', '', '每行依次列出两遍原始选择。下表逐条保留两边备注及未通过项。'])
    for row in doc['details']:
        edge = row['edge']
        status = '交导演复核' if row['director_review'] else ('本句候选 ' + row['candidate'] if row['candidate'] else '无候选')
        choices = ' · '.join(OUTCOMES.get(t['vote'], t['vote']) for t in row['takes'])
        agreement = '一致' if row['consistent'] else '不一致'
        lines.extend(['', f"### {edge[0]}/{edge[1]}　{_cell(row['scene'])}　{choices}（{agreement}）　{status}", '',
                      '|遍次|版本|实读稿|质量问题|备注|', '|---|---|---|---|---|'])
        for take, turn in enumerate(row['takes'], 1):
            for arm in edge:
                rating = turn['ratings'][arm]
                problems = [label + ('未通过' if rating[k] == 'no' else '待确认')
                            for k, label in DIMENSIONS.items() if rating[k] != 'yes']
                if rating['flag']:
                    problems.append('备注待复核')
                text = doc['scripts'][row['line']][arm]
                lines.append(f"|{take}|{arm}|{_cell(text)}|{'、'.join(problems) or '全部通过'}|{_cell(rating['note'])}|")
    return '\n'.join(lines) + '\n'


def evaluate(project, folder, batch, trials, review, result):
    matrix, files = _matrix(project, batch, trials)
    pairs, key = _schedule(batch, matrix)
    if review is not None:
        _validate(review, batch, pairs)
    _publish(folder, batch, pairs, matrix, files)
    artifacts, metrics = result['artifacts'], result['metrics']
    artifacts.update(blind=relative(project, folder / 'blind.json'),
                     listening_page=relative(project, folder / 'listen.html'))
    metrics.update(review_pairs=48, optional_pairs=12, evidence='pending_blind_review')
    if review is None:
        return result
    conflicts = list(_conflicts(review))
    scores, details = _score(review, key, matrix, {c['audio_sha256'] for c in conflicts})
    archive = folder / ('review-' + digest(review) + '.json')
    if archive.exists() and read_json(archive) != review:
        raise ValueError('archived factorial ballot changed')
    write_json(archive, review)
    scripts = [{a: r['text'] for a, r in matrix[line, 1].items()} for line in range(6)]
    doc = {'protocol_sha256': batch, 'reviewer': review['reviewer'], 'review': file_ref(project, archive),
           'scripts': scripts, 'scores': scores, 'details': details}
    stem = 'factorial-' + digest(doc)
    path, summary = folder / (stem + '.json'), folder / (stem + '.md')
    issues = folder / (stem + '-conflicts.json')
    write_json(issues, {'review': doc['review'], 'protocol_sha256': batch, 'pending': conflicts})
    artifacts['conflicts'] = relative(project, issues)
    metrics['conflicting_clips'] = len(conflicts)
    write_json(path, doc)
    atomic_write(summary, _summary(doc).encode())
    artifacts.update(review=relative(project, archive), factorial_review=relative(project, path),
                     review_summary=relative(project, summary))
    metrics.update(review_pairs=len(review['pairs']), evidence='sentence_comparisons_only', factorial_scores=scores,
                   director_review=sum(row['director_review'] for row in details))
    return result


PAGE = """<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>对白盲听 · 场景对照</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f3f4f0;color:#172e29;font:16px/1.6 system-ui,sans-serif}
main{width:min(92%,790px);margin:28px auto}article{background:white;border-radius:18px;padding:clamp(16px,4vw,32px)}
.row,footer{display:flex;gap:12px;justify-content:space-between;align-items:center;flex-wrap:wrap;margin:14px 0}
h1,h2,p{margin:0 0 10px}h1{font-size:25px}h2{font-size:22px}small{color:#516960}
progress{width:100%;accent-color:#116a55}input,select,button,textarea{font:inherit;color:inherit;max-width:100%;
border:1px solid #c5d1cc;background:white;border-radius:10px;padding:8px 12px}input{accent-color:#116a55}
button{cursor:pointer}button:disabled{cursor:default;opacity:.5}button:hover{border-color:#146b52}
.play,.columns{display:grid;grid-template-columns:1fr 1fr;gap:14px}.play button{background:#eaf3ef;height:60px}
button.primary,button.playing{background:#115e49;color:white}#msg{min-height:1.6em;color:#a54924}
fieldset{margin:10px 0;padding:0;border:0}legend{font-weight:bold}section{border-top:1px solid #cadecf}
textarea{display:block;width:100%;resize:vertical}#reviewer{width:10em}h3{margin:14px 0 6px}
@media(max-width:650px){.columns{grid-template-columns:1fr}.row{gap:8px}main{margin-top:12px}}
</style><main>
<header class="row"><h1>对白盲听 · 场景对照</h1><span id="count"></span></header>
<progress id="progress" value="0"></progress>
<div class="row"><label>评审人 <input id="reviewer" autocomplete="off"></label>
<label><input id="extra" type="checkbox">追加 12 题</label><button id="pending">下一道未评</button></div>
<article><small id="number"></small><h2 id="scene"></h2>
<p>保持音量一致，完整听完左右两段。记录偏好后将锁定选择，再对照实读稿核字。</p>
<div class="play"><button id="left"></button><button id="right"></button></div>
<div id="msg" role="status"></div>
<fieldset id="choice" disabled><legend>哪段在这个场景里更合适？</legend><div class="row">
<label><input type="radio" name="preferred" value="left">左边</label>
<label><input type="radio" name="preferred" value="right">右边</label>
<label><input type="radio" name="preferred" value="tie">相当</label>
<label><input type="radio" name="preferred" value="uncertain">无法判断</label>
<button class="primary" id="lock">记录偏好，核对实读稿</button></div></fieldset>
<div id="ratings" hidden><div class="columns" id="columns"></div></div>
<footer><button id="prev">← 上一题</button><small id="saved" role="status"></small>
<button class="primary" id="next">下一题 →</button></footer></article>
<div class="row"><button id="draft">保存进度 JSON</button><label>恢复进度 <input type="file" accept=".json" id="resume"></label></div>
<div class="row"><small id="reminder"></small><button id="export" class="primary">导出评审 JSON</button></div>
</main>
<script id="payload" type="application/json">__DATA__</script>
<script>
'use strict';
const el = id => document.getElementById(id);
const {sheet,clips,dimensions} = JSON.parse(el('payload').textContent);
const sides = {left:'左',right:'右'}, fields = Object.keys(dimensions);
const key = 'fish-factorial/' + sheet.protocol_sha256 + '/' + sheet.pairs.map(p => p.pair).join('');
const choices = Array.from(document.querySelectorAll('input[name=preferred]'));
let current = 0, active = null, player = null, heard = new Set(), failedSave = false;
let answers = {};
function rows(){return sheet.pairs.filter(p => sheet.extra || p.session !== 3)}
function complete(row){
  const a = answers[row.pair];
  return !!a && Object.keys(sides).every(s => a.ratings[s].note.trim() && fields.every(k => a.ratings[s][k]));
}
function progress(){
  const group = rows(), done = group.filter(complete).length;
  el('progress').max = group.length;
  el('progress').value = done;
  el('count').textContent = '已评 ' + done + ' / ' + group.length;
  el('pending').disabled = done === group.length;
  el('export').disabled = done !== group.length || !sheet.reviewer.trim();
  el('reminder').textContent = !sheet.reviewer.trim() ? '请填写评审人' : done !== group.length ?
    '每题需要偏好、两边各四项评价及各自的备注' : '可导出交给 --review';
  el('saved').textContent = failedSave ? '无法保存进度，请勿关闭' : '进度保存在本机浏览器';
}
function save(){
  sheet.reviewer = el('reviewer').value;
  try{
    localStorage.setItem(key, JSON.stringify({reviewer:sheet.reviewer,extra:sheet.extra,current,answers}));
    failedSave = false;
  }catch{failedSave = true}
  progress();
}
function restore(state){
  if(typeof state.reviewer !== 'string' || typeof state.extra !== 'boolean' ||
      !Number.isInteger(state.current) || state.current<0 || state.current>=(state.extra?60:48) ||
      !state.answers || typeof state.answers !== 'object' || Array.isArray(state.answers)) throw Error();
  const exact = (obj, keys) => obj && Object.keys(obj).sort().join('|') === [...keys].sort().join('|');
  for(const [id,a] of Object.entries(state.answers)){
    if(!sheet.pairs.some(row => row.pair === id) || !exact(a,['preferred','ratings']) ||
       !choices.some(c => c.value === a.preferred) || !exact(a.ratings,Object.keys(sides)) ||
       !Object.values(a.ratings).every(r => exact(r,[...fields,'note','flag']) &&
         typeof r.note === 'string' && typeof r.flag === 'boolean' &&
         fields.every(k => ['', 'yes','no','uncertain'].includes(r[k])))) throw Error();
  }
  sheet.reviewer = el('reviewer').value = state.reviewer;
  sheet.extra = el('extra').checked = state.extra;
  current = state.current; answers = state.answers;
}
function stop(){
  if(player){player.pause(); player = null;}
  active = null;
  for(const [s,label] of Object.entries(sides)){
    el(s).className = '';
    el(s).textContent = '▶ 播放' + label + '边' + (heard.has(s) ? ' ✓' : '');
  }
}
function play(side){
  const playing = active === side;
  stop();
  if(playing) return;
  el('msg').textContent = '';
  const row = rows()[current], audio = new Audio('audio/' + row[side] + '.wav');
  player = audio; active = side;
  el(side).className = 'playing'; el(side).textContent = '■ 停止' + sides[side] + '边';
  audio.onended = () => {
    if(player !== audio) return;
    heard.add(side); stop();
    el('choice').disabled = heard.size !== 2 || !!answers[row.pair];
  };
  audio.onerror = () => {
    if(player !== audio) return;
    stop(); el('msg').textContent = '无法播放，请检查同目录下的 audio 文件夹。';
  };
  audio.play().catch(audio.onerror);
}
function renderRatings(row,a){
  el('ratings').hidden = !a;
  el('columns').replaceChildren();
  if(!a) return;
  for(const [s,label] of Object.entries(sides)){
    const rating = a.ratings[s], section = document.createElement('section');
    const heading = document.createElement('h3');
    heading.textContent = label + '边 · ' + clips[row[s]].text;
    section.append(heading);
    for(const [k,desc] of Object.entries(dimensions)){
      const item = document.createElement('label'), select = document.createElement('select');
      item.className = 'row'; item.textContent = desc;
      for(const [v,name] of Object.entries({'':'请选择',yes:'通过',no:'未通过',uncertain:'无法判断'}))
        select.add(new Option(name,v));
      select.value = rating[k]; select.onchange = () => {rating[k] = select.value; save()};
      item.append(select); section.append(item);
    }
    const note = document.createElement('textarea'), flag = document.createElement('input');
    note.value = rating.note; note.placeholder = label + '边听感依据，具体到字词、语气或错漏';
    note.setAttribute('aria-label', label + '边备注'); note.oninput = () => {rating.note = note.value; save()};
    flag.type = 'checkbox'; flag.checked = rating.flag; flag.onchange = () => {rating.flag = flag.checked; save()};
    const hold = document.createElement('label'); hold.append(flag,'备注有冲突或需导演复核');
    section.append(note,hold); el('columns').append(section);
  }
}
function show(index){
  heard.clear(); stop(); current = index;
  const group = rows(), row = group[current], a = answers[row.pair];
  el('msg').textContent = '';
  el('number').textContent = (row.session === 3 ? '追加场' : '第 ' + row.session + ' 场') +
    ' · 第 ' + (current % 24 + 1) + ' / ' + (row.session === 3 ? 12 : 24) + ' 题';
  el('scene').textContent = clips[row.left].scene;
  el('choice').disabled = true; el('lock').hidden = !!a;
  for(const input of choices) input.checked = a?.preferred === input.value;
  renderRatings(row,a);
  el('prev').disabled = index === 0; el('next').disabled = index === group.length - 1;
  progress();
}
function browse(i){show(i);save()}
el('lock').onclick = () => {
  const row = rows()[current], preferred = choices.find(c => c.checked)?.value;
  if(heard.size !== 2 || answers[row.pair]) return;
  if(!preferred){el('msg').textContent = '请先记录偏好。'; return}
  const ratings = {};
  for(const s of Object.keys(sides)) ratings[s] = {note:'',flag:false,...Object.fromEntries(fields.map(k => [k,'']))};
  answers[row.pair] = {preferred,ratings};
  save(); show(current);
};
el('reviewer').oninput = save;
el('extra').onchange = () => {sheet.extra = el('extra').checked; browse(Math.min(current,rows().length-1))};
for(const s of Object.keys(sides)) el(s).onclick = () => play(s);
el('prev').onclick = () => browse(current-1);
el('next').onclick = () => browse(current+1);
el('pending').onclick = () => {
  const group = rows();
  for(let i=1; i<=group.length; i++){
    const index = (current+i) % group.length;
    if(!complete(group[index])){browse(index); break}
  }
};
el('export').onclick = () => {
  if(!sheet.reviewer.trim() || !rows().every(complete)) return;
  const data = {...sheet,pairs:rows().map(row => ({...row,...answers[row.pair]}))};
  download(data,'review');
};
function download(data,prefix){
  const file = new Blob([JSON.stringify(data,null,2)], {type:'application/json'});
  const link = document.createElement('a');
  link.href = URL.createObjectURL(file);
  link.download = prefix + '-' + sheet.protocol_sha256.slice(0,12) + '.json';
  link.click(); setTimeout(() => URL.revokeObjectURL(link.href), 30000);
}
el('draft').onclick = () => download({key, reviewer:sheet.reviewer, extra:sheet.extra,current,answers},'draft');
el('resume').onchange = async e => {
  const file = e.target.files[0]; e.target.value = '';
  if(!file) return;
  try{
    const state = JSON.parse(await file.text());
    if(state.key !== key) throw Error();
    if(Object.keys(answers).length && !confirm('用此进度替换当前浏览器的答案？')) return;
    restore(state); browse(current);
  }catch{el('msg').textContent='进度无效或与本次录音不符，原进度保留。'}
};
try{const state = localStorage.getItem(key); if(state) restore(JSON.parse(state))}catch{failedSave = true}
show(current);
</script></html>"""
