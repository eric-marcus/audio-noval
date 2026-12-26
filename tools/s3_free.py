"""S3 Pro Free request compiler. No credentials or network access."""
import re
import io
import wave
import array
import sys

MODEL = 's3-pro-free'
TAGS = ('whisper', 'emphasis', 'soft', 'fast', 'slow', 'stress', 'forceful')
ACTIONS = {'remind':'quiet, restrained reminder', 'question':'quietly questioning',
           'warn':'firm warning', 'comfort':'soft, reassuring', 'hesitate':'hesitant',
           'narrate':'calm, measured narration', 'urgent':'urgent, quick delivery',
           'admit':'low, reluctant admission', 'deflect':'light, carefully evasive',
           'plead':'quiet, imploring plea', 'recover':'release a breath, regain composure',
           'resolve':'steady, quiet resolve', 'reveal':'measured disclosure, weighted final words'}
PROMPT = (
    'Use optional delivery instead of direction. Omit for ordinary narration. '
    'delivery is an object. Optional action: ' + '|'.join(ACTIONS) +
    '. Optional intensity: slight or strong only with action. Optional focus: exact unique '
    'substring of spoken text plus effect: ' + '|'.join(TAGS) +
    '. Put a cue on a pivot or a meaningful shift only. Keep the intervening lines natural. '
    'For an audible setup, turn and response, add performance.review_span '
    '{setup_segment,pivot_segment,response_segment} with increasing 1-based scene segment numbers. '
    'Use action or focus/effect on the pivot, or explain the choice in performance.delivery_exception. '
    'No tags or phonemes in text. '
    'Examples: plain narration omit delivery; reminder {"action":"remind"}; '
    'for 灯先别关 use {"focus":"别","effect":"emphasis"}. Keep segments within one thought and under 1200 UTF-8 bytes.\n')


def settings(user):
    c = user.get('compile', {})
    if not isinstance(c, dict):
        raise ValueError('compile must be an object')
    if set(c) - {'profile','speaker_tag','pronunciations','max_bytes'}:
        raise ValueError('unknown S3 compile option')
    if type(c.get('speaker_tag', False)) is not bool:
        raise ValueError('speaker_tag must be boolean')
    limit = c.get('max_bytes', 1800)
    if type(limit) is not int or not 64 <= limit <= 32000:
        raise ValueError('invalid S3 max_bytes')
    table = c.get('pronunciations', {})
    if not isinstance(table, dict):
        raise ValueError('expected pronunciation dictionary')
    for term, tones in table.items():
        if (not re.fullmatch('[一-鿿]+',term) or not isinstance(tones,list) or len(term)!=len(tones)
                or not all(isinstance(t,str) and re.fullmatch('[a-z]+[1-5]',t) for t in tones)):
            raise ValueError('invalid tone3 entry: '+term)
    req = {'format':'wav','sample_rate':44100,'latency':'balanced','normalize':True}
    request = user.get('request', {})
    if not isinstance(request, dict):
        raise ValueError('request must be an object')
    for k,v in request.items():
        if k not in req or type(v)!=type(req[k]) or v!=req[k]:
            raise ValueError('unsupported S3 request option: '+k)
    return req, dict(c, speaker_tag=c.get('speaker_tag',False), max_bytes=limit)


def action_cue(delivery):
    if 'action' not in delivery:
        if 'intensity' in delivery:
            raise ValueError('intensity requires action')
        return ''
    action = delivery['action']
    if not isinstance(action, str) or action not in ACTIONS:
        raise ValueError('unsupported delivery action')
    cue = ACTIONS[action]
    if 'intensity' in delivery:
        intensity = delivery['intensity']
        if intensity not in ('slight', 'strong'):
            raise ValueError('unsupported delivery intensity')
        cue = {'slight': 'slightly ', 'strong': 'very '}[intensity] + cue
    return '[' + cue + '] '


def segment(seg, table):
    text = seg['text']
    if not isinstance(text, str) or not text.strip():
        raise ValueError('empty S3 text')
    if re.search(r'[<>\[\]\x00-\x08]',text) or not re.search(r'[^\W_]',text):
        raise ValueError('unsafe or unspoken S3 text')
    d = seg.get('delivery',{})
    cue = seg.get('direction') or ''
    if (not isinstance(d,dict) or set(d)-{'action','intensity','focus','effect'} or
            (cue and d) or not isinstance(cue, str) or re.search(r'[<>\[\]()\r\n]',cue)):
        raise ValueError('invalid delivery or direction')
    cue = action_cue(d) or ('[' + cue + '] ' if cue else '')
    focus, effect = d.get('focus'), d.get('effect')
    start=end=-1
    if 'focus' in d or 'effect' in d:
        if (not isinstance(focus, str) or not focus.strip() or effect not in TAGS or
                text.find(focus) < 0 or text.find(focus) != text.rfind(focus)):
            raise ValueError('focus requires one unique exact span and a supported effect')
        start=text.index(focus)
        end=start+len(focus)
    chars=list(text)
    i=0
    terms=sorted(table, key=len, reverse=True)
    while i<len(text) and table:
        word=next((k for k in terms if text.startswith(k,i)), '')
        for j,tone in enumerate(table.get(word,[])):
            chars[i+j]='<|phoneme_start|>'+tone+'<|phoneme_end|>'
        i+=len(word) or 1
    if start>=0:
        chars[start]='<'+effect+'>'+chars[start]
        chars[end-1]+='</'+effect+'>'
    return cue + ''.join(chars)


def runs(plan, opts):
    table=opts.get('pronunciations',{}) if plan['language'].split('-')[0]=='zh' else {}
    rows=[]
    prefix='<|speaker:0|>' if opts['speaker_tag'] else ''
    for scene in plan['scenes']:
        row=None
        for n,seg in enumerate(scene['segments'],1):
            try:
                piece=segment(seg,table)
            except ValueError as exc:
                raise ValueError(f"{scene['id']}#{n}: {exc}") from exc
            if len((prefix+piece).encode())>opts['max_bytes']:
                raise ValueError(f"{scene['id']}#{n} exceeds S3 max_bytes; split segment at a sentence boundary")
            if row is None or row['speaker']!=seg['speaker'] or len((row['compiled']+'\n'+piece).encode())>opts['max_bytes']:
                row={'scene':scene['id'],'speaker':seg['speaker'],'segments':[], 'compiled':prefix,'text':'','mapping':[]}
                rows.append(row)
            if row['segments']:
                row['compiled']+='\n'
            row['mapping'].append({'segment':n,'start':len(row['compiled']),'end':len(row['compiled'])+len(piece)})
            row['compiled']+=piece
            row['text']+=seg['text']
            row['segments'].append(n)
            first=row['segments'][0]
            row['id']=f"{scene['id']}#{first}"+(f'-{n}' if first!=n else '')
    return rows


def check_audio(data):
    try:
        with wave.open(io.BytesIO(data),'rb') as w:
            if (w.getframerate(), w.getnchannels(),w.getsampwidth())!=(44100,1,2):
                raise ValueError('unexpected S3 WAV format')
            samples=array.array('h',w.readframes(w.getnframes()))
    except (wave.Error,EOFError) as exc:
        raise ValueError('invalid WAV') from exc
    if sys.byteorder!='little':
        samples.byteswap()
    if len(samples)<=13230 or sum(abs(x)>100 for x in samples)<441:
        raise ValueError('silent or too short S3 response')
    return round(len(samples)/44100,3)
