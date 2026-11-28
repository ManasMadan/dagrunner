# helpdesk

The workflow behind the helpdesk app: one run per ticket, which lives until an admin closes the
ticket. A product question is answered from a short FAQ with no admin; any other ticket gets an
acknowledgement at once. Then the run goes round a loop: the LLM proposes the next reply and at
most one action, the run pauses, the admin decides, and the run carries the decision out and goes
round again or ends. Only the admin's decision ends it. Its settings are in
`workflows/helpdesk.yaml`, and its input is `{"ticket": {"id", "customer", "subject",
"description"}}`, declared as `HelpdeskInput`, so the platform refuses any other shape at submit.

```
                 ┌─ platform ─> answer ───────────────────────┐
START ─> classify                                             v
                 └─ other ────> acknowledge ─> propose ─> review (pause)
                                                  ^   ^       │
                                                  │   └───────┤ customer replied
                                                  │           │ decision
                                                  └─ open ── act ── closed ─> END
```

## Nodes

- `classify` checks the ticket, then asks the LLM for `{category, severity}` as structured output.
  Categories are platform (a question about the product), billing, technical, account, security
  and other; severity is low, medium or high. An answer that does not fit raises, and the node's
  retry asks again. It starts the thread with the description as the customer's message, and
  sets `turn` to 0, no actions done or declined, and `closed` false.
- `answer` asks the LLM to answer from the help articles in `knowledge/faq.md`, which go in the
  prompt, and hands it to `act` as a decision with no admin (`decided_by` null), so the
  auto-answer is delivered by the same code as an admin's reply.
- `acknowledge` asks the LLM for a receipt (the ticket, the team that has it, when to expect a
  reply) and delivers it at once with `kind: "acknowledgement"`, so the customer knows the ticket
  landed before anyone has looked at it. It does not join the thread.
- `propose` writes the proposal the run pauses with: `{turn, waiting_on, customer_messages,
  classification, draft, action, suggest_close, close_reason}`. When the last thread entry is not
  the customer's there is nothing to answer, so it makes no LLM call and waits on the customer
  with an empty proposal. Otherwise it asks the LLM, with the tools in `tools/` bound, for a
  draft and at most one tool call, and waits on the admin. `customer_messages` counts the
  customer entries the proposal was made from, so the helpdesk can tell it is behind.
- `review` pauses with the proposal. The approval's `response` is one of
  `{"type": "decision", "thread", "reply", "action": "approve" | "reject" | null, "close"}` or
  `{"type": "customer_replied", "thread"}`; both add one to `turn` and take the helpdesk's
  thread. A customer reply goes back to `propose`; a decision goes to `act`. No response, as the
  local runner sends, is a decision to close with no reply. Any other response, or a decision on
  an action the proposal did not suggest, raises `UnusableResponse`, a `PermanentError`. A
  reject ends the run at the platform.
- `act` carries out the decision. An approved action runs at the external service and joins
  `actions_done`; a rejected one joins `actions_declined`, and neither is proposed again. Then it
  makes exactly one delivery with `kind: "reply"`, even with no reply, so the ticket's status
  always moves through one: resolution `answered` for the auto-answer, else `closed` or `open`.
  A reply joins the thread as the assistant's or the admin's. It retries up to five times.

## Tools

Each file in `tools/` is one `Tool`: the name the LLM calls, the noun the buttons use ("Approve
refund"), its description and its arguments, a pydantic model that refuses extra keys.

| Tool | Label | Arguments | When approved |
| --- | --- | --- | --- |
| `issue_refund` | refund | `{reason, amount_usd}` | posts to the external service |
| `reset_password` | password reset | `{reason}` | posts to the external service |
| `close_ticket` | close | `{reason}` | nothing; it is the LLM's way to suggest closing |

The model's text is the draft. A call to an unknown tool, with arguments that do not fit, or to a
tool already done or declined is dropped with a log line. The first good refund or reset is the
action and any more are dropped; a good `close_ticket` sets `suggest_close` and `close_reason`.

## Deliveries, actions and keys

A delivery is `POST {HELPDESK_URL}/deliveries` with `{ticket_id, kind, body, resolution,
decided_by, action}`, where `body` is null when the admin sent no message and `action` is
`{tool, label, reference}` for the action just run, or null. An action is `POST
{EXTERNAL_URL}/deliveries` with `{tool, ticket_id, args}`; its answer's `delivery_id` is the
action's reference. Each call carries a key that is the same on every attempt and different on
every turn: `{run_id}:acknowledge`, `{run_id}:act:{turn}` for a reply (turn 0 is the
auto-answer) and `{run_id}:act:{turn}:{tool}` for an action. The `after_action` and `after_send`
fault points come after the service answered. Each LLM call, action and delivery is a LangGraph
task, so a node that runs again gets a finished task's saved result; a crash between a service's
answer and the saved result repeats the call, and the service answers the repeat with its first
answer.

## The mock LLM

With `LLM_MODE=mock` (the default) the platform's mock chat model answers from
`helpdesk_responder` in `mock_llm.py`. It tells the four prompts apart by the instruction each
starts with (in `prompts.py`) and reads only the ticket after the `Ticket:` line, and for the
propose prompt only the last `customer:` entry of the thread after the `Thread:` line plus the
`Done:` and `Declined:` lines, so a refund asked for once is not proposed again every turn. Anything else
raises `UnknownPrompt`. Words match whole and ignore case, so "blocked" is not "locked".

- The category is the first that matches: security (`breach`, `phishing`, `hacked`, `leak`),
  billing (`invoice`, `refund`, `charge`, `charged`, `payment`), account (`login`, `locked`,
  `2fa`, `sign in`, `signin`), technical (`error`, `crash`, `bug`, `broken`, `outage`, `down`,
  `slow`, `500`). With none of those, a subject that asks a question (it starts with how, where,
  can i, does, do you, what, is there or which, or ends with `?`) is platform, with low severity;
  anything else is other.
- Severity is `high` for `outage`, `down`, `breach`, `hacked`, `data loss`, `lost data` or `leak`,
  else `medium` for `error`, `crash`, `bug` or `broken`, else `low`.
- The answer is the help article whose keywords (`FAQ_KEYWORDS`) the ticket matches most, then a
  line saying a person will pick it up if that does not answer it; with no match, it says the
  question has been flagged for the team.
- The receipt names the customer, the ticket, the area and the team, and for high severity says it
  has been moved up the queue.
- A proposal follows the first rule that matches the customer's last message: thanks words
  (`thanks`, `thank you`, `solved`, `sorted`, `fixed`, `works now`, `that's all`) get a sign-off
  and `close_ticket`; refund words (`refund`, `charged`, `charge`, `twice`) get a refund draft and
  `issue_refund` with the first `$N` or `N.NN` as the amount, unless a refund was done or
  declined; account words (`password`, `locked`, `login`, `sign in`) get a reset draft and
  `reset_password`, unless one was done or declined; anything else gets the category's fixed
  draft with no tool, which for billing after a declined refund says it cannot be refunded.

## Settings

`settings.py` builds the chat model from the platform's `LlmSettings`, the HTTP client for
`HELPDESK_URL` (default `http://127.0.0.1:8002`), which waits at most `HELPDESK_TIMEOUT_S`
(default 10 s) on each step of a call, and the one for `EXTERNAL_URL` (default
`http://127.0.0.1:8001`, the names and defaults ticket_triage uses), which waits at most
`EXTERNAL_TIMEOUT_S` (default 10 s), each once per process and only on first use.

## Running it locally

```
python -m helpdesk                                   # in another terminal
python -m managers.helpdesk --input ticket.json --decision approve
```

This runs the whole graph with LangGraph's in-memory checkpointer, with no broker or database, and
writes the final state as one JSON line. The local approval carries no response, so the first
pause closes the ticket with no reply.
