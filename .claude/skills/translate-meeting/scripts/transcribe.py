# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "faster-whisper>=1.2.1",                                                     # transcription (non-Apple) + VAD everywhere
#   "mlx-whisper>=0.4.2; sys_platform == 'darwin' and platform_machine == 'arm64'",  # Apple Silicon GPU, several x faster there
#   "numpy",
# ]
# [tool.uv]
# exclude-newer = "2026-11-15T00:00:00Z"
# ///
"""Audio -> segments with word-level timestamps + speech regions.

    uv run transcribe.py audio.wav segments.jsonl [--language de]

audio.wav must be 16 kHz mono s16 (ffmpeg -i video -vn -ac 1 -ar 16000 audio.wav).
Writes segments.jsonl (one {"start","end","text","words":[[s,e,w],...]} per line) and speech.json
(VAD speech regions, used by build_srt.py check). Prints "progress <done_s>/<total_s>" lines.
"""
import argparse, bisect, functools, json, os, platform, sys, wave
from pathlib import Path

import numpy as np

MODEL = "large-v3-turbo"


def load_wav(path):
    # Load directly: faster-whisper's bundled PyAV decoder breaks with some av versions.
    with wave.open(str(path)) as w:
        assert w.getframerate() == 16000 and w.getnchannels() == 1 and w.getsampwidth() == 2, \
            "need 16 kHz mono s16 wav: ffmpeg -i in -vn -ac 1 -ar 16000 audio.wav"
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768


def speech_regions(audio):
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    opts = VadOptions(min_silence_duration_ms=400, speech_pad_ms=100)
    return [(s["start"] / 16000, s["end"] / 16000) for s in get_speech_timestamps(audio, opts)]


def run_mlx(audio, language):
    import mlx_whisper
    r = mlx_whisper.transcribe(audio, path_or_hf_repo=f"mlx-community/whisper-{MODEL}", language=language,
                               word_timestamps=True, condition_on_previous_text=False, verbose=False)
    for s in r["segments"]:
        yield s["start"], s["end"], s["text"], [(w["start"], w["end"], w["word"]) for w in s.get("words", [])]


@functools.cache
def fw_model():
    import ctranslate2
    from faster_whisper import WhisperModel
    cuda = ctranslate2.get_cuda_device_count() > 0
    return WhisperModel(MODEL, device="cuda" if cuda else "cpu", compute_type="float16" if cuda else "int8",
                        cpu_threads=os.cpu_count() or 4)


def run_faster_whisper(audio, language):
    model = fw_model()
    # Not BatchedInferencePipeline: measured only 9% faster on CPU and it returns 30-60 s multi-speaker
    # segments, which break speaker labels and line-by-line translation.
    segs, _ = model.transcribe(audio, language=language, vad_filter=True, word_timestamps=True,
                               condition_on_previous_text=False, beam_size=1)
    for s in segs:
        yield s.start, s.end, s.text, [(w.start, w.end, w.word) for w in (s.words or [])]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("audio")
    ap.add_argument("out")
    ap.add_argument("--language", default=None, help="source language code, e.g. de, es, fr (default: auto-detect)")
    a = ap.parse_args()

    audio = load_wav(a.audio)
    total = len(audio) / 16000
    speech = speech_regions(audio)
    Path(a.out).with_name("speech.json").write_text(json.dumps(speech))

    apple = sys.platform == "darwin" and platform.machine() == "arm64"
    run = run_mlx if apple else run_faster_whisper
    rows, last = [], -60
    with open(a.out, "w", encoding="utf-8") as f:   # streamed so progress/partial results are visible
        for seg in run(audio, a.language):
            rows.append(row(*seg))
            f.write(json.dumps(rows[-1], ensure_ascii=False) + "\n")
            f.flush()
            if seg[1] - last >= 60:
                print(f"progress {int(seg[1])}/{int(total)}", flush=True)
                last = seg[1]

    # Second pass: speech the main pass skipped (typically another language, e.g. an English aside in a German
    # call) is re-transcribed with language auto-detect and merged in.
    for x, y in uncovered(speech, rows):
        a0 = max(0.0, x - 0.3)
        extra = [row(s + a0, e + a0, t, [(ws + a0, we + a0, w) for ws, we, w in wd])
                 for s, e, t, wd in run(audio[int(a0 * 16000):int((y + 0.3) * 16000)], None) if t.strip()]
        print(f"re-transcribed skipped speech {x:.1f}-{y:.1f}s: {' '.join(r['text'] for r in extra)[:80]!r}", flush=True)
        rows += extra
    rows.sort(key=lambda r: r["start"])
    Path(a.out).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    print(f"DONE {int(total)}s audio", flush=True)


def row(start, end, text, words):
    return {"start": round(start, 2), "end": round(end, 2), "text": text.strip(),
            "words": [[round(s, 2), round(e, 2), w.strip()] for s, e, w in words]}


def uncovered(speech, rows, min_len=2.0):
    """VAD speech regions longer than min_len that no transcribed word overlaps."""
    spans = sorted((w[0], w[1]) for r in rows for w in r["words"]) or sorted((r["start"], r["end"]) for r in rows)
    starts = [s for s, _ in spans]
    out = []
    for x, y in speech:
        i = bisect.bisect_left(starts, y)       # spans starting before the region ends
        if y - x > min_len and not any(e > x for _, e in spans[max(0, i - 50):i]):
            out.append((x, y))
    return out


if __name__ == "__main__":
    if len(sys.argv) == 1:  # self-check of the skipped-speech detector (no model needed)
        rows = [row(35.5, 40, "Hallo", [(35.5, 36.0, "Hallo"), (36.1, 40, "Kathrin")])]
        assert uncovered([(0.1, 1.4), (2.6, 5.2), (35.7, 40)], rows) == [(2.6, 5.2)]   # 0.1-1.4 too short
        assert uncovered([(36, 39)], rows) == []
        print("ok")
    else:
        main()
