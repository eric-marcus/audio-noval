"""Bounded rolling subprocess tasks with private checkpoints; no provider adapter or native approval."""
import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import contextmanager
import fcntl
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import tempfile
import time

from execution_control import digest
from pipeline_contract import Project, local_path, read_json, sha256

USAGE = ('input_tokens', 'cache_read_tokens', 'cache_miss_tokens', 'output_tokens', 'reasoning_tokens')
STATES = {'candidate', 'denied', 'rate_limited', 'quota_limited', 'unknown', 'truncated', 'invalid_output'}


def require(ok, message):
    if not ok: raise ValueError(message)


def number(x):
    return type(x) in (int, float) and math.isfinite(x) and x >= 0


def read_ref(project, ref, limit=512000):
    require(isinstance(ref, dict) and set(ref) == {'path', 'sha256'}, 'exact local path/SHA reference required')
    path = local_path(project.root, ref['path'])
    require(path.stat().st_size <= limit, 'harness input exceeds byte bound')
    raw = path.read_bytes(); require(sha256(raw) == ref['sha256'], 'harness file changed')
    return raw


def capture_response(project, raw):
    """Worker calls BEFORE parsing a completed provider body. Private, no logging."""
    require(isinstance(raw, bytes) and len(raw)<=16*1024*1024, 'bounded raw response bytes required')
    directory=project.output/'.task-evidence';directory.mkdir(parents=True,exist_ok=True,mode=0o700)
    with tempfile.NamedTemporaryFile(dir=directory,delete=False) as f:
        f.write(raw);f.flush();os.fsync(f.fileno());path=Path(f.name)
    return dict(path=str(path.relative_to(project.root)),sha256=sha256(raw))


class WorkerFailure(Exception):
    def __init__(self, kind, evidence, output_bytes):
        self.kind,self.evidence,self.output_bytes=kind,evidence,output_bytes


def result_contract(contract):
    require(isinstance(contract,dict) and set(contract)-{'empty_string_fields','output_schema'}=={'collection','id_field','target_ids','required_fields'},'exact target result contract required')
    require(all(isinstance(contract[k],str) and re.fullmatch(r'[A-Za-z0-9_-]{1,80}',contract[k]) for k in ('collection','id_field')),'opaque collection and ID field required')
    for key in ('target_ids','required_fields'):
        values=contract[key]
        pattern=r'[A-Za-z0-9_:-]{1,80}' if key=='target_ids' else r'[A-Za-z0-9_-]{1,80}'
        require(isinstance(values,list) and 1<=len(values)<=256 and all(isinstance(x,str) and re.fullmatch(pattern,x) for x in values)
                and len(set(values))==len(values),'distinct bounded target IDs/required field names required')

    empty=contract.get('empty_string_fields',[])
    require(isinstance(empty,list) and len(empty)<=256 and all(isinstance(x,str) for x in empty)
            and len(set(empty))==len(empty) and set(empty)<=set(contract['required_fields']),
            'empty string fields must be distinct required field names')


    if 'output_schema' in contract:
        require(contract['output_schema']=='writer-items/1' and contract['collection']=='items'
                and contract['id_field']=='id' and set(contract['required_fields'])=={'text','intent','risk'}
                and set(empty)<={'risk'},'writer-items/1 requires exact items/id/text/intent/risk string contract')


def result_failure(raw,contract):
    """Opaque diagnostics only; never echo provider/source text into reports."""
    if not raw.strip():return 'empty_output'
    if contract is None:return None  # Legacy nonempty generic work remains unchanged.
    try:
        def unique_fields(pairs):
            obj={}
            for key,value in pairs:
                require(key not in obj,'duplicate result object field')
                obj[key]=value
            return obj
        body=json.loads(raw,object_pairs_hook=unique_fields)
    except (ValueError,TypeError):return 'malformed_json'
    if not isinstance(body,dict):return 'result_shape'
    if contract['collection'] not in body:return 'missing_collection'
    items=body[contract['collection']]
    if not isinstance(items,list):return 'collection_type'
    if len(items)!=len(contract['target_ids']):return 'target_count'
    if not all(isinstance(row,dict) for row in items):return 'item_type'
    ids=[row.get(contract['id_field']) for row in items]
    if not all(isinstance(x,str) for x in ids) or len(set(ids))!=len(ids) or set(ids)!=set(contract['target_ids']):return 'target_ids'
    strict=contract.get('output_schema')=='writer-items/1'
    if strict:
        if ids!=contract['target_ids']:return 'target_order'
        if set(body)!={'items'} or any(set(row)!={'id','text','intent','risk'} for row in items):return 'unexpected_fields'
        if any(not isinstance(row[k],str) for row in items for k in ('id','text','intent','risk')):return 'field_type'
    empty=set(contract.get('empty_string_fields',[]))
    def field_ok(row,key):
        if key not in row or row[key] is None:return False
        value=row[key]
        if key in empty:return isinstance(value,str) and (value=='' or bool(value.strip()))
        return not isinstance(value,str) or bool(value.strip())
    if not all(all(field_ok(row,k) for k in contract['required_fields']) for row in items):return 'required_field'
    return None


def complete_result(raw,contract):
    return result_failure(raw,contract) is None


class Harness:
    def __init__(self, project):
        self.project = project
        self.path = project.output / '.task-harness.sqlite3'
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.row_factory = sqlite3.Row
        with self.lock():self._initialize(project)

    def _initialize(self,project):
        version = self.db.execute('PRAGMA user_version').fetchone()[0]
        existing = self.db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        if version not in (0, 1, 2) or version == 0 and existing:
            self.db.close(); raise ValueError('unrecognized existing harness ledger; preserve it unchanged')
        if version in (1,2):
            identity = self.db.execute("SELECT value FROM metadata WHERE key='project_id'").fetchone()
            if identity is None or identity[0] != project.id:
                self.db.close(); raise ValueError('harness ledger belongs to a different project')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY,value TEXT);
        CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY, key TEXT UNIQUE, input TEXT,
          deps TEXT, state TEXT, not_before REAL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS attempts(id INTEGER PRIMARY KEY, task TEXT, started REAL,
          finished REAL, queue_ms REAL, worker_key TEXT, state TEXT, metrics TEXT, wave INTEGER);
        CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, task TEXT, kind TEXT, evidence TEXT);
        CREATE TABLE IF NOT EXISTS waves(id INTEGER PRIMARY KEY, started REAL, finished REAL, elapsed_ms REAL, slots INTEGER);
        CREATE TABLE IF NOT EXISTS control(key TEXT PRIMARY KEY, value REAL);
        INSERT OR IGNORE INTO control(key,value) VALUES('next_admission',0);
        CREATE TABLE IF NOT EXISTS providers(id TEXT PRIMARY KEY,not_before REAL DEFAULT 0,quota_hold INTEGER DEFAULT 0,
          quota_until REAL DEFAULT 0,slots INTEGER DEFAULT 1,interval REAL DEFAULT 0,next_start REAL DEFAULT 0);
        ''')
        with self.db:
            if version<2:
                self.db.execute('ALTER TABLE tasks ADD COLUMN provider TEXT')
                self.db.execute('ALTER TABLE tasks ADD COLUMN result_contract TEXT')
            self.db.execute('PRAGMA user_version=2')
            self.db.execute("INSERT OR IGNORE INTO metadata(key,value) VALUES('project_id',?)", (project.id,))

    def close(self): self.db.close()

    @contextmanager
    def lock(self):
        with self.path.with_suffix('.lock').open('a') as f:
            try: fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError: raise ValueError('harness already owned by another coordinator')
            try: yield
            finally: fcntl.flock(f, fcntl.LOCK_UN)

    def add(self, manifest):
        require(isinstance(manifest, list) and 0 < len(manifest) <= 256, '1..256 explicit tasks required')
        ids = [r.get('id') for r in manifest]
        require(all(isinstance(x, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,80}', x) for x in ids)
                and len(set(ids)) == len(ids), 'distinct opaque task IDs required')
        proposed = {}
        for row in manifest:
            require(set(row)-{'provider','result_contract'} == {'id', 'input', 'depends_on'}, 'task manifest fields')
            require('provider' not in row or isinstance(row['provider'],str) and re.fullmatch(r'[A-Za-z0-9_-]{1,80}',row['provider']), 'opaque provider queue ID required')
            if 'result_contract' in row:result_contract(row['result_contract'])
            deps = row['depends_on']
            require(isinstance(deps, list) and all(isinstance(x, str) and x in ids and x != row['id'] for x in deps)
                    and len(set(deps)) == len(deps), 'dependencies must be distinct manifest tasks')
            payload=json.loads(read_ref(self.project, row['input']))
            if isinstance(payload,dict) and 'writer_inference' in payload:
                from writer_inference import request, wire_matches
                request(self.project,payload['writer_inference'],row.get('result_contract'))
                require(row.get('provider')==payload['writer_inference']['provider'],'inference policy requires exact provider queue')
            proposed[row['id']] = row
        visited, active = set(), set()
        def visit(key):
            require(key not in active, 'cyclic harness dependencies')
            if key in visited: return
            active.add(key)
            for dep in proposed[key]['depends_on']: visit(dep)
            active.remove(key); visited.add(key)
        for key in ids: visit(key)
        with self.lock(), self.db:
            for row in manifest:
                key = digest([self.project.id, row['input']['sha256'], sorted(row['depends_on'])])
                old = self.db.execute('SELECT * FROM tasks WHERE id=?', (row['id'],)).fetchone()
                if old:
                    require(old['key'] == key and json.loads(old['input']) == row['input'] and old['provider']==row.get('provider')
                            and json.loads(old['result_contract'] or 'null')==row.get('result_contract'), 'task ID, provider or result contract changed; keep immutable manifest')
                    continue
                require(not self.db.execute('SELECT id FROM tasks WHERE key=?', (key,)).fetchone(),
                        'duplicate exact work under another ID; inspect existing outcome')
                require(not any(json.loads(r['input'])['sha256']==row['input']['sha256'] for r in
                        self.db.execute("SELECT input FROM tasks WHERE state IN ('denied','unknown','running')")),
                        'same held payload cannot be renamed, rerouted or given different dependencies')
                self.db.execute('INSERT INTO tasks(id,key,input,deps,state,provider,result_contract) VALUES(?,?,?,?,?,?,?)',
                                (row['id'], key, json.dumps(row['input']), json.dumps(row['depends_on']), 'queued',row.get('provider'),json.dumps(row.get('result_contract'))))
                if row.get('provider'):self.db.execute('INSERT OR IGNORE INTO providers(id) VALUES(?)',(row['provider'],))

    def normalize(self, row, receipt):
        required = {'task_key', 'state', 'author', 'provider_receipt', 'finish_reason', 'http_status',
                    'usage', 'result', 'retry_after_seconds', 'model_input_bytes', 'request_sha256', 'provider', 'model'}
        require(isinstance(receipt, dict) and set(receipt)-{'quota_reset_at','error_code','response_evidence','worker_output','request_evidence'} == required and receipt['task_key'] == row['key'], 'invalid worker receipt binding')
        require(receipt['state'] in STATES, 'worker cannot approve quality or native stages')
        require(receipt['author'] is None or isinstance(receipt['author'], str) and receipt['author'].strip()
                and len(receipt['author']) <= 160 and receipt['author'].isprintable(), 'actual author identity or null required')
        for field in ('provider_receipt', 'finish_reason', 'provider', 'model'):
            value = receipt[field]
            require(value is None or (isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_./:-]{1,160}', value)), 'opaque receipt identifiers only')
        require(not row['provider'] or receipt['provider']==row['provider'],'worker provider differs from immutable queue')
        require(receipt.get('quota_reset_at') is None or number(receipt['quota_reset_at']),'absolute quota reset Unix seconds or null required')
        require(receipt.get('error_code') is None or isinstance(receipt['error_code'],str) and re.fullmatch(r'[A-Za-z0-9_-]{1,80}',receipt['error_code']),'opaque error code required')
        for field in ('response_evidence','worker_output','request_evidence'):
            if field in receipt:read_ref(self.project,receipt[field],16*1024*1024)
        require(receipt['http_status'] is None or type(receipt['http_status']) is int and 100 <= receipt['http_status'] <= 599, 'invalid HTTP status')
        require(receipt['retry_after_seconds'] is None or number(receipt['retry_after_seconds']), 'invalid retry interval')
        for field in ('model_input_bytes',):
            require(receipt[field] is None or type(receipt[field]) is int and receipt[field] >= 0, 'actual model byte count or null')
        require(receipt['request_sha256'] is None or isinstance(receipt['request_sha256'], str) and re.fullmatch('[a-f0-9]{64}', receipt['request_sha256']), 'actual request SHA or null')
        usage = receipt['usage']
        require(isinstance(usage, dict) and set(usage) == set(USAGE)
                and all(v is None or type(v) is int and v >= 0 for v in usage.values()), 'actual usage or explicit null fields')
        require(usage['input_tokens'] is None or usage['cache_read_tokens'] is None or usage['cache_read_tokens'] <= usage['input_tokens'], 'cache tokens are an input subset')
        require(usage['output_tokens'] is None or usage['reasoning_tokens'] is None or usage['reasoning_tokens'] <= usage['output_tokens'], 'reasoning tokens are an output subset')
        state = receipt['state']; status = receipt['http_status']; finish = receipt['finish_reason']
        # These transport outcomes cannot become a usable candidate, even with JSON.
        if status in (408, 504, 524): state = 'unknown'
        elif status in (401, 403): state = 'denied'
        elif status == 429: state = 'quota_limited' if receipt.get('error_code')=='insufficient_quota' else 'rate_limited'
        elif status is not None and status >= 400: state = 'unknown'
        elif finish == 'length': state = 'truncated'
        elif finish == 'tool_calls': state = 'invalid_output'
        result_bytes = None; validation_reason = None
        if state in ('candidate','truncated','invalid_output'):
            if receipt['result'] is None:validation_reason='missing_result'
            else:
                raw=read_ref(self.project,receipt['result']);result_bytes=len(raw)
                validation_reason=result_failure(raw,json.loads(row['result_contract'] or 'null'))
        if state=='quota_limited':require(row['provider'],'quota observations require an explicitly bound provider queue')
        if state == 'candidate':
            require(receipt['author'] and finish == 'stop', 'candidate needs actual author and stop finish')
            if validation_reason is not None:state='invalid_output'
        error_class = {'unknown':'provider_unknown', 'denied':'explicit_denial', 'rate_limited':'rate_limit','quota_limited':'quota_limit',
                       'truncated':'output_length', 'invalid_output':'invalid_output'}.get(state)
        if status in (408, 504, 524): error_class = 'http_timeout_unknown'
        payload=json.loads(read_ref(self.project,json.loads(row['input'])))
        inference={}
        if isinstance(payload,dict) and 'writer_inference' in payload:
            from writer_inference import request, wire_matches
            body,summary=request(self.project,payload['writer_inference'],json.loads(row['result_contract'] or 'null'))
            actual=read_ref(self.project,receipt.get('request_evidence'),16*1024*1024)
            require(sha256(actual)==receipt['request_sha256'] and wire_matches(actual,body)
                    and receipt['provider']==summary['provider'] and receipt['model']==summary['model'],
                    'actual wire request differs from immutable inference policy')
            inference=dict(inference=summary)
        return state, dict(receipt, state=state, result_bytes=result_bytes, error_class=error_class,output_validation_reason=validation_reason,**inference)

    def cooldown(self,row,state,metrics):
        deadline=0
        if state=='rate_limited':deadline=time.time()+(metrics.get('retry_after_seconds') or 0)
        if state in ('rate_limited','quota_limited'):
            if row['provider']:
                if state=='quota_limited':
                    reset=metrics.get('quota_reset_at')
                    self.db.execute('UPDATE providers SET quota_until=max(quota_until,?),quota_hold=max(quota_hold,?) WHERE id=?',
                        (reset or 0,int(reset is None),row['provider']))
                else:self.db.execute('UPDATE providers SET not_before=max(not_before,?) WHERE id=?',(deadline,row['provider']))
            else:
                # Legacy unbound tasks retain their conservative global limiter.
                self.db.execute("UPDATE control SET value=max(value,?) WHERE key='next_admission'",(deadline,))
        return deadline

    def quota_reset(self,provider,evidence):
        observation=json.loads(read_ref(self.project,evidence,16384))
        require(set(observation)=={'provider','available_at'} and observation['provider']==provider
                and number(observation['available_at']),'actual provider quota reset observation required')
        with self.lock(),self.db:
            require(self.db.execute('SELECT id FROM providers WHERE id=?',(provider,)).fetchone(),'unknown provider queue')
            self.db.execute('UPDATE providers SET quota_hold=0,quota_until=? WHERE id=?',(observation['available_at'],provider))
            self.db.execute('INSERT INTO events(kind,evidence) VALUES(?,?)',('quota_reset',json.dumps(evidence)))

    def run(self, worker, worker_key, *, slots=3, interval=0, provider_limits=None):
        require(type(slots) is int and 1 <= slots <= 3 and number(interval), 'bounded slots 1..3 and nonnegative start interval required')
        require(isinstance(worker_key, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,160}', worker_key), 'opaque worker identity required')
        require(provider_limits is None or isinstance(provider_limits,dict),'explicit provider limits map required')
        for name,limit in (provider_limits or {}).items():
            require(isinstance(limit,dict) and set(limit)=={'slots','interval'} and type(limit['slots']) is int
                    and 1<=limit['slots']<=3 and number(limit['interval']),'provider slots 1..3 and minimum start interval required')
        with self.lock(), ThreadPoolExecutor(max_workers=slots) as pool:
            # A prior coordinator lost ownership before recording completion. Never
            # rerun its potentially still in-flight provider work on restart.
            with self.db:
                for name,limit in (provider_limits or {}).items():
                    require(self.db.execute('SELECT id FROM providers WHERE id=?',(name,)).fetchone(),'configure only existing provider queues')
                    self.db.execute('UPDATE providers SET slots=?,interval=? WHERE id=?',(limit['slots'],limit['interval'],name))
                interrupted = json.dumps(dict(error_class='coordinator_interrupted',usage={k:None for k in USAGE}))
                self.db.execute("UPDATE attempts SET state='unknown',finished=?,metrics=? WHERE state='running'", (time.time(), interrupted))
                self.db.execute("UPDATE tasks SET state='unknown' WHERE state='running'")
                wave = self.db.execute('INSERT INTO waves(started,slots) VALUES(?,?)', (time.time(), slots)).lastrowid
            wave_start = time.monotonic()
            pending, eligible_since, last_start = {}, {}, -float('inf')
            while True:
                rows = list(self.db.execute('SELECT * FROM tasks ORDER BY rowid'))
                states = {r['id']: r['state'] for r in rows}
                cooldown = self.db.execute("SELECT value FROM control WHERE key='next_admission'").fetchone()[0]
                providers={r['id']:r for r in self.db.execute('SELECT * FROM providers')}
                ready = [r for r in rows if r['state'] == 'queued' and r['not_before'] <= time.time()
                         and (not r['provider'] or not providers[r['provider']]['quota_hold'] and max(providers[r['provider']]['not_before'],providers[r['provider']]['quota_until'])<=time.time())
                         and cooldown <= time.time() and all(states[d] == 'accepted' for d in json.loads(r['deps']))]
                for row in ready: eligible_since.setdefault(row['id'], time.monotonic())
                for row in ready:
                    if len(pending) >= slots or time.monotonic()-last_start < interval: break
                    if row['provider']:
                        control=providers[row['provider']]
                        if sum(r[0]['provider']==row['provider'] for r in pending.values())>=control['slots'] or control['next_start']>time.time():continue
                    for dep in json.loads(row['deps']):
                        self.checked_candidate(next(r for r in rows if r['id'] == dep))
                    payload = read_ref(self.project, json.loads(row['input']))
                    request = dict(task_id=row['id'], task_key=row['key'], payload=json.loads(payload))
                    if isinstance(request['payload'],dict) and 'writer_inference' in request['payload']:
                        from writer_inference import request as inference_request
                        request['inference_request'],request['inference_binding']=inference_request(self.project,request['payload']['writer_inference'],json.loads(row['result_contract'] or 'null'))
                    if row['provider']:request['provider']=row['provider']
                    if row['result_contract'] and row['result_contract']!='null':request['result_contract']=json.loads(row['result_contract'])
                    now = time.time(); started = time.monotonic()
                    with self.db:
                        cursor = self.db.execute('INSERT INTO attempts(task,started,queue_ms,worker_key,state,wave) VALUES(?,?,?,?,?,?)',
                            (row['id'], now, (started-eligible_since[row['id']])*1000, worker_key, 'running', wave))
                        self.db.execute("UPDATE tasks SET state='running' WHERE id=?", (row['id'],))
                        if row['provider']:
                            self.db.execute('UPDATE providers SET next_start=? WHERE id=?',(now+control['interval'],row['provider']))
                            providers[row['provider']]=dict(control,next_start=now+control['interval'])
                    def execute(request=request):
                        try: return True, worker(request)
                        except WorkerFailure as exc:return False,dict(error_class=exc.kind,worker_output=exc.evidence,
                            worker_output_bytes=exc.output_bytes,worker_output_truncated=exc.output_bytes>16*1024*1024)
                        except subprocess.TimeoutExpired: return False, 'worker_timeout'
                        except ValueError: return False, 'worker_validation_error'
                        except Exception: return False, 'worker_exception'  # Never log secret-bearing exception text.
                    future = pool.submit(execute)
                    pending[future] = (row, cursor.lastrowid, started, len(payload)); last_start = started
                if not pending:
                    if ready and (interval or any(r['provider'] and providers[r['provider']]['next_start']>time.time() for r in ready)):
                        time.sleep(.05); continue
                    break  # Blocked dependencies and future rate limit deadlines remain checkpoints.
                done, _ = wait(pending, timeout=.05, return_when=FIRST_COMPLETED)
                for future in done:
                    row, attempt, started, input_bytes = pending.pop(future)
                    ok, response = future.result()
                    try:
                        if ok: state, metrics = self.normalize(row, response)
                        else: state, metrics = 'unknown', dict(response if isinstance(response,dict) else dict(error_class=response),usage={k:None for k in USAGE})
                    except (ValueError, KeyError, TypeError, OSError):
                        state, metrics = 'unknown', dict(error_class='worker_receipt_unverified', usage={k:None for k in USAGE})
                        if isinstance(response,dict) and response.get('worker_output'):metrics['worker_output']=response['worker_output']
                    metrics.update(elapsed_ms=(time.monotonic()-started)*1000, input_file_bytes=input_bytes)
                    with self.db:
                        self.db.execute('UPDATE attempts SET state=?,finished=?,metrics=? WHERE id=?',
                                        (state, time.time(), json.dumps(metrics), attempt))
                        deadline = self.cooldown(row,state,metrics)
                        self.db.execute('UPDATE tasks SET state=?,not_before=? WHERE id=?', (state, deadline, row['id']))
            with self.db:
                self.db.execute('UPDATE waves SET finished=?,elapsed_ms=? WHERE id=?',
                                (time.time(), (time.monotonic()-wave_start)*1000, wave))
        return self.report()

    def review(self, task, reviewer, decision, evidence):
        require(decision in ('accepted', 'rejected') and isinstance(reviewer, str) and reviewer.strip(), 'explicit independent work-unit review required')
        read_ref(self.project, evidence)
        with self.lock(), self.db:
            row = self.db.execute('SELECT * FROM tasks WHERE id=?', (task,)).fetchone()
            require(row is not None and row['state'] == 'candidate', 'review only a completed candidate')
            metrics = self.checked_candidate(row)
            require(reviewer.strip().casefold() != metrics['author'].strip().casefold(), 'independent reviewer must differ from author')
            self.db.execute('UPDATE tasks SET state=? WHERE id=?', (decision, task))
            self.db.execute('INSERT INTO events(task,kind,evidence) VALUES(?,?,?)', (task, decision, json.dumps(dict(reviewer=reviewer,reference=evidence))))

    def checked_candidate(self, row):
        payload=json.loads(read_ref(self.project, json.loads(row['input'])))
        last = self.db.execute('SELECT metrics FROM attempts WHERE task=? ORDER BY id DESC LIMIT 1', (row['id'],)).fetchone()
        metrics = json.loads(last['metrics'])
        read_ref(self.project, metrics['result'])
        if isinstance(payload,dict) and 'writer_inference' in payload:
            from writer_inference import request, wire_matches
            body,summary=request(self.project,payload['writer_inference'],json.loads(row['result_contract'] or 'null'))
            actual=read_ref(self.project,metrics['request_evidence'],16*1024*1024)
            require(sha256(actual)==metrics['request_sha256'] and wire_matches(actual,body) and metrics['inference']==summary,'stale inference request or policy')
        for field in ('response_evidence','worker_output','request_evidence'):
            if field in metrics:read_ref(self.project,metrics[field],16*1024*1024)
        if row['state'] == 'accepted':
            review = self.db.execute("SELECT evidence FROM events WHERE task=? AND kind='accepted' ORDER BY id DESC LIMIT 1", (row['id'],)).fetchone()
            require(review is not None, 'accepted work lacks independent evidence')
            read_ref(self.project, json.loads(review['evidence'])['reference'])
        return metrics

    def resolve(self, task, evidence):
        receipt = json.loads(read_ref(self.project, evidence, 16384))
        with self.lock(), self.db:
            row = self.db.execute('SELECT * FROM tasks WHERE id=?', (task,)).fetchone()
            require(row is not None and row['state'] == 'unknown', 'external resolution only for an unknown attempt')
            state, metrics = self.normalize(row, receipt)
            require(state != 'unknown' and metrics['provider_receipt'] and metrics['request_sha256'],
                    'resolution needs an actual terminal provider receipt and request SHA; otherwise remain unknown')
            last = self.db.execute('SELECT * FROM attempts WHERE task=? ORDER BY id DESC LIMIT 1', (task,)).fetchone()
            old = json.loads(last['metrics'] or '{}')
            if old.get('request_sha256'):
                require(old['request_sha256'] == metrics['request_sha256'], 'resolution request SHA changed')
            merged = dict(old, **metrics)
            merged['resolved_after_unknown'] = True
            self.db.execute('UPDATE attempts SET state=?,metrics=? WHERE id=?', (state, json.dumps(merged), last['id']))
            deadline = self.cooldown(row,state,metrics)
            self.db.execute('UPDATE tasks SET state=?,not_before=? WHERE id=?', (state, deadline, task))
            self.db.execute('INSERT INTO events(task,kind,evidence) VALUES(?,?,?)', (task, 'external_resolution', json.dumps(evidence)))

    def retry(self, task, evidence):
        read_ref(self.project, evidence)
        with self.lock(), self.db:
            row = self.db.execute('SELECT * FROM tasks WHERE id=?', (task,)).fetchone()
            require(row is not None and row['state'] in ('rate_limited', 'quota_limited', 'truncated', 'invalid_output', 'rejected'),
                    'only explicit known completed failures can retry; unknown/running/denied/accepted stay held')
            self.db.execute("UPDATE tasks SET state='queued' WHERE id=?", (task,))
            self.db.execute('INSERT INTO events(task,kind,evidence) VALUES(?,?,?)', (task, 'explicit_retry', json.dumps(evidence)))

    def report(self, detail_limit=6):
        require(type(detail_limit) is int and 1 <= detail_limit <= 32, 'report detail bound 1..32 required')
        tasks = [dict(r) for r in self.db.execute('SELECT id,key,state,not_before,deps,provider FROM tasks ORDER BY id')]
        for task in tasks: task['depends_on'] = json.loads(task.pop('deps'))
        for row in self.db.execute("SELECT * FROM tasks WHERE state='accepted'"):
            self.checked_candidate(row)  # Stale accepted work cannot feed a dependency or reported denominator.
        rows = [dict(r) for r in self.db.execute('SELECT task,started,finished,queue_ms,state,worker_key,metrics,wave FROM attempts ORDER BY id')]
        totals = {}
        for key in USAGE:
            values = [json.loads(r['metrics'] or '{}').get('usage', {}).get(key) for r in rows]
            totals[key] = dict(known_subtotal=sum(v for v in values if v is not None), unknown_attempts=sum(v is None for v in values))
        accepted = sum(t['state'] == 'accepted' for t in tasks)
        for row in rows:
            m = json.loads(row.pop('metrics') or '{}')
            row['metrics'] = {k:v for k,v in m.items() if k not in ('result', 'author','response_evidence','worker_output','request_evidence')}
        cohorts = {}
        accepted_ids={t['id'] for t in tasks if t['state']=='accepted'}
        for attempt in rows:
            m=attempt['metrics'];binding=m.get('inference')
            if not binding:continue
            key=digest(binding)
            cohort=cohorts.setdefault(key,dict(binding=binding,attempts=0,states={},worker_elapsed_ms=0,accepted_tasks=set(),usage={k:dict(known_subtotal=0,unknown_attempts=0) for k in USAGE}))
            cohort['attempts']+=1
            cohort['states'][attempt['state']]=cohort['states'].get(attempt['state'],0)+1
            cohort['worker_elapsed_ms']+=m.get('elapsed_ms',0)
            if attempt['task'] in accepted_ids:cohort['accepted_tasks'].add(attempt['task'])
            for k in USAGE:
                v=m.get('usage',{}).get(k)
                cohort['usage'][k]['unknown_attempts']+=v is None
                if v is not None:cohort['usage'][k]['known_subtotal']+=v
        for cohort in cohorts.values():cohort['accepted_tasks']=len(cohort['accepted_tasks'])
        waves = [dict(r) for r in self.db.execute('SELECT * FROM waves ORDER BY id')]
        for wave in waves:
            occupied = sum(r['metrics'].get('elapsed_ms', 0) for r in rows if r['wave'] == wave['id'])
            wave['worker_slot_occupancy'] = occupied/(wave['slots']*wave['elapsed_ms']) if wave['elapsed_ms'] else None
        events = [dict(r) for r in self.db.execute('SELECT task,kind FROM events ORDER BY id')]
        counts = {state:sum(t['state']==state for t in tasks) for state in sorted({t['state'] for t in tasks})}
        return dict(version='task-harness-report/1', status='work_unit_metrics_NOT_native_approval', tasks=tasks[:detail_limit],
                    attempts=rows[-detail_limit:], waves=waves[-detail_limit:], events=events[-detail_limit:],
                    counts=dict(tasks=len(tasks),attempts=len(rows),states=counts),
                    omitted={**{k:max(0,len(v)-detail_limit) for k,v in dict(tasks=tasks,attempts=rows,waves=waves,events=events).items()},
                             'provider_queues':max(0,self.db.execute('SELECT count(*) FROM providers').fetchone()[0]-detail_limit)},
                    accepted_units=accepted, usage=totals,
                    inference_cohorts=list(cohorts.values())[:detail_limit],omitted_inference_cohorts=max(0,len(cohorts)-detail_limit),
                    unattributed_inference_attempts=sum('inference' not in r['metrics'] for r in rows),
                    next_admission_at=self.db.execute("SELECT value FROM control WHERE key='next_admission'").fetchone()[0],
                    provider_queues=[dict(r) for r in self.db.execute('SELECT * FROM providers ORDER BY id LIMIT ?',(detail_limit,))],
                    tokens_per_accepted_unit={k:(v['known_subtotal']/accepted if accepted and not v['unknown_attempts'] else None) for k,v in totals.items()})


def command_worker(argv, timeout, *, project=None):
    require(isinstance(argv, list) and argv and all(isinstance(x, str) and x for x in argv) and number(timeout) and timeout > 0, 'explicit worker argv and positive timeout required')
    def execute(request):
        # Private bounded stdout; stderr never copied into shared metrics.
        with tempfile.TemporaryFile() as output:
            failure=None
            try:
                completed = subprocess.run(argv, input=json.dumps(request).encode(), stdout=output,
                                           stderr=subprocess.DEVNULL, timeout=timeout, check=False)
            except subprocess.TimeoutExpired:failure='worker_timeout'
            size=output.tell();output.seek(0)
            evidence=capture_response(project,output.read(16*1024*1024)) if project else None
            if failure or completed.returncode!=0 or size>16384:
                if evidence:raise WorkerFailure(failure or 'worker_output_invalid',evidence,size)
                if failure:raise subprocess.TimeoutExpired(argv,timeout)
                raise ValueError('worker failed or oversized receipt')
            try:
                output.seek(0);receipt=json.loads(output.read())
                require(isinstance(receipt,dict),'worker receipt object required')
            except ValueError:
                if evidence:raise WorkerFailure('worker_output_invalid',evidence,size) from None
                raise
            if evidence:receipt['worker_output']=evidence
            return receipt
    return execute


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('command', choices=['add', 'run', 'report', 'review', 'retry', 'resolve','quota-reset']); p.add_argument('--project', required=True)
    p.add_argument('--provider')
    p.add_argument('--manifest'); p.add_argument('--worker-argv'); p.add_argument('--timeout', type=float, default=180)
    p.add_argument('--slots', type=int, default=3); p.add_argument('--interval', type=float, default=0)
    p.add_argument('--detail-limit', type=int, default=6)
    p.add_argument('--task'); p.add_argument('--evidence'); p.add_argument('--reviewer'); p.add_argument('--decision', choices=['accepted','rejected'])
    a = p.parse_args(); project = Project(a.project); h = Harness(project)
    try:
        if a.command == 'add': h.add(read_json(local_path(project.root, a.manifest)))
        elif a.command == 'run':
            config = read_json(local_path(project.root, a.worker_argv))
            require(isinstance(config, dict) and set(config)-{'providers'} == {'argv', 'files'} and isinstance(config['files'], list)
                    and 0 < len(config['files']) <= 8, 'worker config requires argv and 1..8 exact code/config file refs')
            for ref in config['files']: read_ref(project, ref)
            runner = command_worker(config['argv'], a.timeout,project=project)
            def bound_worker(request):
                for ref in config['files']: read_ref(project, ref)
                return runner(request)
            h.run(bound_worker, digest(config), slots=a.slots, interval=a.interval,provider_limits=config.get('providers'))
        elif a.command == 'review': h.review(a.task, a.reviewer, a.decision, read_json(local_path(project.root, a.evidence)))
        elif a.command == 'retry': h.retry(a.task, read_json(local_path(project.root, a.evidence)))
        elif a.command == 'resolve': h.resolve(a.task, read_json(local_path(project.root, a.evidence)))
        elif a.command == 'quota-reset':h.quota_reset(a.provider,read_json(local_path(project.root,a.evidence)))
        print(json.dumps(h.report(a.detail_limit)))
    finally: h.close()


if __name__ == '__main__': main()
