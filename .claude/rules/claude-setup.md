---
paths:
  - ".claude/**"
  - "CLAUDE.md"
---

# The Claude Code setup

- `.claude/settings.json` and `.claude/hooks/` are guard rails: the edit guard asks me
  before either changes. Never weaken a check to get past it; if a hook is wrong, say how
  and let me decide.
- Hooks are Python run with uv
  (`uv run --quiet python "$CLAUDE_PROJECT_DIR/.claude/hooks/<name>.py"`), stdlib only.
  Each reads its event through `hook_io`, keeps its logic in plain functions that take
  what they need as arguments, and has `main() -> int`. Exit 0 carries on, 2 blocks and
  sends stderr to Claude. The guards run through `hook_io.run_guard` and fail closed:
  any error blocks the call. The other hooks run through `hook_io.run` and fail open:
  input they cannot read is reported with exit 1 and the work carries on.
- Every hook has a test file in `.claude/hooks/tests/` and counts toward the coverage
  rule. A new guard gets its test first: the commands or paths it must refuse and the
  ones it must let through.
- `tests/test_claude_setup.py` checks that `settings.json` parses, every hook command
  names a file that exists, every allowed `make` target exists, secrets cannot be read,
  and the rules, skills and agents carry their frontmatter. A new `make` target that
  should run without a prompt gets its `Bash(make <target>)` line in the same change.
- Rules are `.claude/rules/<area>.md` with `paths` frontmatter, stating this repo's
  conventions for those files. Skills are `.claude/skills/<name>/SKILL.md` with `name`
  and `description`, then numbered steps with the exact files, commands and tests, ending
  with how to check the work is done. Agents are `.claude/agents/<name>.md` with `name`,
  `description`, `tools` and `model`; read-only agents also set `disallowedTools`.
- Keep in step in the same change: a new skill, agent, rule or `make` target goes in
  `CLAUDE.md`.
