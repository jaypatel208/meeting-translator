<!--
Maintainers: HTML comments like this one are stripped before Claude reads this file, so they cost no context.
Every rule below has one. When you add a rule, write: Failure (what went wrong, when), Why (how the rule
prevents it), Outcome (did it hold?). A rule nobody can explain is a rule nobody dares delete.
Before adding a line here, check whether it belongs somewhere else:
  multi-step procedure      -> the skill (.claude/skills/translate-meeting/SKILL.md)
  matters for one area only -> a path-scoped rule (.claude/rules/, `paths:` frontmatter)
  must run every time       -> a hook or a script check that exits non-zero (not a sentence here)
A comment is evidence, not proof: check with the person who owns the rule before deleting one.
-->
# meeting-translator

Turns meeting recordings in another language into one MP4 with burned-in, speaker-labelled subtitles.

<!--
Failure (2026-11-30): the first subtitled video was reported ready after only checking the video against the
SRT. Its opening was ~35 s out of sync with the speech, and the user had already shared it on Drive.
Why: video-vs-SRT can't show that the SRT is wrong. `build_srt.py check` and looking at frames can.
Outcome: the re-made video, checked frame by frame at the opening, was correct.
-->
- For translating or subtitling a meeting, use the `translate-meeting` skill. Don't report a video as done
  until its step 7 (verify the actual video, including looking at frames) has passed.

<!--
Why: client meetings are confidential. Transcription runs locally (Whisper) instead of upload services for
this reason; only transcript text goes to Claude for translation.
-->
- Recordings and audio never leave this machine: no uploads to transcription, translation or dubbing services.

<!--
Why: used org-wide on macOS/Windows/Linux. uv installs Python and each script's own dependencies (PEP 723
header), so setup is just uv + ffmpeg and nothing conflicts with other projects.
Outcome: verified end to end with `uv run` on Linux, 2026-12-01.
-->
- Python runs only via `uv run <script>`. No pip, no venv, no requirements.txt.
