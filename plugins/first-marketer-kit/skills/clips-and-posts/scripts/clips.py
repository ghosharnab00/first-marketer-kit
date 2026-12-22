#!/usr/bin/env python3
"""talk-clips: cut short, branded question-and-answer clips out of a long recording.

Usage
  python3 clips.py CONFIG.json --prep                 # transcribe, detect pauses, write a readable transcript
  python3 clips.py CONFIG.json --grep "phrase"        # find where a phrase is spoken (timestamps)
  python3 clips.py CONFIG.json --storyboard C2        # 4-frame layout preview for one clip, no video rendered
  python3 clips.py CONFIG.json [C1 C2 ...]            # render all clips, or only the listed ones
  python3 clips.py CONFIG.json --verify               # check card silence and audio sync of rendered clips

Needs: ffmpeg, Pillow, and whisper-cli (whisper.cpp) with a ggml model. numpy is optional (used by --verify).
See SKILL.md for the workflow and references/ for the design and the lessons behind each choice.
"""
import difflib, glob, json, os, re, subprocess, sys, wave
from PIL import Image, ImageDraw, ImageFont

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
XF = 0.5          # crossfade length, seconds. The speaker's first frame is held still for this long.


# ----------------------------------------------------------------------------- config
def load_config(path):
    c = json.load(open(path))
    base = os.path.dirname(os.path.abspath(path))
    c.setdefault('workdir', os.path.join(base, 'work'))
    c.setdefault('out_dir', os.path.join(base, 'clips'))
    c.setdefault('canvas', [1920, 1080])
    c.setdefault('brand', {})
    b = c['brand']
    b.setdefault('navy', '#14122B'); b.setdefault('accent', '#3D4AFE'); b.setdefault('soft', '#C9C6E6')
    b.setdefault('lockup', None)   # optional white-ink PNG logo; without one the brand name is written out
    b.setdefault('name', 'Your company')
    c.setdefault('font', {})
    c.setdefault('text_rules', []); c.setdefault('word_fixes', {})
    c.setdefault('caption_lead', 0.12)
    c['_base'] = base
    os.makedirs(c['workdir'], exist_ok=True); os.makedirs(c['out_dir'], exist_ok=True)
    return c

def rgb(h): h = h.lstrip('#'); return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))

def font_loader(cfg):
    f = cfg['font']
    cands = [f.get('path')] if f.get('path') else []
    cands += ['/System/Library/Fonts/HelveticaNeue.ttc', '/System/Library/Fonts/Supplemental/Arial Bold.ttf']
    path = next((p for p in cands if p and os.path.exists(p)), None)
    if not path: sys.exit('No usable font found. Set "font": {"path": ..., "regular": 0, "bold": 1, "medium": 10} in the config.')
    idx = {'regular': f.get('regular', 0), 'bold': f.get('bold', 1), 'medium': f.get('medium', 10)}
    ttc = path.endswith('.ttc')
    def F(size, weight='bold'):
        return ImageFont.truetype(path, size, index=idx[weight]) if ttc else ImageFont.truetype(path, size)
    return F


# ----------------------------------------------------------------------------- prep: audio, pauses, transcript
def sh(cmd, **kw): return subprocess.run(cmd, capture_output=True, text=True, **kw)

def find_whisper_model(cfg):
    for p in (cfg.get('whisper_model'), os.environ.get('WHISPER_MODEL')):
        if p and os.path.exists(p): return p
    r = sh(['find', os.path.expanduser('~'), '-maxdepth', '6', '-name', 'ggml-*.bin', '-not', '-path', '*/Library/Caches/*'])
    hits = [l for l in r.stdout.split('\n') if l.strip()]
    hits.sort(key=lambda p: (0 if 'small.en' in p else 1 if 'medium' in p else 2, len(p)))
    return hits[0] if hits else None

def parse_subs(path):
    segs = []
    for b in open(path, encoding='utf8').read().replace('\r', '').split('\n\n'):
        m = re.search(r'(\d+):(\d+):([\d.,]+) --> (\d+):(\d+):([\d.,]+)\n(.*)', b, re.S)
        if not m: continue
        f = lambda h, mi, s: int(h) * 3600 + int(mi) * 60 + float(s.replace(',', '.'))
        txt = m.group(7).strip().replace('\n', ' ').replace('…', ' ')
        txt = re.sub(r'^[A-Za-z][A-Za-z .\'-]{0,40}: ', '', txt)      # drop "Speaker Name: " prefixes
        segs.append((f(*m.group(1, 2, 3)), f(*m.group(4, 5, 6)), txt))
    return segs

def prep(cfg, quiet=False):
    w = cfg['workdir']; wav = f'{w}/audio.wav'
    if not os.path.exists(wav):
        print('extracting audio ...'); sh(['ffmpeg', '-v', 'error', '-y', '-i', cfg['source'], '-vn', '-ar', '16000', '-ac', '1', '-c:a', 'pcm_s16le', wav])
    for tag, d in (('d05', 0.05), ('d12', 0.12)):          # fine pauses (word gaps) and phrase pauses
        f = f'{w}/silence_{tag}.txt'
        if not os.path.exists(f):
            print(f'detecting pauses ({tag}) ...')
            r = sh(['ffmpeg', '-hide_banner', '-i', wav, '-af', f'silencedetect=noise=-36dB:d={d}', '-f', 'null', '-'])
            open(f, 'w').write('\n'.join(l for l in r.stderr.split('\n') if 'silence_' in l))
    seg_f = f'{w}/segments.json'
    if not os.path.exists(seg_f):
        if cfg.get('transcript'):
            segs = parse_subs(cfg['transcript'])
        else:
            model = find_whisper_model(cfg)
            if not model: sys.exit('No transcript given and no whisper model found. Set "transcript" or "whisper_model".')
            print('transcribing with whisper (a few minutes for an hour of audio) ...')
            sh(['whisper-cli', '-m', model, '-f', wav, '-osrt', '-t', '8', '-np', '-of', f'{w}/whisper_out'])
            segs = parse_subs(f'{w}/whisper_out.srt')
        json.dump(segs, open(seg_f, 'w'))
    segs = json.load(open(seg_f))
    mm = lambda x: f'{int(x // 60):02d}:{x % 60:05.2f}'
    open(f'{w}/transcript_timed.txt', 'w').write('\n'.join(f'[{mm(s)}] ({s:.1f}s) {t}' for s, e, t in segs))
    if not quiet: print(f'ready: {len(segs)} transcript segments -> {w}/transcript_timed.txt')

def load_runs(path, total):
    sil, cur = [], None
    for l in open(path):
        m = re.search(r'silence_start: ([\d.\-]+)', l)
        if m: cur = float(m.group(1)); continue
        m = re.search(r'silence_end: ([\d.]+)', l)
        if m and cur is not None: sil.append((max(cur, 0), float(m.group(1)))); cur = None
    runs, t = [], 0.0
    for a, b in sil:
        if a > t + 0.05: runs.append((t, a))
        t = b
    if total > t: runs.append((t, total))
    return [r for r in runs if r[1] - r[0] > 0.06]

class Ctx:
    """everything a render needs, loaded once"""
    def __init__(self, cfg):
        self.cfg = cfg; prep(cfg, quiet=True); w = cfg['workdir']
        self.segs = json.load(open(f'{w}/segments.json'))
        wf = wave.open(f'{w}/audio.wav'); self.total = wf.getnframes() / wf.getframerate(); wf.close()
        self.runs_fine = load_runs(f'{w}/silence_d05.txt', self.total)
        self.runs_phrase = load_runs(f'{w}/silence_d12.txt', self.total)
        self.model = find_whisper_model(cfg)
        self.F = font_loader(cfg)


# ----------------------------------------------------------------------------- text tools
norm = lambda t: re.sub(r'[^a-z0-9$%]', '', t.lower())
FILLER = re.compile(r'^(uh|um|er|erm)[,.]?$', re.I)

def clean_tokens(toks):
    out, i = [], 0
    while i < len(toks):
        t = toks[i][0]
        if FILLER.match(t): i += 1; continue
        if norm(t) == 'you' and i + 1 < len(toks) and toks[i + 1][0].lower() in ('know,', 'know.', 'know'): i += 2; continue
        out.append(toks[i]); i += 1
    return out

def dedupe(toks):                                   # "we we find" -> "we find"
    out = []
    for t in toks:
        if out and norm(out[-1][0]) and norm(out[-1][0]) == norm(t[0]): out[-1] = [t[0], out[-1][1], t[2]]
        else: out.append(t)
    return out

def apply_rules(toks, rules):
    """rules: [[pattern, replacement]]. Pattern is lowercase words without punctuation; the replacement keeps the
    original trailing punctuation unless it ends with its own."""
    for pat, rep in rules:
        pt = pat.split(); i = 0
        while i <= len(toks) - len(pt):
            if all(norm(toks[i + k][0]) == norm(pt[k]) for k in range(len(pt))):
                s, e = toks[i][1], toks[i + len(pt) - 1][2]; new = rep.split()
                m_ = re.search(r'[.,?!;:]+$', toks[i + len(pt) - 1][0])
                if new and m_ and not re.search(r'[.,?!;:]$', new[-1]): new[-1] += m_.group(0)
                toks[i:i + len(pt)] = [[nw, s + (e - s) * k / len(new), s + (e - s) * (k + 1) / len(new)] for k, nw in enumerate(new)]
                i += len(new)
            else: i += 1
    return toks

def sentence_case(toks):
    start = True
    for t in toks:
        if start:
            for k, ch in enumerate(t[0]):
                if ch.isalpha(): t[0] = t[0][:k] + ch.upper() + t[0][k + 1:]; break
        start = bool(re.search(r'[.?!]$', t[0])) and not t[0].endswith('...')
    return toks

def fix_word(t, fixes):
    m = re.match(r'^(\W*)([\w\-&]+)(\W*)$', t)
    if not m: return t
    pre, core, post = m.groups()
    return pre + fixes.get(core.lower(), core) + post


# ----------------------------------------------------------------------------- timing: transcript tokens -> real times
def seg_token_times(ctx, i):
    """spread one transcript segment's words over the voiced stretches inside it (pauses get no words)"""
    s_, e_, txt = ctx.segs[i]; toks = txt.split()
    lo, hi = s_ - 0.1, e_ + 0.1
    runs = [(max(a, lo), min(b, hi)) for a, b in ctx.runs_fine if b > lo and a < hi]
    runs = [r for r in runs if r[1] - r[0] > 0.04] or [(s_, e_)]
    V = sum(b - a for a, b in runs); w = [len(norm(t)) + 1.5 for t in toks]; W = sum(w)
    def at(x):
        acc = 0.0
        for a, b in runs:
            if acc + (b - a) >= x: return a + (x - acc)
            acc += b - a
        return runs[-1][1]
    out, cum = [], 0.0
    for t, wi in zip(toks, w): out.append([t, at(cum / W * V), at((cum + wi) / W * V)]); cum += wi
    return out

def run_words(ctx, a, b, work, tag):
    """whisper word times for [a,b], computed on the voiced stretches only (leading silence breaks whisper's timestamps)"""
    if not ctx.model: return []
    runs = [(max(r0, a), min(r1, b)) for r0, r1 in ctx.runs_phrase if r1 > a and r0 < b and min(r1, b) - max(r0, a) > 0.08]
    wf = wave.open(f'{ctx.cfg["workdir"]}/audio.wav'); sr = wf.getframerate()
    data, mapping, pos = bytearray(), [], 0.0; GAP = 0.30; gap = bytes(int(GAP * sr) * 2)
    for s_, e_ in runs:
        s0 = max(s_ - 0.03, 0.0); e0 = e_ + 0.03
        wf.setpos(int(s0 * sr)); fr = wf.readframes(int((e0 - s0) * sr))
        mapping.append((pos, pos + (e0 - s0), s0)); data += fr + gap; pos += (e0 - s0) + GAP
    wf.close()
    path = f'{work}/comp_{tag}'
    o = wave.open(path + '.wav', 'wb'); o.setnchannels(1); o.setsampwidth(2); o.setframerate(sr); o.writeframes(bytes(data)); o.close()
    sh(['whisper-cli', '-m', ctx.model, '-f', path + '.wav', '-ojf', '-ml', '1', '-sow', '-t', '8', '-np', '-of', path])
    d = json.load(open(path + '.json'))['transcription']; ws = []
    def toabs(x):
        for cs, ce, s0 in mapping:
            if x < ce: return s0 + max(x - cs, 0.0)
        return mapping[-1][2] + (mapping[-1][1] - mapping[-1][0])
    for e in d:
        t = e['text']
        if not t.strip(): continue
        w = [t.strip(), toabs(e['offsets']['from'] / 1000), toabs(e['offsets']['to'] / 1000)]
        if t.startswith(' ') or not ws: ws.append(w)
        else: ws[-1][0] += t.strip(); ws[-1][2] = w[2]
    return ws

def refine_times(ctx, toks, a, b, work, tag):
    fw = run_words(ctx, a, b, work, tag)
    if not fw: return toks, 0
    sm = difflib.SequenceMatcher(None, [norm(t[0]) for t in toks], [norm(w[0]) for w in fw], autojunk=False)
    times = [None] * len(toks)
    for blk in sm.get_matching_blocks():
        for k in range(blk.size):
            if norm(toks[blk.a + k][0]): times[blk.a + k] = (fw[blk.b + k][1], fw[blk.b + k][2])
    n, i = len(toks), 0
    while i < n:
        if times[i] is None:
            j = i
            while j < n and times[j] is None: j += 1
            left = times[i - 1][1] if i > 0 else toks[i][1]; right = times[j][0] if j < n else toks[n - 1][2]; cnt = j - i
            for k in range(cnt): times[i + k] = (left + (right - left) * k / cnt, left + (right - left) * (k + 1) / cnt)
            i = j
        else: i += 1
    return [[t[0], x[0], x[1]] for t, x in zip(toks, times)], sum(1 for x in times if x)

def all_tokens(ctx, lo, hi):
    T = []
    for i, (s_, e_, _) in enumerate(ctx.segs):
        if e_ >= lo and s_ <= hi: T += seg_token_times(ctx, i)
    return T

def find_phrase(T, phrase, near=None, first=False):
    pt = [norm(x) for x in phrase.split()]
    hits = [i for i in range(len(T) - len(pt) + 1) if all(norm(T[i + k][0]) == pt[k] for k in range(len(pt)))]
    if not hits: sys.exit(f'phrase not found: {phrase!r} (run --grep to see how it was transcribed)')
    if first: return hits[0]
    if near is None and len(hits) > 1: sys.exit(f'phrase {phrase!r} occurs {len(hits)} times; add "near" (seconds) to the part')
    return min(hits, key=lambda i: abs(T[i][1] - near)) if near is not None else hits[0]

def resolve_part(ctx, part, work, tag):
    near = part.get('near'); lo, hi = ((near - 15, near + 400) if near is not None else (0, ctx.total))
    if 'span' in part: lo, hi = part['span'][0] - 15, part['span'][1] + 15
    T = all_tokens(ctx, lo, hi)
    i0 = find_phrase(T, part['first'], near)
    last = part['last'].split()
    j = find_phrase(T[i0:], part['last'], None, first=True) + i0
    i1 = j + len(last) - 1
    ts, te = T[i0][1], T[i1][2]
    ons = [a for a, b in ctx.runs_fine if ts - 0.7 <= a <= ts + 0.15]
    a = (min(ons, key=lambda x: abs(x - ts)) - 0.07) if ons else ts - 0.10
    offs = [b for a_, b in ctx.runs_fine if te - 0.15 <= b <= te + 0.7]
    b = (min(offs, key=lambda x: abs(x - te)) + 0.12) if offs else te + 0.20
    a -= part.get('pre', 0.0); b += part.get('post', 0.0)
    if 'a_abs' in part: a = part['a_abs']
    nxt = [a_ for a_, b_ in ctx.runs_fine if a_ > te + 0.05]
    if nxt and nxt[0] - 0.02 > te: b = min(b, nxt[0] - 0.02)
    toks, matched = refine_times(ctx, [list(x) for x in T[i0:i1 + 1]], a, b, work, tag)
    print(f'  {tag}: {a:.2f}-{b:.2f}s, {matched}/{len(toks)} words timed from audio', flush=True)
    return a, b, toks


# ----------------------------------------------------------------------------- drawing
def spaced(d, xy, text, font, fill, sp):
    x, y = xy
    for ch in text: d.text((x, y), ch, font=font, fill=fill); x += d.textlength(ch, font=font) + sp

def lockup(ctx, height):
    cfg = ctx.cfg
    if not cfg['brand']['lockup']:
        font = ctx.F(round(height * 0.62))
        width = round(ImageDraw.Draw(Image.new('RGBA', (1, 1))).textlength(cfg['brand']['name'], font=font)) + 4
        im = Image.new('RGBA', (width, height), (0, 0, 0, 0))
        ImageDraw.Draw(im).text((2, height // 2), cfg['brand']['name'], font=font, fill=(255, 255, 255, 255), anchor='lm')
        return im
    im = Image.open(cfg['brand']['lockup']).convert('RGBA')
    return im.resize((round(im.width * height / im.height), height), Image.LANCZOS)

def make_card(ctx, q, path):
    cfg = ctx.cfg; F = ctx.F; W, H = cfg['canvas']; B = cfg['brand']
    im = Image.new('RGB', (W, H), rgb(B['navy'])); d = ImageDraw.Draw(im)
    lk = lockup(ctx, 96); im.paste(lk, (96, 70), lk)
    f = F(84); lines, cur = [], ''
    for w in q.split():
        t = (cur + ' ' + w).strip()
        if d.textlength(t, font=f) <= 1500: cur = t
        else: lines.append(cur); cur = w
    lines.append(cur); lh = 104; y0 = (H - len(lines) * lh) // 2 + 30
    d.rectangle((96, y0 - 110, 156, y0 - 104), fill=rgb(B['accent']))
    spaced(d, (96, y0 - 82), B.get('label', 'THE QUESTION'), F(28), rgb(B['soft']), 4)
    y = y0
    for ln in lines: d.text((96, y), ln, font=f, fill=(255, 255, 255)); y += lh
    im.save(path)

def make_lowerthird(ctx, name, title, path):
    F = ctx.F; W, H = ctx.cfg['canvas']; B = ctx.cfg['brand']
    im = Image.new('RGBA', (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(im); fn, ft = F(46), F(30, 'regular')
    wbox = int(max(d.textlength(name, font=fn), d.textlength(title, font=ft)) + 96); x0, y0, y1 = 80, 800, 920
    box = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(box).rounded_rectangle((x0, y0, x0 + wbox, y1), radius=12, fill=rgb(B['navy']) + (215,))
    im.alpha_composite(box); d = ImageDraw.Draw(im)
    d.rectangle((x0, y0 + 14, x0 + 6, y1 - 14), fill=rgb(B['accent']))
    d.text((x0 + 36, y0 + 14), name, font=fn, fill=(255, 255, 255)); d.text((x0 + 36, y0 + 72), title, font=ft, fill=rgb(B['soft']))
    im.save(path)

def make_pill(ctx, path):
    lk = lockup(ctx, 52); pad = 20; im = Image.new('RGBA', (lk.width + 2 * pad, lk.height + 2 * pad), (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle((0, 0, im.width - 1, im.height - 1), radius=14, fill=rgb(ctx.cfg['brand']['navy']) + (225,))
    im.alpha_composite(lk, (pad, pad)); im.save(path)

def chunk(ws):
    chunks, cur = [], []
    for i, w in enumerate(ws):
        cur.append(w); t = w[0]; n = len(cur); gap = (ws[i + 1][1] - w[2]) if i + 1 < len(ws) else 99
        if n >= 10 or (re.search(r'[.?!]$', t) and n >= 4) or (re.search(r'[,;:]$', t) and n >= 6) or (gap > 0.7 and n >= 3):
            chunks.append(cur); cur = []
    if cur: chunks.append(cur)
    out = []
    for c in chunks:
        if out and len(c) <= 2 and not re.search(r'[.?!]$', out[-1][-1][0]): out[-1] += c
        else: out.append(c)
    return out

def make_subs(ctx, tl, dur, tmp):
    """small movie-style subtitles: white, thin outline, bottom centre, at most two balanced lines"""
    W, H = ctx.cfg['canvas']; f = ctx.F(46, 'medium'); d0 = ImageDraw.Draw(Image.new('RGBA', (10, 10)))
    chunks = chunk(tl); files = []
    for ci, c in enumerate(chunks):
        text = ' '.join(w[0] for w in c); ws_ = text.split()
        lines = [text] if d0.textlength(text, font=f) <= 1180 else None
        if lines is None:
            best = None
            for k in range(1, len(ws_)):
                l1, l2 = ' '.join(ws_[:k]), ' '.join(ws_[k:]); m_ = max(d0.textlength(l1, font=f), d0.textlength(l2, font=f))
                if best is None or m_ < best[0]: best = (m_, [l1, l2])
            lines = best[1]
        im = Image.new('RGBA', (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(im); lh = 58; y = 1000 - (len(lines) - 1) * lh
        for ln in lines:
            x = (W - d.textlength(ln, font=f)) / 2
            d.text((x + 2, y + 3), ln, font=f, fill=(0, 0, 0, 140), stroke_width=3, stroke_fill=(0, 0, 0, 140))
            d.text((x, y), ln, font=f, fill=(255, 255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0, 255)); y += lh
        p = f'{tmp}/sub_{ci:03d}.png'; im.save(p)
        start = 0.0 if ci == 0 else c[0][1]; end = chunks[ci + 1][0][1] if ci + 1 < len(chunks) else dur
        files.append((p, start, min(end, start + 4.5), text))
    return files

def srt_time(t):
    ms = int(round(t * 1000)); h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
    return f'{h:02d}:{m:02d}:{s:02d},{ms:03d}'


# ----------------------------------------------------------------------------- render one clip
def speaker_crop(cfg, key):
    return cfg['speakers'][key].get('crop')            # [x, y, w, h] in source pixels, or null for the full frame

def build_clip(ctx, clip):
    cfg = ctx.cfg; cid = clip['id']; sp = cfg['speakers'][clip['speaker']]; W, H = cfg['canvas']
    work = f'{cfg["workdir"]}/{cid}'; os.makedirs(work, exist_ok=True)
    tl, off, parts = [], 0.0, []
    for pi, part in enumerate(clip['parts']):
        a, b, raw = resolve_part(ctx, part, work, f'{cid}.{pi}'); parts.append((a, b))
        toks = sentence_case(apply_rules(dedupe(clean_tokens(raw)), cfg['text_rules']))
        for w in toks:
            tl.append([fix_word(w[0], cfg['word_fixes']), max(w[1] - a + off - cfg['caption_lead'], off), min(w[2] - a + off - cfg['caption_lead'], off + (b - a))])
        off += b - a
    dur = off; q = clip['question']
    card_dur = min(1.9 + 0.014 * len(q), 2.8)
    make_card(ctx, q, f'{work}/card.png'); make_lowerthird(ctx, sp['name'], sp['title'], f'{work}/lt.png'); make_pill(ctx, f'{work}/pill.png')
    subs = make_subs(ctx, tl, dur, work)
    blank = f'{work}/blank.png'; Image.new('RGBA', (W, H), (0, 0, 0, 0)).save(blank)
    with open(f'{work}/subs.txt', 'w') as fh:
        t = 0.0
        for p, s_, e_, _ in subs:
            s_ += XF; e_ += XF
            if s_ > t + 0.01: fh.write(f"file '{blank}'\nduration {s_ - t:.3f}\n")
            fh.write(f"file '{p}'\nduration {max(e_ - s_, 0.05):.3f}\n"); t = e_
        fh.write(f"file '{blank}'\nduration {max(dur + XF - t, 0.05) + 1:.3f}\nfile '{blank}'\n")
    with open(f'{cfg["out_dir"]}/{cid}.srt', 'w') as fh:                     # timed to the finished video, card included
        for i, (p, s_, e_, text) in enumerate(subs, 1):
            fh.write(f'{i}\n{srt_time(s_ + card_dur)} --> {srt_time(e_ + card_dur)}\n{text}\n\n')
    crop = speaker_crop(cfg, clip['speaker'])
    vf = (f'crop={crop[2]}:{crop[3]}:{crop[0]}:{crop[1]},' if crop else '') + f'scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H},unsharp=5:5:0.6:5:5:0,setsar=1,fps=25'
    args = ['ffmpeg', '-v', 'error', '-y']
    for a, b in parts: args += ['-ss', f'{a:.3f}', '-t', f'{b - a:.3f}', '-i', cfg['source']]
    n = len(parts)
    args += ['-loop', '1', '-framerate', '25', '-t', f'{card_dur:.3f}', '-i', f'{work}/card.png', '-f', 'concat', '-safe', '0', '-i', f'{work}/subs.txt',
             '-loop', '1', '-framerate', '25', '-t', f'{dur + XF:.3f}', '-i', f'{work}/lt.png', '-loop', '1', '-framerate', '25', '-t', f'{dur + XF:.3f}', '-i', f'{work}/pill.png',
             '-f', 'lavfi', '-t', f'{card_dur:.3f}', '-i', 'anullsrc=r=48000:cl=stereo']
    fc = []
    for i in range(n): fc += [f'[{i}:v]{vf}[v{i}]', f'[{i}:a]aresample=48000,asetpts=PTS-STARTPTS[a{i}]']
    if n > 1: fc.append(''.join(f'[v{i}][a{i}]' for i in range(n)) + f'concat=n={n}:v=1:a=1[vv][aa]')
    else: fc += ['[v0]null[vv]', '[a0]anull[aa]']
    ic, isb, ilt, ipl, isil = n, n + 1, n + 2, n + 3, n + 4
    fc += [f'[{ilt}:v]format=rgba,fade=t=in:st={XF + 0.6:.2f}:d=0.4:alpha=1,fade=t=out:st={XF + 4.6:.2f}:d=0.4:alpha=1[ltf]',
           f'[vv]tpad=start_duration={XF}:start_mode=clone[vvp]',                    # hold the first frame while the card dissolves
           f'[vvp][{isb}:v]overlay=0:0:eof_action=pass[o1]', '[o1][ltf]overlay=0:0:eof_action=pass[o2]',
           f'[o2][{ipl}:v]overlay=W-w-60:50:eof_action=pass,format=yuv420p,fps=25[main]',
           f'[{ic}:v]format=yuv420p,fade=t=in:st=0:d=0.6,fps=25[cardv]',
           f'[cardv][main]xfade=transition=fade:duration={XF}:offset={card_dur - XF:.3f}[vout]',
           f'[aa]afade=t=in:d=0.06,afade=t=out:st={dur - 0.18:.3f}:d=0.18,loudnorm=I=-16:TP=-1.5:LRA=11,aformat=sample_rates=48000:channel_layouts=stereo[aln]',
           f'[{isil}:a]aformat=sample_rates=48000:channel_layouts=stereo[sil]', '[sil][aln]concat=n=2:v=0:a=1[aout]']   # silent card, then the voice
    total = card_dur + dur
    out = f'{cfg["out_dir"]}/{cid}_{clip.get("slug", "clip")}.mp4'
    args += ['-filter_complex', ';'.join(fc), '-map', '[vout]', '-map', '[aout]', '-t', f'{total:.3f}', '-c:v', 'libx264', '-preset', 'slow', '-crf', '17',
             '-pix_fmt', 'yuv420p', '-r', '25', '-c:a', 'aac', '-b:a', '160k', '-ar', '48000', '-movflags', '+faststart', out]
    r = subprocess.run(args, capture_output=True, text=True)
    if r.returncode: sys.exit('ffmpeg failed:\n' + r.stderr[-1500:])
    return out, total, card_dur, parts


# ----------------------------------------------------------------------------- storyboard (no video rendered)
def storyboard(ctx, clip):
    cfg = ctx.cfg; W, H = cfg['canvas']; work = f'{cfg["workdir"]}/{clip["id"]}'; os.makedirs(work, exist_ok=True)
    a, b, raw = resolve_part(ctx, clip['parts'][0], work, f'{clip["id"]}.sb')
    t = a + min(6.0, (b - a) / 2)
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-ss', f'{t:.2f}', '-i', cfg['source'], '-frames:v', '1', f'{work}/frame.png'], check=True)
    crop = speaker_crop(cfg, clip['speaker']); src = Image.open(f'{work}/frame.png').convert('RGB')
    if crop: src = src.crop((crop[0], crop[1], crop[0] + crop[2], crop[1] + crop[3]))
    src = src.resize((W, H), Image.LANCZOS) if abs(src.width / src.height - W / H) < 0.02 else src.resize((W, round(src.height * W / src.width)), Image.LANCZOS).crop((0, 0, W, H))
    sp = cfg['speakers'][clip['speaker']]
    make_card(ctx, clip['question'], f'{work}/card.png'); make_lowerthird(ctx, sp['name'], sp['title'], f'{work}/lt.png'); make_pill(ctx, f'{work}/pill.png')
    card = Image.open(f'{work}/card.png').convert('RGB'); pill = Image.open(f'{work}/pill.png')
    f3 = src.convert('RGBA'); f3.alpha_composite(Image.open(f'{work}/lt.png')); f3.alpha_composite(pill, (W - pill.width - 60, 50))
    sample = [[w[0], i * 0.3, i * 0.3 + 0.3] for i, w in enumerate(raw[:9])]
    files = make_subs(ctx, sample, 4.0, work); f4 = src.convert('RGBA'); f4.alpha_composite(Image.open(files[0][0])); f4.alpha_composite(pill, (W - pill.width - 60, 50))
    f2 = Image.blend(card, src, 0.5).convert('RGBA'); f2.alpha_composite(pill, (W - pill.width - 60, 50))
    labels = [('1  QUESTION CARD (about 2.5s, silent)', 'One-line question, brand lockup.'), ('2  CROSSFADE (0.5s)', 'Card dissolves into the speaker. Voice starts after this.'),
              ('3  NAME AND TITLE (first ~5s)', 'Box fades in bottom left, then out.'), ('4  SUBTITLES (rest of clip)', 'Small white movie-style, bottom centre, max 2 lines.')]
    F = ctx.F; tw, th, pad, lab = 900, 506, 40, 110
    sheet = Image.new('RGB', (2 * tw + 3 * pad, 2 * (th + lab) + 2 * pad + 90), (244, 244, 250)); d = ImageDraw.Draw(sheet)
    d.text((pad, 24), f'Layout preview, clip {clip["id"]}: {clip["question"]}', font=F(34), fill=(13, 29, 66))
    for i, (im, (t1, t2)) in enumerate(zip([card.convert('RGBA'), f2, f3, f4], labels)):
        x = pad + (i % 2) * (tw + pad); y = 100 + (i // 2) * (th + lab + pad)
        sheet.paste(im.convert('RGB').resize((tw, th), Image.LANCZOS), (x, y)); d.text((x, y + th + 12), t1, font=F(24), fill=(94, 99, 235)); d.text((x, y + th + 48), t2, font=F(26, 'regular'), fill=(82, 93, 121))
    out = f'{cfg["out_dir"]}/STORYBOARD_{clip["id"]}.png'; sheet.save(out); print('storyboard ->', out)


# ----------------------------------------------------------------------------- verify
def verify(ctx):
    try: import numpy as np
    except ImportError: sys.exit('--verify needs numpy (pip install numpy)')
    cfg = ctx.cfg
    def pcm(args): return np.frombuffer(subprocess.run(['ffmpeg', '-v', 'error'] + args + ['-vn', '-ac', '1', '-ar', '16000', '-f', 'f32le', '-'], capture_output=True).stdout, dtype=np.float32)
    info = json.load(open(f'{cfg["workdir"]}/render_info.json')) if os.path.exists(f'{cfg["workdir"]}/render_info.json') else {}
    ok_all = True
    for clip in cfg['clips']:
        cid = clip['id']; info_c = info.get(cid)
        files = glob.glob(f'{cfg["out_dir"]}/{cid}_*.mp4')
        if not files or not info_c: print(cid, 'not rendered'); continue
        f = files[0]; cd = info_c['card_dur']; a0 = info_c['start']
        card = pcm(['-t', f'{cd - 0.05:.2f}', '-i', f]); lvl = 20 * np.log10(np.abs(card).max() + 1e-9)
        fa = pcm(['-ss', f'{cd:.3f}', '-t', '10', '-i', f]); sa = pcm(['-ss', f'{a0:.3f}', '-t', '10', '-i', cfg['source']])
        n = min(len(fa), len(sa)); ef, es = np.abs(fa[:n]), np.abs(sa[:n]); best = None
        for lag in range(-3200, 3201, 40):
            c = np.dot(ef[lag:], es[:n - lag]) if lag >= 0 else np.dot(ef[:n + lag], es[-lag:])
            if best is None or c > best[0]: best = (c, lag)
        off_ms = best[1] / 16; good = lvl < -80 and abs(off_ms) < 40; ok_all &= good
        d = float(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', f]))
        print(f'{cid}  {d:5.1f}s  card silent: {lvl < -80}  audio offset vs source: {off_ms:.0f} ms  {"OK" if good else "CHECK"}')
    print('ALL OK' if ok_all else 'SOME CLIPS NEED A LOOK')


# ----------------------------------------------------------------------------- main
def main():
    if len(sys.argv) < 2: print(__doc__); return
    cfg = load_config(sys.argv[1]); rest = sys.argv[2:]
    if '--prep' in rest: prep(cfg); return
    ctx = Ctx(cfg)
    if '--grep' in rest:
        q = norm(rest[rest.index('--grep') + 1])
        for s, e, t in ctx.segs:
            if q in norm(t): print(f'[{int(s // 60):02d}:{s % 60:05.2f}] ({s:.1f}s) {t}')
        return
    if '--verify' in rest: verify(ctx); return
    if '--storyboard' in rest:
        cid = rest[rest.index('--storyboard') + 1]; storyboard(ctx, next(c for c in cfg['clips'] if c['id'] == cid)); return
    only = [r for r in rest if not r.startswith('--')]
    info_f = f'{cfg["workdir"]}/render_info.json'; info = json.load(open(info_f)) if os.path.exists(info_f) else {}
    for clip in cfg['clips']:
        if only and clip['id'] not in only: continue
        out, total, cd, parts = build_clip(ctx, clip)
        info[clip['id']] = {'card_dur': cd, 'start': parts[0][0], 'total': total}; json.dump(info, open(info_f, 'w'))
        print(f'{clip["id"]}  {total:.1f}s  {os.path.getsize(out) / 1e6:.1f} MB  {out}', flush=True)

if __name__ == '__main__': main()
