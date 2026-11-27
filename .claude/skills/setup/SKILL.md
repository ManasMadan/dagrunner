---
name: setup
description: Set up a fresh checkout or worktree of dagrunner and check it is ready. Use on a new machine, a new clone, after pulling changes to dependencies or .env.example, or when make doctor fails.
---

# Set up a checkout

You need uv, git and Docker. Everything else comes from `uv sync`.

1. From the repo root, run `make setup`. It is safe to run again. It:
   - runs `uv sync` (Python 3.14 and the locked dependencies into `.venv`);
   - copies `.env.example` to `.env` if there is no `.env` (an existing `.env` is never
     overwritten);
   - points git at the hooks in `.githooks/` (`git config core.hooksPath .githooks`);
   - pulls the Compose images once `docker-compose.yml` exists.
2. Run `make doctor`. Each line is `ok`, `fail` or `skipped` with a reason:
   - a missing tool: install it, then run `make doctor` again;
   - `Docker daemon` failing: start Docker;
   - `git hooks` failing: run `make setup`;
   - `.env` failing with `missing X` or `stale X`: add or remove those keys in `.env`
     by hand, keeping your own values (`.env.example` lists every key with a comment).
     Claude never reads or edits `.env`;
   - `API ready` is `skipped` while the stack is down; after `make up` it must be `ok`.
3. A new worktree (`wt switch --create <type>/<context>`) runs `uv sync --frozen` and
   copies `.env` by itself (`.config/wt.toml`, `.worktreeinclude`). Run `make doctor`
   there too.

## Done when

`make doctor` exits 0, with only `API ready` skipped if the stack is not running.
