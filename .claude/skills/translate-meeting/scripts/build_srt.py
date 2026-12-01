# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Segments (from transcribe.py) + translations -> timed SRT, and checks on the result.

    uv run build_srt.py prep  segments.jsonl [fathom_transcript.txt]   -> lines.tsv   (N, speaker, max_chars, source text)
    uv run build_srt.py build segments.jsonl lines.tsv translated.tsv out.srt
    uv run build_srt.py check segments.jsonl out.srt [fathom_transcript.txt]   (exit 1 on hard failures)
    uv run build_srt.py                                                 (self-check)

translated.tsv: "N<TAB>translated text", one line per N in lines.tsv.
Fathom transcript lines look like "[MM:SS](link) Speaker Name: text"; used for speaker names and a sync
check only, never for timing (the recording can be offset from Fathom's clock).
"""
import bisect, difflib, json, math, re, sys, textwrap
from collections import Counter
from pathlib import Path

FATHOM = re.compile(r'^\[([\d:]+)\]\([^)]*\)\s*([^:]+):(.*)$')
LINE, MAX_LINES, MIN_DUR, MAX_DUR, MAX_CPS = 42, 2, 1.0, 7.0, 17   # Netflix timed-text rules (Latin script)
WORD_GAP = 0.3     # words closer than this form one speech region
SWALLOW_GAP = 8.0  # a gap this long inside one segment = it swallowed unrelated speech/silence


def ts(x):
    ms = int(round(x * 1000))
    return f"{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02},{ms%1000:03}"


def parse_ts(s):
    h, m, r = s.split(':')
    return int(h) * 3600 + int(m) * 60 + float(r.replace(',', '.'))


def secs(t):
    s = 0
    for p in t.split(':'):
        s = s * 60 + int(p)
    return s


def words(t):
    return re.findall(r"\w+", t.lower())


def load_jsonl(p):
    return [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]


def load_fathom(p):
    return [(secs(m[1]), m[2].strip(), m[3]) for m in map(FATHOM.match, open(p, encoding="utf-8")) if m]


# ---------- speakers ----------

def speakers_by_text(segs, turns):
    """Align segment words to Fathom words (robust to offsets/cuts); majority speaker per segment."""
    fw, fspk = [], []
    for who, text in turns:
        for w in words(text):
            fw.append(w); fspk.append(who)
    ww, wseg = [], []
    for i, s in enumerate(segs):
        for w in words(s["text"]):
            ww.append(w); wseg.append(i)
    votes = [Counter() for _ in segs]
    for a, b, n in difflib.SequenceMatcher(None, fw, ww).get_matching_blocks():
        for k in range(n):
            votes[wseg[b + k]][fspk[a + k]] += 1
    out, prev = [], turns[0][0]
    for v in votes:
        prev = v.most_common(1)[0][0] if v else prev
        out.append(prev)
    return out


# ---------- timing + layout ----------

def regions(seg, speech=()):
    """Where speech actually happens inside a segment: word spans, else VAD regions, else the window."""
    start, end = seg["start"], seg["end"]
    regs = []
    for s, e, _ in seg.get("words") or []:
        if e <= s:
            continue
        if regs and s - regs[-1][1] < WORD_GAP:
            regs[-1][1] = max(regs[-1][1], e)
        else:
            regs.append([s, e])
    if not regs:
        regs = [[max(x, start), min(y, end)] for x, y in speech if y > start and x < end]
    regs = [r for r in regs if r[1] - r[0] > 0.05] or [[start, end]]
    blocks = [[regs[0]]]
    for r in regs[1:]:
        (blocks[-1].append(r) if r[0] - blocks[-1][-1][1] <= SWALLOW_GAP else blocks.append([r]))
    return max(blocks, key=lambda bl: sum(b - a for a, b in bl))


def layout(text, talk):
    """Split text into cues of <= 2 balanced lines of <= 42 chars, enough cues to keep each <= 7 s."""
    if len(text) <= LINE and talk <= MAX_DUR:
        return [text]
    n_max = max(1, len(text.split()) // 2)            # never so many cues that they become single words
    n = min(max(math.ceil(len(textwrap.wrap(text, LINE)) / MAX_LINES), math.ceil(talk / MAX_DUR), 1), n_max)
    while True:
        parts = _split(text, n)
        total = sum(map(len, parts))
        if n >= n_max or max(map(len, parts)) / total * talk <= MAX_DUR:   # time is shared by character count
            return parts
        n += 1


def _split(text, n):
    """Text -> about n cues of <= 2 lines, line width balanced so no cue ends up nearly empty."""
    for width in range(max(10, math.ceil(len(text) / (n * MAX_LINES))), LINE + 1):
        lines = textwrap.wrap(text, width)
        if len(lines) <= n * MAX_LINES:
            break
    else:
        lines = textwrap.wrap(text, LINE)
    per = min(MAX_LINES, math.ceil(len(lines) / math.ceil(len(lines) / MAX_LINES)))
    return ["\n".join(lines[k:k + per]) for k in range(0, len(lines), per)] or [""]


def cues(segs, texts, spk, speech=()):
    out, prev = [], None
    for seg, text, who in zip(segs, texts, spk):
        regs = regions(seg, speech)
        talk = sum(b - a for a, b in regs)

        def at(f):  # fraction of the text -> time, walking only through speech
            left = f * talk
            for a, b in regs:
                if left <= b - a:
                    return a + left
                left -= b - a
            return regs[-1][1]

        if who and who != prev:
            text = f"{who.split()[0]}: {text}"
        prev = who
        parts = layout(text, talk)
        total, done = sum(map(len, parts)) or 1, 0
        for p in parts:
            a = at(done / total)
            done += len(p)
            out.append([a, at(done / total), p])
    for i, c in enumerate(out):  # hold long enough to read (into the following pause), never overlap the next cue
        nxt = out[i + 1][0] if i + 1 < len(out) else c[1] + 2
        need = max(MIN_DUR, len(c[2].replace("\n", " ")) / MAX_CPS)
        c[1] = min(max(c[1], c[0] + min(need, MAX_DUR)), nxt)
    return out


def to_srt(cs):
    return "\n".join(f"{n}\n{ts(a)} --> {ts(b)}\n{t}\n" for n, (a, b, t) in enumerate(cs, 1))


def read_srt(p):
    return [(parse_ts(a), parse_ts(b), t) for a, b, t in
            re.findall(r'(\S+) --> (\S+)\n(.*?)(?:\n\n|\n*$)', open(p, encoding="utf-8").read(), re.S)]


# ---------- checks ----------

def fathom_sync(cue_starts, turn_times):
    """Best constant offset (Fathom = video + off) and how many Fathom turns have a cue start within 2 s."""
    cue_starts = sorted(cue_starts)
    span = cue_starts[-1] + 5   # only Fathom turns inside the video count (the recording may be a part)

    def gap(x):
        i = bisect.bisect_left(cue_starts, x)
        return min(abs(x - cue_starts[j]) for j in (i - 1, i) if 0 <= j < len(cue_starts))

    best = None
    for k in range(-1200, 1201):          # -600..600 s, 0.5 s steps
        off = k / 2
        g = [gap(t - off) for t in turn_times if 0 <= t - off <= span]
        if not g:
            continue
        score = (sum(x < 1.5 for x in g), -sum(x for x in g if x < 1.5))
        if best is None or score > best[0]:
            best = (score, off, g)
    _, off, g = best
    g.sort()
    return off, sum(x <= 2 for x in g) / len(g), g[len(g) // 2]


def uncovered_speech(speech, cs, min_len=2.0):
    """VAD speech regions longer than min_len with no subtitle on screen at all."""
    return [(a, b) for a, b in speech if b - a > min_len and not any(x < b and y > a for x, y, _ in cs)]


def check(segs, cs, speech, fathom=None):
    hard, soft = [], []
    miss = uncovered_speech(speech, cs)
    if miss:
        hard.append(f"{len(miss)} speech regions >2s have no subtitle (Whisper skipped them?): "
                    + ", ".join(f"{ts(a)}-{ts(b)}" for a, b in miss[:8]))
    long_ = [c for c in cs if c[1] - c[0] > MAX_DUR + 0.05]
    fast = [c for c in cs if len(c[2].replace("\n", " ")) / max(c[1] - c[0], 0.01) > MAX_CPS]
    orphans = [c for c in cs if len(c[2].split()) == 1 and c[2][:1].islower()]
    if long_: soft.append(f"{len(long_)} cues longer than {MAX_DUR}s")
    if fast: soft.append(f"{len(fast)} cues faster than {MAX_CPS} chars/s (fast speech; usually fine)")
    if orphans: soft.append(f"{len(orphans)} single-word cues")
    report = [f"{len(cs)} cues"]
    if fathom:
        off, within, med = fathom_sync([c[0] for c in cs], [t for t, _, _ in fathom])
        report.append(f"Fathom offset {off:+.1f}s; {within:.0%} of Fathom speaker turns have a cue within 2s; median gap {med:.2f}s")
        if within < 0.8:
            hard.append(f"only {within:.0%} of Fathom turns line up with a cue (expect >=90%)")
    return report, hard, soft


# ---------- self-check ----------

def selftest():
    t = [("A", "guten morgen wie geht es dir heute"), ("B", "mir geht es sehr gut danke der nachfrage")]
    sg = [{"text": "Guten Morgen, wie geht"}, {"text": "es dir heute? Mir geht es"}, {"text": "sehr gut, danke."}, {"text": "hm"}]
    assert speakers_by_text(sg, t) == ["A", "A", "B", "B"]

    # Segment window 0-48 s, but the words are at 35.7-48 s (Whisper swallowed the silence): cue starts at 35.7
    seg = {"start": 0, "end": 48, "words": [[35.7, 36.2, "Hello"], [36.3, 37.0, "there."]]}
    c = cues([seg], ["Hello there."], ["Kathrin"])
    assert abs(c[0][0] - 35.7) < 1e-6 and c[0][2] == "Kathrin: Hello there.", c
    # No words: fall back to VAD regions; a >8 s gap keeps the biggest block, not someone's earlier speech
    c = cues([{"start": 0, "end": 48}], ["Hello."], [""], speech=[(0.1, 1.4), (35.7, 48)])
    assert c[0][0] == 35.7 and c[0][2] == "Hello.", c

    # Layout: <= 2 lines of <= 42 chars, no single-word leftovers, <= 7 s per cue
    long_text = ("and when she comes to the first appointment she can just sign everything that may be "
                 "signed digitally and then we have the whole recovery")
    for talk in (6, 20):
        parts = layout(long_text, talk)
        assert all(len(p.split("\n")) <= 2 and all(len(l) <= LINE for l in p.split("\n")) for p in parts), parts
        assert all(len(p.split()) > 1 for p in parts), parts
        assert len(parts) >= math.ceil(talk / MAX_DUR), parts
    cs = cues([{"start": 0, "end": 20, "words": [[0, 20, "x"]]}], [long_text], [""])
    assert all(b - a <= MAX_DUR + 1e-6 for a, b, _ in cs), cs

    # Min duration and no overlap
    cs = cues([{"start": 0, "end": 0.3}, {"start": 0.8, "end": 2}], ["Yes.", "Okay then."], ["A", "A"])
    assert cs[0][1] == 0.8 and cs[1][2] == "Okay then.", cs
    # Fast speech followed by a pause: held on screen long enough to read (34 chars / 17 cps = 2 s), start unchanged
    cs = cues([{"start": 5, "end": 6}, {"start": 20, "end": 21}], ["We need the export for the advisor.", "Yes."], ["", ""])
    assert cs[0][0] == 5 and abs(cs[0][1] - (5 + 35 / MAX_CPS)) < 1e-6, cs

    # Checks: uncovered speech is a hard failure; Fathom offset is found
    assert uncovered_speech([(0, 1), (10, 14)], [(0, 1, "x")]) == [(10, 14)]
    off, within, _ = fathom_sync([0, 10, 20, 31], [300, 310, 320, 331])
    assert off == 300 and within == 1.0
    # Recording is only part of the meeting: Fathom turns after the video's end don't count against it
    off, within, _ = fathom_sync([0, 10, 20, 31], [300, 310, 320, 331, 900, 1500, 2000])
    assert off == 300 and within == 1.0, (off, within)
    assert to_srt([[0, 1.5, "Hi"]]) == "1\n00:00:00,000 --> 00:00:01,500\nHi\n"
    print("ok")


def main(argv):
    if len(argv) == 1:
        return selftest()
    cmd = argv[1]
    if cmd == "prep":
        segs = load_jsonl(argv[2])
        spk = speakers_by_text(segs, [(w, t) for _, w, t in load_fathom(argv[3])]) if len(argv) > 3 else [""] * len(segs)
        speech_p = Path(argv[2]).with_name("speech.json")
        speech = json.loads(speech_p.read_text()) if speech_p.exists() else ()
        # character budget = what a viewer can read while the line is spoken (17 chars/s); translators condense to it
        budget = [max(12, int(sum(b - a for a, b in regions(s, speech)) * MAX_CPS)) for s in segs]
        out = Path(argv[2]).with_name("lines.tsv")
        out.write_text("".join(f"{i}\t{w}\t{m}\t{s['text']}\n" for i, (s, w, m) in enumerate(zip(segs, spk, budget), 1)),
                       encoding="utf-8")
        print(f"wrote {out} ({len(segs)} lines)", dict(Counter(spk)))
    elif cmd == "build":
        segs = load_jsonl(argv[2])
        spk = [l.rstrip("\n").split("\t")[1] for l in open(argv[3], encoding="utf-8") if l.strip()]
        tr = {}
        for l in open(argv[4], encoding="utf-8"):
            if "\t" in l:
                n, t = l.rstrip("\n").split("\t", 1)
                tr[int(n)] = t.split("\t")[-1].strip()   # tolerate "N<TAB>speaker<TAB>text"
        missing = [i for i in range(1, len(segs) + 1) if not tr.get(i)]
        assert not missing, f"missing/empty translations for lines {missing[:20]}"
        speech_p = Path(argv[2]).with_name("speech.json")
        speech = json.loads(speech_p.read_text()) if speech_p.exists() else ()
        cs = cues(segs, [tr[i] for i in range(1, len(segs) + 1)], spk, speech)
        Path(argv[5]).write_text(to_srt(cs), encoding="utf-8")
        print(f"wrote {argv[5]} ({len(cs)} cues)")
    elif cmd == "check":
        segs = load_jsonl(argv[2])
        speech_p = Path(argv[2]).with_name("speech.json")
        speech = json.loads(speech_p.read_text()) if speech_p.exists() else []
        report, hard, soft = check(segs, read_srt(argv[3]), speech, load_fathom(argv[4]) if len(argv) > 4 else None)
        print("\n".join(report + [f"WARN {s}" for s in soft] + [f"FAIL {h}" for h in hard]))
        sys.exit(1 if hard else 0)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv)
