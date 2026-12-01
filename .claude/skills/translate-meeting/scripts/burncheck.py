# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy"]
# ///
"""Check the burned-in video against the SRT: subtitles visible exactly when cues are active.

    uv run burncheck.py original.mp4 subtitled.mp4 subs.srt [samples=40]

Samples mid-cue and mid-gap moments, compares the bottom band of both videos, prints OK/MISMATCH per sample
and exits 1 on any mismatch. This proves the burn matches the SRT, NOT that the SRT matches the speech
(that's build_srt.py check + looking at frames).
"""
import random, re, subprocess, sys

import numpy as np

BAND = "crop=iw:ih*0.24:0:ih*0.76"   # bottom 24% where subtitles render


def t(s):
    h, m, r = s.split(':')
    return int(h) * 3600 + int(m) * 60 + float(r.replace(',', '.'))


def frame(path, ts):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{ts:.3f}", "-i", path, "-frames:v", "1", "-vf",
                          f"{BAND},scale=640:-2", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).astype(int)


def has_sub(a, b):
    # Fraction of clearly changed pixels; a one-word subtitle changes ~0.5% of the band, compression noise ~0
    return (np.abs(a - b) > 40).mean() > 0.002


def main(orig, burned, srt, n=40):
    cues = [(t(a), t(b)) for a, b in re.findall(r'(\d\d:\d\d:\d\d,\d+) --> (\d\d:\d\d:\d\d,\d+)', open(srt, encoding="utf-8").read())]
    random.seed(1)
    mids = [(a + b) / 2 for a, b in cues if b - a > 0.5]
    gaps = [(cues[i][1] + cues[i + 1][0]) / 2 for i in range(len(cues) - 1) if cues[i + 1][0] - cues[i][1] > 1.0]
    pts = random.sample(mids, min(len(mids), n * 2 // 3)) + random.sample(gaps, min(len(gaps), n // 3))
    bad = 0
    for ts in sorted(pts):
        active = any(a + 0.15 < ts < b - 0.15 for a, b in cues)
        shown = has_sub(frame(orig, ts), frame(burned, ts))
        bad += active != shown
        print(f"{ts:9.2f}s srt={'cue' if active else 'gap'} video={'sub' if shown else 'none'} {'OK' if active == shown else 'MISMATCH'}")
    print(f"mismatches: {bad} of {len(pts)}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    if len(sys.argv) == 1:  # self-check of the detector
        bg = np.full(640 * 170, 120)
        word = bg.copy(); word[5000:5600] = 255           # ~0.55% of pixels: a short white word
        noise = bg + np.random.default_rng(0).integers(-6, 7, bg.size)
        assert has_sub(bg, word) and not has_sub(bg, noise)
        print("ok")
    else:
        main(sys.argv[1], sys.argv[2], sys.argv[3], *(int(x) for x in sys.argv[4:5]))
