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
- **Admin:** sees every ticket. They review drafts, choose the outcome, reply on threads and close tickets.

There is no real authentication. The demo identifies the customer by a name they type, kept in a cookie. `/admin` is open to anyone. This is a local demo, and the README will say so.

## User stories

1. As a customer I submit a ticket with a subject and description, and I see it straight away with the status "Received".
2. As a customer I see my tickets with their status, and open one to read the thread: my message, then any reply.
3. As a customer who asked a product question ("How do I export my data?"), I get an answer within seconds, with no admin involved.
3a. As a customer whose ticket needs a person, I get an automatic acknowledgement within seconds: my ticket number, which team has it, and roughly when they'll reply.
4. As an admin I see a queue of tickets waiting for review, each showing its classification and the drafted reply.
5. As an admin I can edit the draft and then pick one of three outcomes:
   - **Send and close:** the reply goes out and the ticket is closed.
   - **Send, keep open:** the reply goes out and the ticket stays open, because someone still has to act on it, for example to issue the refund.
   - **Reject:** nothing is sent and the ticket is closed with no reply.
6. As an admin I can read auto-answered tickets and add a reply to their thread.
7. As an admin I can reply on any open ticket and close it when it's done.
8. As anyone, I can open "View run" on a ticket and see the dagrunner run behind it: its state, steps and history.

## Ticket statuses

The helpdesk keeps its own ticket state as an explicit state machine on `core/statemachine`, as the repo's rules require:

| Status | Shown as | How it gets there |
|---|---|---|
| `received` | Received / Being triaged | The ticket is submitted and its run is queued or running. |
| `awaiting_review` | Waiting for review | The run is in `awaiting_approval`. |
| `answered` | Answered | The workflow delivered an automatic answer. |
| `open` | Replied, in progress | The admin chose "Send, keep open". |
| `closed` | Closed | The admin chose "Send and close", the admin closed it later, or the draft was rejected. |
| `failed` | Something went wrong | The run failed or was dead-lettered. The admin can retry it with the platform's replay. |

Events: `submit`, `await_review`, `deliver(resolution)`, `reject`, `admin_reply` (allowed in `answered` and `open`), `close`, `fail`. The two run-driven statuses, `awaiting_review` and `failed`, are synced from the run's state whenever the helpdesk reads a ticket. There is no background poller.

## The `helpdesk` workflow

```
classify ──┬── platform ──> answer ──> send(resolution=answered) ──> END
           └── other ─────> acknowledge ──> draft ──> review (pause) ──> send(resolution from admin) ──> END
```

- **acknowledge:** the LLM writes a receipt for the customer (the ticket number, which team has it, and when to expect a reply, sooner for high severity). It goes into the thread straight away under its own idempotency key (`<run_id>:acknowledge`), so the customer knows the ticket landed before any human has looked at it.

- **classify:** the same structured classification as `ticket_triage`, plus a `platform` category for product questions.
- **answer:** the LLM answers from a short FAQ for a fictional product, which is in the prompt (`helpdesk/knowledge/faq.md`).
- **draft:** the same as `ticket_triage`'s draft.
- **review:** `request_approval` with the draft and the classification. On approve, it reads the admin's edited reply and resolution (see "Platform change"). A reject ends the run at the platform as it does today, and the helpdesk closes the ticket.
- **send:** posts `{ticket_id, reply, resolution}` to the helpdesk's `/deliveries` endpoint with the run's stable idempotency key. The reply lands in the thread exactly once, even across a crash. This is the same guarantee demo 06 shows, made visible in a UI.

`ticket_triage` and the `external` service stay as they are, along with their demos.

## Platform change needed

`ApprovalBody` accepts only `{decision, decided_by, comment}`, forbids extra fields, and only `approve` reaches the node. That leaves no way to pass an edited reply or an outcome. I add one optional, generic field:

```
ApprovalBody.response: JsonObject | None   # stored with the approval, handed to the node
ApprovalDecision.response: JsonObject | None
```

The helpdesk sends `{"reply": "...", "resolution": "closed" | "open"}`. The helpdesk's submit form, like every caller, gets a 422 for an input that doesn't match the workflow's input shape (see `input_schema` in the spec). The platform doesn't look inside the object, so other workflows can use it for their own purposes. That keeps it open-closed. It is validated as JSON the same way the approval payload already is, and it shows in run detail under `approvals`.

## The helpdesk app

It is a new top-level package `helpdesk/`, shaped like `external/`: its own small FastAPI service with SQLite through SQLAlchemy, its own Compose service on port 8002, and the same role folders, conventions test and 100% coverage as the rest of the repo.

- **Data:** `tickets` (id, customer, subject, description, status, run_id, classification, created_at) and `messages` (ticket_id, author `customer|assistant|admin`, body, at). `deliveries` keys on the idempotency key, so a repeated send is a no-op.
- **Talking to dagrunner:** server-side over HTTP with `httpx`. Submits use `Idempotency-Key = ticket id`, so a double-clicked submit makes one run. The browser never calls the platform API directly, so the platform needs no CORS change.
- **UI:** server-rendered Jinja2 pages with plain HTML forms and a little CSS. No JavaScript build, no SPA. Pages that show an in-flight ticket refresh every two seconds until it settles.
  - `/`: enter a name, then go to the customer view.
  - `/tickets`: the customer's tickets and the submit form.
  - `/tickets/{id}`: the thread and status.
  - `/admin`: tabs for Needs review, Answered automatically, Open and Closed.
  - `/admin/tickets/{id}`: the thread, the classification, an editable draft with the outcome buttons, a reply box, a close button and a "View run" link.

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
  - A platform question ends `answered`, with an assistant message.
  - A billing ticket goes to `awaiting_review`, then an edited send-and-close ends `closed` with the edited text in the thread.
  - Send-keep-open ends `open`, then an admin reply and close.
  - A reject ends `closed` with no reply.
  - A crash after send leaves exactly one reply in the thread.
- `scripts/demo/13_helpdesk.sh` walks the two main paths through the helpdesk's HTTP API.

## Out of scope

Real authentication, email, attachments, SLAs, assignment to particular admins, search, more than one tenant in the UI, customer replies after submitting, and a real LLM provider beyond the configuration that already exists.

## Decisions

1. **Admin outcomes:** Send and close, Send and keep open, and Reject. Approving always sends, so "approve" is the two send buttons rather than a third one.
2. **Editing the draft:** the admin can edit the reply before it's sent. It reaches the node through the approval's new `response` field.
3. **Customer follow-ups:** none. A customer submits and then reads their thread; replies come from the assistant and admins.
4. **Automatic answers:** they come from a short FAQ for a fictional product, kept in `helpdesk/knowledge/faq.md`.
5. **LLM:** the demo runs on the mock. Real mode stays configurable as it is today, and the free providers above are documented for anyone who wants to try them.
