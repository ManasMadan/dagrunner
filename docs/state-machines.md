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
| `replay` | `failed` | `ready` |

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
    failed --> ready: replay
    succeeded --> [*]
    rejected --> [*]
    cancelled --> [*]
```
