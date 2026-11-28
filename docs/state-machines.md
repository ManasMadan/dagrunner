# State machines

I generate this file from the machine definitions with `make state-docs`; I don't edit it by
hand. Each machine lists its events, the states each one may fire from and the state it leads
to. An event fired from any other state raises `InvalidTransition`.

## Run machine

It starts in `queued`. Final states: `succeeded`, `rejected`, `cancelled`.

| Event | From | To |
|---|---|---|
| `admit` | `queued` | `ready` |
| `dispatch` | `ready` | `dispatched` |
| `claim` | `dispatched` | `running` |
| `hand_off` | `running` | `ready` |
| `pause_for_approval` | `running` | `awaiting_approval` |
| `succeed` | `running` | `succeeded` |
| `schedule_retry` | `running` | `retry_wait` |
| `fail` | `running` | `failed` |
| `release` | `running` | `ready` |
| `request_cancel` | `running` | `cancelling` |
| `confirm_cancel` | `cancelling` | `cancelled` |
| `retry_due` | `retry_wait` | `ready` |
| `approve` | `awaiting_approval` | `ready` |
| `reject` | `awaiting_approval` | `rejected` |
| `cancel` | `queued`, `ready`, `dispatched`, `retry_wait`, `awaiting_approval` | `cancelled` |
| `replay` | `failed` | `queued` |

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> ready: admit
    ready --> dispatched: dispatch
    dispatched --> running: claim
    running --> ready: hand_off
    running --> awaiting_approval: pause_for_approval
    running --> succeeded: succeed
    running --> retry_wait: schedule_retry
    running --> failed: fail
    running --> ready: release
    running --> cancelling: request_cancel
    cancelling --> cancelled: confirm_cancel
    retry_wait --> ready: retry_due
    awaiting_approval --> ready: approve
    awaiting_approval --> rejected: reject
    queued --> cancelled: cancel
    ready --> cancelled: cancel
    dispatched --> cancelled: cancel
    retry_wait --> cancelled: cancel
    awaiting_approval --> cancelled: cancel
    failed --> queued: replay
    succeeded --> [*]
    rejected --> [*]
    cancelled --> [*]
```

## Worker supervision machine

It starts in `starting`. Final states: `done`.

| Event | From | To |
|---|---|---|
| `child_started` | `starting` | `running` |
| `child_exited` | `running` | `done` |
| `stop` | `running` | `stopping` |
| `child_stopped` | `stopping` | `done` |

```mermaid
stateDiagram-v2
    [*] --> starting
    starting --> running: child_started
    running --> done: child_exited
    running --> stopping: stop
    stopping --> done: child_stopped
    done --> [*]
```

### What is recorded for the run

A stop reason wins over a report, except that a pause the child reported wins over a shutdown or a timeout; a report wins over how the child exited.

| How the segment ended | Recorded as |
|---|---|
| The child reported the graph finished | `Finished` |
| The child reported a pause for approval | `Paused` |
| The child reported a stop before another pool's or a limited node | `Stopped` |
| The child reported a node failure | the child's `NodeFailed`, as it reported it |
| The child exited with no report | `NodeFailed`, retryable `no_result` |
| The kernel killed the child for memory | `NodeFailed`, permanent `out_of_memory` |
| The child was killed some other way | `NodeFailed`, retryable `killed` |
| Stopped for `timeout` | `NodeFailed`, retryable `timeout` |
| Stopped for `cancel` | `Cancelled` |
| Stopped for `lost` | nothing; another worker owns the run |
| Stopped for `shutdown` | `Released` |
| Stopped for `shutdown` or `timeout` after the child reported a pause | `Paused` |
