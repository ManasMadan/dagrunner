# modules/workflows

Workflows as the platform sees them without running them: the settings files, the pools, the
registry of graph-building functions, the shape of a graph, the step rule and the snapshot
stored at registration (spec sections 6, 7, 13, 14 and 19).

Nothing here imports LangGraph. A builder is kept as `Callable[[], object]`, and
`modules/graph/services/shape_of.py` is the one place that looks inside what it returns.
Pydantic and YAML appear only in `schemas/` and `services/load_yaml_model.py`, where files
are read from disk; the rest works on the parsed values. That keeps the API and the scheduler
free to use snapshots without importing any workflow code (spec section 6, point 17).

Public names, all importable from `modules.workflows`:

- The values in `dto/`: `Resources`, `Pool`, `RunConcurrency`, `NodeConcurrency`,
  `NodeSettings`, `ScheduleEntry`, `WorkflowSnapshot`, `Schedule`, `GraphShape`,
  `NodeDefaults` and `DiscoveryError`.
- `parse_duration` (`30s`, `5m`, `2h` to seconds), `parse_cpu` (`250m`, `2`, `0.5` to
  millicores) and `parse_memory` (`256Mi`, `2Gi` to bytes). Each raises `ValueError`, because
  they run inside the settings files' pydantic validators, which turn it into a validation error
  naming the field.
- `load_pools(path)` reads `workflows/pools.yaml` into `Pool` values keyed by name.
- `WorkflowFile` and `load_workflow_file(path)`: one settings file, with every field of the
  section 7 example and nothing else, built from one model per file in `schemas/`. Durations,
  CPU and memory are numbers once read, and a bare number where text is expected
  (`timeout: 120`) is refused, so `120` never silently means seconds. `version` must be a
  positive whole number, not `true` or `'1'`. A tenant ID, in a schedule or as a key of
  `overrides`, that YAML reads as a number is refused with a message to quote it, because `012`
  and `12` would otherwise become the same tenant. Any fault in a file, including a bad
  duration, raises `RegistrationError("invalid_file")` naming the file.
- `workflow(name, version=…)` registers a builder; `get_builder(name, version)` returns it or
  raises `WorkflowVersionNotAvailable`; registering one name and version twice raises
  `WorkflowAlreadyRegistered`.
- `discover_workflows(package)` imports `<package>.<sub-package>.graph` for every sub-package
  and returns a `DiscoveryError(module, message)` for each one that fails, so one broken
  manager cannot hide the others (spec section 6, point 26). It also logs each failure with its
  traceback. A sub-package with no `graph` module is reported too. A module that failed is not
  imported again on a later pass: it may have registered some workflows before failing, so a
  second import would fail differently. Its first error is reported every time.
- `GraphShape(nodes, edges, entry_nodes)` with `graph_hash`, the SHA-256 of the sorted nodes
  and edges as canonical JSON. Edges are `(source, target, conditional)` and keep LangGraph's
  `__start__` and `__end__`, so moving where a graph starts or ends changes the hash.
- `pool_for_step(snapshot, nodes)` returns the one pool that runs those nodes together, or
  raises `StepRuleViolation` with `step_spans_pools` or `limited_node_not_alone` (spec section
  6, point 4). A node is limited when its settings carry any concurrency block. An empty list
  of nodes raises the permanent `EmptyStep`: every step has at least one node, so it is a
  caller's bug.
- `NodeDefaults(timeout_s, retry)` and `build_snapshot(file, shape, pools, defaults)`.
  A node's settings resolve from its own entry, then the file's `defaults`, then
  `NodeDefaults`; retry settings resolve field by field, so `retry: {max_attempts: 5}` keeps
  the default delays. `build_snapshot` raises `RegistrationError` with `unknown_node`,
  `no_pool`, `unknown_pool`, `resources_exceed_pool`, `duplicate_schedule`, `invalid_cron`,
  `step_spans_pools` or `limited_node_not_alone`. `content_hash` is the SHA-256 of the
  resolved snapshot as canonical JSON, so any change to what a run would see changes it.

- `RegisterWorkflows(uow_factory, pools, defaults, clock, get_builder, shape_of)` with
  `execute(files)`, built on the process's registry by `workflows_module.build_register_workflows`.
  For each file it finds the graph (`no_graph` when none is registered for that name and
  version, `not_a_graph` when the builder raises or its result is not a graph), builds the
  snapshot from the graph's shape and stores it. A stored snapshot with
  the same content hash is a no-op; a different one is `changed_without_version_bump`, and
  since the content hash covers the graph hash, a changed graph counts too. Then it makes the
  latest version's schedules the live ones for each workflow it touched: entries the latest
  version dropped are removed, and an entry keeps its `next_fire_at` while its cron text is
  unchanged, so a due tick survives a deploy. All files go in one transaction, so a setup with
  one bad file stores nothing. Setup runs as a single process; two setups at once would race on
  a new snapshot and the loser would fail with an `IntegrityError`. `shape_of` comes in as an
  argument because it lives in `modules/graph`, above this module. Each file is logged as
  `workflow_registered` with `changed` saying whether it stored a new snapshot.
- `next_fire_after(cron, now)`, the first tick of a cron strictly after `now`.
- `UnknownWorkflow` and `UnknownVersion`, which `SubmitRun` raises for a name or version that
  was never registered.

The errors sit in `errors/`, each on `WorkflowsError(BaseError)`. `StepRuleViolation` and
`RegistrationError` carry a `code` and a `detail`, and their message is `<code>: <detail>`.
`EmptyStep` is permanent. `WorkflowVersionNotAvailable` is not permanent: a worker on an older image may lack a version
that another worker has. `NotAGraph`, raised by `shape_of`, lives here so a caller can catch
it without importing LangGraph.

A cron expression must have exactly five fields, be valid for croniter, and fire at least
once: `0 0 30 2 *` (30 February) is refused. croniter also takes a sixth field for seconds and
`@hourly`-style names; I refuse both, so every schedule reads the same way and none can fire
every second.

A graph may not route before its first node: `shape_of` refuses a conditional edge from
`START`. The platform has to know a run's first step before it runs, to pick its pool and
check its limits, so a graph that needs a routing decision first starts with a plain node that
makes it.

`shape_of` reads the graph LangGraph draws. A conditional edge with no list of targets is drawn
as an edge to `__end__`, so its real targets are missing from the shape and its hash. Pass the
list, as section 7 does: `add_conditional_edges("draft", after_draft, ["approval", "send"])`.

The `workflow_versions` and `schedules` tables belong here too (`WorkflowVersionModel`,
`ScheduleModel` in `models/`), because registration writes both. `PostgresWorkflowRepository`
(`get`, `latest`, `insert`, `all`) and `PostgresScheduleRepository` (`for_workflow`, `upsert`,
`delete`, `select_due` with `FOR UPDATE SKIP LOCKED`, `set_next_fire`) sit in `repositories/`
behind `WorkflowRepository` and `ScheduleRepository` in `protocols/`, which also holds
`WorkflowsUnitOfWork` and its factory type. A snapshot is written once and never changed; its
`settings` column holds everything but its name, version and hashes, which have their own
columns (`repositories/snapshot_codec.py`).

The registry is one module-level dict in `services/workflow_registry.py`. Each process imports
its workflows once, at start-up, so there is nothing to reset; tests register under names no
other test uses.

Extending it: a new node setting is a field on `DefaultsFile` or `NodeFile` in `schemas/`, a
field on `NodeSettings` in `dto/`, and one line in `build_snapshot._node`. A new pool is one
entry in `workflows/pools.yaml`.

`services/check_input.py` checks a run's input against the version's `input_schema`, the
JSON Schema `shape_of` reads from a graph that declares an input type; a version without one
takes any JSON object. Submit calls it and answers `InvalidInput` with a 422, and
`build_snapshot` uses it to refuse a schedule whose input does not fit.

`routers/workflows_router.py` serves `GET /workflows`: every registered workflow, its latest
version, and each version's entry nodes, the pool each node runs on, its schedules and its
input schema, as the
`WorkflowInfo`, `WorkflowVersionInfo` and `ScheduleInfo` schemas. It reads through
`WorkflowCatalog`, a protocol with one method, `workflows()`; the runs module's `RunQueries`
answers it, which keeps this module from importing the one above it.
