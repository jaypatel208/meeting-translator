# meeting-translator

Turn a meeting recording in another language (German, Spanish, French, …) into **one MP4 with burned-in,
speaker-labelled subtitles** in English (or any language), synced to the speech. Upload it to Drive and anyone
can watch it — no extra subtitle file, no special player.

You don't run scripts yourself. Open Claude Code in this folder and ask:

```
Translate this German meeting to English: https://fathom.video/share/…
The video is at ~/Downloads/<file>.mp4
```

Claude follows the [`translate-meeting` skill](.claude/skills/translate-meeting/SKILL.md): pulls speakers and
summary from Fathom, transcribes the audio locally with Whisper, translates line by line, times every subtitle
to the actual speech, burns them in, then checks the finished video frame by frame before handing it over.

## One-time setup

1. **Claude Code** — https://claude.com/claude-code
2. **uv** (runs the Python scripts; installs Python and dependencies by itself) and **ffmpeg**:

   | OS | Command |
   |---|---|
   | macOS | `brew install uv ffmpeg` |
   | Windows | `winget install astral-sh.uv Gyan.FFmpeg` (then reopen the terminal) |
   | Fedora | `sudo dnf install uv ffmpeg` (ffmpeg from RPM Fusion) |
   | Ubuntu/Debian | `sudo apt install ffmpeg`, then `curl -LsSf https://astral.sh/uv/install.sh \| sh` |

   Check: `uv --version` and `ffmpeg -hide_banner -filters | grep -w subtitles` (must print a line).
3. **Fathom connector** (optional, recommended — gives speaker names, a summary and a sync check):
   claude.ai → Settings → Connectors → Fathom → Connect. Then in Claude Code run `/mcp`, pick Fathom,
   **Authenticate**.
4. Clone: `git clone git@github.com:jaypatel208/meeting-translator.git && cd meeting-translator && claude`
   — accept the **trust this folder** prompt. That enables the repo's pre-approved commands
   (`uv run`, `ffmpeg`, `ffprobe`, Fathom reads), so you aren't asked to approve each step.

The first run downloads the Whisper model (~1.6 GB).

## Getting the video
The Fathom connector can't download recordings. On the Fathom call page: **⋯ → Download**, then give Claude
the path. Any local video works too (no Fathom = no speaker names).

## Timings (2-hour meeting)
| Step | 6-core laptop CPU (measured) | Apple Silicon / NVIDIA |
|---|---|---|
| Transcribe (Whisper large-v3-turbo, word timings) | ~55 min (2.3× realtime) | much faster (mlx-whisper / CUDA) |
| Translate (parallel Claude subagents) | ~3–5 min | same |
| Burn subtitles in (ffmpeg) | ~12 min (11× realtime) | similar |

Leave the laptop plugged in. Claude reports progress and an ETA.

## Output
`output/<meeting>/`:
- `<Title> (English subtitles).mp4` — share this. Usually less than half the original's size.
- `final.srt`, `summary.en.md` (translated Fathom summary).

Replacing a video you already shared on Google Drive: right-click → File information → **Manage versions →
Upload new version** — the link stays the same.

## How it works
| Piece | Role |
|---|---|
| Fathom MCP | speaker names (by matching words, not timestamps), meeting summary, independent sync check |
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper) / [mlx-whisper](https://github.com/ml-explore/mlx-examples) | local transcription with word-level timestamps; VAD for speech regions |
| Claude subagents | translation, one line in → one line out, condensed to a reading-speed budget |
| `build_srt.py` | subtitle timing from word timings (pauses skipped), Netflix-style layout (≤2×42 chars, ≤7 s, 17 chars/s), checks |
| ffmpeg + libass | burn-in |
| `burncheck.py` + frame inspection | proves the finished video shows each subtitle exactly when it should |

Scripts: [`.claude/skills/translate-meeting/scripts/`](.claude/skills/translate-meeting/scripts/). Each declares
its own dependencies (PEP 723) and runs with `uv run`; `uv run <script>` with no arguments runs its self-check.

**Privacy:** the recording and audio never leave your machine. Transcript text is sent to Claude for translation.

## Limits
- No dubbed audio (local text-to-speech sounds robotic; use a paid dubbing service if you really need it).
- Speech in a second language (e.g. an English aside in a German call) is skipped by Whisper's main pass;
  a second auto-detect pass picks it up, and the check catches anything still missing before burning.
  Very short asides (under ~2 s) may stay untranslated.
- Tested end to end on Linux (CPU). macOS/Windows use the same steps but haven't had a full run yet.
