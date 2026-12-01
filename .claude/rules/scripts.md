---
paths:
  - ".claude/skills/translate-meeting/scripts/**"
---

# Editing the skill's scripts

- After changing a script, `uv run <script>` with no arguments must print `ok` (its self-check).
- When you fix a bug, add an assert for it to that self-check. That's how the three bugs found on 2026-12-01
  stay fixed: the Fathom check counting turns past a shorter recording's end, long multi-speaker lines from
  batched transcription, and one-word subtitles the burn-in check missed.
