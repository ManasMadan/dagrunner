# Helpdesk demo: PRD

Status: agreed. Not built yet.

## Why

The platform's demos are shell scripts and `curl` output. They prove the engine works, but they don't show what it's for. I want one small product that a person can click through: a customer submits a support ticket, an LLM answers it or drafts a reply, and an admin reviews the draft before it goes out. Every part of that runs on dagrunner: the classification, the draft, the pause for a human, and the delivery that is sent exactly once.

## What prompted this

I submitted `{"subject": "Refund", "description": "Charged twice"}` to `ticket_triage`, and it went straight to `send` with no human in the loop. That is correct for `ticket_triage` v1: spec section 7 pauses only for **high** severity, and the mock classifies a refund as billing, low. What I actually want is a different rule:

- A question about the product gets an automatic answer. An admin can read it and add to the thread, but doesn't approve it.
- Every other ticket waits for an admin, who decides what happens before anything reaches the customer.

That is a new workflow, not an edit to `ticket_triage`. The demos and e2e tests submit without pinning a version, so a `ticket_triage` v2 would become the default and they would hang waiting for an approval. I keep `ticket_triage` v1 as it is and add a new workflow, `helpdesk`.

## Users

- **Customer:** submits a ticket and watches its status and thread. They see only their own tickets.
- **Admin:** sees every ticket. They review each proposal, approve or reject its action, reply on threads and close tickets.

There is no real authentication. The demo identifies the customer by a name they type, kept in a cookie. `/admin` is open to anyone. This is a local demo, and the README will say so.

## User stories

1. As a customer I submit a ticket with a subject and description, and I see it straight away with the status "Received".
2. As a customer I see my tickets with their status, and open one to read the thread: my messages, the replies and the actions taken.
3. As a customer who asked a product question ("How do I export my data?"), I get an answer within seconds, with no admin involved.
3a. As a customer whose ticket needs a person, I get an automatic acknowledgement within seconds: my ticket number, which team has it, and roughly when they'll reply.
3b. As a customer I can reply on my ticket while it is open; the assistant plans the next step with my new message. A closed ticket takes no replies: I open a new one.
4. As an admin I see a queue of tickets that need a reply, each with its classification, the drafted reply, the one action the assistant suggests (a refund or a password reset, with its arguments) and whether it suggests closing.
5. As an admin I edit the draft and click one button: approve or reject the action and keep the ticket open or close it, send the message without deciding the action, send and close, or close without a reply. An approved action runs once against the outside service and is noted on the thread. A rejected one is never suggested again on that ticket.
6. As an admin I decide when a ticket closes; the assistant only suggests it, and when it does, the closing buttons are the highlighted ones.
7. As an admin, when a ticket's run fails I can retry it (the platform's replay, which does not run an action twice) or close it.
8. As anyone, I can open "View run" on a ticket and see the dagrunner run behind it: its state, steps and history.

## Ticket statuses

The helpdesk keeps its own ticket state as an explicit state machine on `core/statemachine`, as the repo's rules require. Every ticket is one run that lives until the ticket is closed, so "open" means waiting on the customer.

| Status | Shown as | How it gets there |
|---|---|---|
| `received` | Received | The ticket is submitted, or retried after a failure, and its run is working. |
| `awaiting_review` | Needs reply (customer: "Waiting for our team") | The run is paused and its proposal waits on the admin. |
| `answered` | Answered automatically | The workflow delivered an automatic answer. |
| `open` | Waiting on customer | The admin's click was delivered and the ticket stays open. |
| `closed` | Closed | The admin closed it, or the run was rejected through the platform's API. |
| `failed` | Something went wrong | The run failed or was cancelled. The admin can retry or close it. |

Events: `await_review`, `deliver_answered`, `deliver_open`, `deliver_closed`, `reject`, `fail`, `retry`, `close_failed`. A customer's reply is not an event: it adds a message, and the run's next pause moves the status. The run-driven events are synced from the run whenever the helpdesk reads a ticket. There is no background poller.

## The `helpdesk` workflow

One run per ticket, which lives until the admin closes the ticket. Each turn, the LLM proposes a reply, at most one action and whether to suggest closing; the run pauses; the admin's decision comes back in the approval's `response`; the run carries it out and goes round again or ends. Only the admin's decision ends it.

```
                 ┌── platform ──> answer ───────────────────────┐
START ─> classify                                               v
                 └── other ─────> acknowledge ──> propose ──> review (pause)
                                                    ^   ^        │
                                                    │   └────────┤ customer replied
                                                    │            │ decision
                                                    └── open ── act ── closed ──> END
```

- **classify:** the same structured classification as `ticket_triage`, plus a `platform` category for product questions. It starts the thread with the description.
- **answer:** the LLM answers from a short FAQ for a fictional product, which is in the prompt. The answer goes to `act` as a decision with no admin, so it is delivered by the same code as an admin's reply.
- **acknowledge:** the LLM writes a receipt (the ticket number, which team has it, and when to expect a reply, sooner for high severity), delivered at once under `<run_id>:acknowledge`.
- **propose:** when the customer spoke last, the LLM, with three tools bound (`issue_refund`, `reset_password`, `close_ticket`), drafts the next reply and calls at most one tool; otherwise there is nothing to answer and the proposal is empty and waits on the customer, with no LLM call. A tool already done or declined on this ticket is never proposed again.
- **review:** pauses with the proposal. The response is the admin's decision (`{type: "decision", thread, reply, action: approve | reject | null, close}`) or the helpdesk's word that the customer wrote again (`{type: "customer_replied", thread}`), which re-plans. Anything else fails the run for good.
- **act:** runs an approved action against `external/` under `<run_id>:act:<turn>:<tool>`, then makes exactly one delivery under `<run_id>:act:<turn>`, with the reply (or none), the resolution (`answered` for the auto-answer, else `open` or `closed`) and the action taken. It retries up to five times; the keys make a retry or a crash repeat nothing.

`ticket_triage` and the `external` service stay as they are, along with their demos.

## Platform change needed

`ApprovalBody` accepts only `{decision, decided_by, comment}`, forbids extra fields, and only `approve` reaches the node. That leaves no way to pass an edited reply or an outcome. I add one optional, generic field:

```
ApprovalBody.response: JsonObject | None   # stored with the approval, handed to the node
ApprovalDecision.response: JsonObject | None
```

The helpdesk sends a decision or a customer reply (see the workflow above). The helpdesk's submit form, like every caller, gets a 422 for an input that doesn't match the workflow's input shape (see `input_schema` in the spec). The platform doesn't look inside the object, so other workflows can use it for their own purposes. That keeps it open-closed. It is validated as JSON the same way the approval payload already is, and it shows in run detail under `approvals`.

## The helpdesk app

It is a new top-level package `helpdesk/`, shaped like `external/`: its own small FastAPI service with SQLite through SQLAlchemy, its own Compose service on port 8002, and the same role folders, conventions test and 100% coverage as the rest of the repo.

- **Data:** `tickets` (id, customer, subject, description, status, run_id, created_at) and `messages` (ticket_id, author `customer|assistant|admin|system`, body, at, whether it is the acknowledgement). `deliveries` keys on the idempotency key, so a repeated send is a no-op.
- **Talking to dagrunner:** server-side over HTTP with `httpx`. Submits use `Idempotency-Key = ticket id`, so a double-clicked submit makes one run. The browser never calls the platform API directly, so the platform needs no CORS change.
- **UI:** server-rendered Jinja2 pages with plain HTML forms and a little CSS. No JavaScript build, no SPA. Pages refresh every two seconds while the run works, never under a reply box.
  - `/`: enter a name, then go to the customer view.
  - `/tickets`: the customer's tickets and the submit form.
  - `/tickets/{id}`: the thread, the status and a reply box while the ticket is live.
  - `/admin`: tabs for Needs reply, Answered automatically, Waiting on customer, In progress, Closed, Failed and All.
  - `/admin/tickets/{id}`: the thread, the classification, the proposal (an editable draft, the suggested action and its arguments, one button per choice), Retry and Close for a failed ticket, and a "View run" link.

## LLM

No API key is needed. The mock gets two more rules:

- Questions ("how do I", "where can I", "does it support", and similar) are classified `platform`.
- A `TASK: answer` prompt gets the FAQ entry that best matches the question, by keyword.

The demo stays on the mock. `LLM_MODE=real` and `LLM_MODEL=provider:model` already work through `init_chat_model`, but only Anthropic's package is installed, and that is not free. Free options I found:

- **Google Gemini via AI Studio:** free tier, key from aistudio.google.com. Needs `langchain-google-genai` and `LLM_MODEL=google_genai:<model>`. Google no longer publishes fixed free-tier numbers; AI Studio shows the live limits.
- **Groq:** free plan with no card. Going over the limit returns a 429, not a bill. Needs `langchain-groq` and `LLM_MODEL=groq:<model>`. Its console shows the real limits.

Either one is one new dependency plus `.env` values, and is not part of this demo.

## Testing

- Unit tests for the ticket machine, the status sync, the mock's new rules, the `response` field and each route. The new package is held to 100% line and branch coverage.
- One e2e test per path:
  - A product question is answered automatically, then closed by the admin.
  - An approved refund runs once against the external service; the customer's thanks re-plans the run, which suggests closing; Send and close ends it.
  - A rejected password reset is not proposed again, and the ticket closes with nothing sent outside.
  - A customer reply sent while the run is busy is still seen at its next pause.
  - A crash after the action leaves exactly one refund.
- `scripts/demo/13_helpdesk.sh` walks the first three paths through the helpdesk's HTTP API.

## Out of scope

Real authentication, email, attachments, SLAs, assignment to particular admins, search, more than one tenant in the UI, customer replies to a closed ticket (they open a new one), auto-close of any kind, more than one action per turn, action arguments the admin edits, and a real LLM provider beyond the configuration that already exists.

## Decisions

1. **One looping run per ticket:** each turn the LLM proposes a reply, at most one action and maybe a close; the run pauses; the admin's click is carried out and the run goes round again or ends.
2. **Admin buttons:** approve or reject the proposed action (keep open or close), send a message, send and close, close without reply. Every sending button sends what is in the box; an empty box sends nothing.
3. **Editing the draft:** the admin can edit the reply before it's sent. It reaches the node through the approval's `response` field.
4. **Customer follow-ups:** a customer can reply on a live ticket; the reply resumes the paused run so it plans again.
5. **Closing:** only the admin closes a ticket. The assistant can suggest it.
6. **Automatic answers:** they come from a short FAQ for a fictional product, and only on the first turn.
7. **LLM:** the demo runs on the mock. Real mode stays configurable as it is today, and the free providers above are documented for anyone who wants to try them.
