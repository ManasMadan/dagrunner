# video_transcode

A simulated video transcode. It exists to show a run crossing pools, a long node that reports
progress, and work inside a node that is checkpointed chunk by chunk (spec section 21).

Input: `{"video_id": "v1", "chunks": 4, "work_per_chunk": 10}`, declared as `VideoInput`, so the
platform refuses a missing key or a wrong type at submit. JSON Schema counts `4.0` as an
integer, so that one still reaches `split`, which refuses it.

- `split` (pool `1c0.5m`) checks the input strictly and lists the chunk IDs, numbered from 1.
  A missing key or a wrong type is a validation error, and a video with no chunks or no work
  is `InvalidVideo`; both fail the run at once, since a retry would see the same input.
- `transcode` (pool `2c2m`, asking for 2 CPU and 1Gi, at most one at a time) encodes each
  chunk with the `encode` task and reports progress after each one. `encode` hashes the chunk
  ID `work_per_chunk` times over with SHA-256: real CPU work whose answer can be checked. As a
  task its result is saved, so a transcode that dies part way resumes at the chunk it had
  reached. A task's result is written a moment after it returns, so a kill in that moment
  encodes that one chunk again.
- `verify` (version 2 only) re-hashes the first chunk and raises `ChunkMismatch`, a permanent
  error, when it differs from the stored digest. It writes nothing when it matches.
- `publish` (pool `1c0.5m`) returns `{"video_id", "encoded"}` as the summary.

Errors live in `errors/`: `VideoError` is the base, and `InvalidVideo` and `ChunkMismatch` are
also `PermanentError`s.

## Versions

Version 1 is split, transcode, publish, with its settings in `workflows/video_transcode.yaml`.
Version 2 adds `verify`, with its settings in `workflows/next/video_transcode.yaml`, which the
setup loads only when asked. I keep both registered so a run pinned to version 1 can be watched
finishing after version 2 is loaded (spec section 19). Both files carry the
`nightly` schedule (03:00 UTC) for tenant `demo`, since only the latest version's schedules
are live.

## Running it locally

```bash
uv run python -m managers.video_transcode --input video.json
```

This runs version 1 with LangGraph's in-memory saver, with no broker or database, and writes
the final state as the last line of stdout, after the log lines.
