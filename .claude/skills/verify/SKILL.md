---
name: verify
description: The checks to run, in order, before calling a change done, and how to report them. Use at the end of every task or fix; the verifier agent runs it.
---

# Verify a change

Run each step from the repo root and stop at the first failure: fix it, then start again
from step 1. Report the output as printed, never a summary of what should have happened.

1. `make format` - formats and applies ruff's safe fixes. Check `git diff` afterwards:
   it may have changed files. The verifier agent skips this step, because it changes no
   files; `make lint` in step 2 still fails on anything left unformatted.
2. `make lint` - ruff, `ruff format --check`, deptry, the suppressions check, shellcheck
   and hadolint.
3. `make check-types` - basedpyright, strict.
4. `make test` - the unit tests.
5. If the change touches Postgres, RabbitMQ, a child process or the worker loop:
   `make test-integration` (needs Docker; minutes, so run it in the background and wait
   for it).
6. Before a task is finished: `make coverage`. It runs every level together and fails
   under 100% of lines and branches. A missed line gets a test or is deleted.
7. If the change touches the run machine or the API: `make state-docs` or `make openapi`,
   then `git diff --stat` to see whether the generated file changed; commit it with the
   change.

## Report

One line per step: the command, `passed`, `failed` or `not run` (with the reason). For a
failure, the failing output as printed (the last 40 lines is enough) and, when the cause
is plain, the file and line.
