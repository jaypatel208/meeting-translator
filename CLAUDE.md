# meeting-translator

Turns meeting recordings in another language into one MP4 with burned-in, speaker-labelled subtitles.

- For any request to translate or subtitle a meeting, use the `translate-meeting` skill
  (`.claude/skills/translate-meeting/SKILL.md`) and follow it step by step, including step 7 (verify the video).
- Work and outputs go in `output/<meeting-slug>/` (gitignored). Never commit recordings, audio, transcripts or subtitles.
- Recordings never leave this machine: no uploads to transcription or translation services.
- Python runs only via `uv run <script>` (inline PEP 723 deps). No pip, no venv.
- Changing a script: keep its self-check passing (`uv run <script>` with no args prints `ok`).
