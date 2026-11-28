# Helpdesk: one looping run per ticket

This replaces the single-pass review in the helpdesk PRD (`2026-11-28-helpdesk-demo-prd.md`): a
ticket's run now loops until the admin closes it, with the LLM proposing each next step.

## The idea in one paragraph

Every ticket gets one run, and that run lives until the ticket is closed. The run goes round a
loop. Each time round, the LLM reads the thread and proposes the next step: a drafted reply, at
most one action (a refund or a password reset), and whether it thinks the ticket can be closed.
The run then pauses. The admin edits the draft and clicks one button. The run does what the
button said (runs the action against the outside service, sends the reply) and either goes round
again or ends. Only the admin's click ends it. A product question is still answered by the LLM
on its own the first time, then joins the same loop. When the customer replies, the run re-plans
with the new message.

## The loop

```
                 ┌─ product question ─> answer ──────────────┐
submit ─> classify                                            v
                 └─ anything else ───> acknowledge ─> propose ─> review ══ PAUSE: admin ══╗
                                          ^      ^                                        ║
                                          │      └──── customer replied (re-plan) ────────╣
                                          │                                               ║ admin clicked
                                          └──────── keep open ──── act <══════════════════╝
                                                                    │
                                                                    └── close ──> END (ticket closed)
```

`answer` hands its answer straight to `act` (no pause), so an auto-answer is delivered by the same
code as an admin's reply, then the run goes to `propose` and waits like any other ticket.

## Who decides what

- **The LLM decides** the category (once), the FAQ answer to a product question (once, sent
  without a human), and on every turn the draft, the one action it suggests, and whether to
  suggest closing.
- **The admin decides** everything that reaches the customer after the first auto-answer, every
  action that runs, and when the ticket closes.
- **The LLM never closes a ticket on its own.** I chose this over "auto-close after N hours
  of silence" or "auto-close when the customer says thanks" because: the admin is the one who
  decides when the loop exits; a timed close needs a timer that resumes a paused run, which the
  platform does not have (an approval waits forever), so it would be new platform machinery; and
  a "thanks" rule auto-closing on a wrong guess is a worse demo than one click. Instead the LLM
  *suggests* closing (the `close_ticket` tool), and the panel makes the "...and close" button the
  highlighted one, so closing a solved ticket is one click.

## Every case

| Case | What happens | Human involved? |
| --- | --- | --- |
| Product question ("How do I export my data?") | `classify` says `platform`, `answer` writes the FAQ answer, `act` delivers it. Ticket `answered`. The run then waits with an empty proposal. Admin sees it under "Answered automatically" and clicks **Close without reply** (or replies). | No for the answer. Yes to close. |
| Product question, customer replies "that didn't help" | The reply resumes the run (see "Customer replies"). The LLM now drafts a reply for the admin. Ticket goes to "Needs reply". No more auto-answers on this ticket. | Yes |
| Refund ("I was charged twice") | `acknowledge` posts the receipt at once. `propose` drafts a reply and calls the `issue_refund` tool. Panel shows the draft and the refund buttons. Admin clicks e.g. **Approve refund, keep open**: `act` runs the refund against `external/` once, posts "Action taken: refund (reference ...)" and the reply. Ticket "Waiting on customer". | Yes |
| Password reset ("I'm locked out") | Same, with the `reset_password` tool. | Yes |
| Admin rejects the action | **Reject refund, keep open** or **Reject refund and close**. The action does not run, and the LLM won't suggest it again on this ticket. The draft was written for an approval, so the helpdesk refuses a reject that sends the draft unchanged (422 "edit the reply first"). Clearing the box sends nothing; with keep open, the LLM then drafts a fresh reply that knows the refund was declined. | Yes |
| Admin edits and sends | Every sending button sends what is in the box. An empty box sends no message. | Yes |
| Admin sends a message but doesn't decide the action yet | **Send message**: the reply goes out, the action is left undecided, ticket stays open. | Yes |
| Keep open | The run goes back to `propose`. If the last message is now the admin's, there is nothing to answer: no LLM call, an empty proposal, ticket "Waiting on customer". If the admin sent nothing and the customer's message is still the last one, the LLM drafts again (e.g. "Your refund is on its way") and the ticket goes back to "Needs reply". | – |
| Close | Any "...and close" button, or **Close without reply**. `act` delivers with resolution `closed` and the run ends. | Yes, always |
| Admin closes without the LLM | **Close without reply** is always there, whatever the LLM proposed. | Yes |
| Customer replies while the run waits | The helpdesk stores the message and resumes the paused run with a "customer replied" approve. The LLM re-plans with the new thread and pauses again. The admin's old draft is replaced. | No (automatic) |
| Customer replies while the run is busy (the seconds between a click and the next pause) | The message is stored. When the run next pauses, its proposal says how many customer messages it saw; the helpdesk sees it is behind and resumes it with "customer replied". Nothing is lost. | No |
| Customer says "thanks, that fixed it" | The LLM drafts a short sign-off and calls `close_ticket`. The panel highlights **Send and close**. | Yes, one click |
| Admin clicks on a stale page (the run re-planned underneath) | Every click posts the proposal's `turn`; a mismatch is 409 and the page reloads with the new proposal. | – |
| Action fails | A 5xx or timeout from `external/` raises inside `act`; the node retries up to 5 times, with the same idempotency key. If it still fails, the run fails and the ticket shows "Something went wrong" with **Retry** (platform replay, which resumes at `act` from its checkpoint; the key makes a refund that did land not land twice) and **Close**. | Yes, on failure |
| LLM unsure / LLM returns junk | No tool call means no action buttons, only the reply box. A tool call with an unknown name or bad args is dropped (logged), never shown. An empty draft leaves an empty box. | Yes |
| Someone rejects the run through the platform API | The helpdesk never sends a reject now. If one arrives, the ticket closes (kept from v2). | – |

## Left out, on purpose

Auto-close of any kind; timers and SLAs; more than one admin, assignment, or per-admin queues;
more than one action per turn; action arguments the admin edits (the LLM's arguments are shown,
not editable); refund amounts checked against real orders; customer replies to a closed ticket
(they open a new one); live updates beyond the existing page reload; real auth; email; a real LLM
in the demo (it stays on the mock, real mode works as today); escalation as a third real action.
