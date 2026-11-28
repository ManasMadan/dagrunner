# helpdesk

The workflow behind the helpdesk app: a product question is answered from a short FAQ with no
admin, and any other ticket gets an acknowledgement at once, a drafted reply and an admin's review
before the reply goes out. Its settings are in `workflows/helpdesk.yaml`, and its input is
`{"ticket": {"id", "customer", "subject", "description"}}`, declared as `HelpdeskInput`, so the
platform refuses any other shape at submit.

```
classify ─┬─ platform ─> answer ─────────────────────────────> send
          └─ other ────> acknowledge ─> draft ─> review (pause) ─> send
```

## Nodes

- `classify` checks the ticket, then asks the LLM for `{category, severity}` as structured output.
  Categories are platform (a question about the product), billing, technical, account, security
  and other; severity is low, medium or high. An answer that does not fit raises, and the node's
  retry asks again.
- `answer` asks the LLM to answer from the help articles in `knowledge/faq.md`, which go in the
  prompt, and sets the resolution `answered`.
- `acknowledge` asks the LLM for a receipt (the ticket, the team that has it, when to expect a
  reply) and delivers it at once with `kind: "acknowledgement"`, so the customer knows the ticket
  landed before anyone has looked at it.
- `draft` asks the LLM for a reply, then passes the `after_llm` fault point.
- `review` pauses with `{draft, classification}`. On approve it reads the approval's `response`:
  `{"reply": str, "resolution": "closed" | "open"}`, where a missing reply means the draft as it
  is and a missing resolution means closed. A response of any other shape raises
  `UnusableResponse`, a `PermanentError`. A reject ends the run at the platform.
- `send` delivers the reply with `kind: "reply"`, the resolution and who approved it (null on the
  answered path). It retries up to five times.

A delivery is `POST {HELPDESK_URL}/deliveries` with
`{ticket_id, kind, body, resolution, decided_by}` and `Idempotency-Key: {run_id}:{node}`, the same
on every attempt, then the `after_send` fault point. Each LLM call and each delivery is a LangGraph
task, so a node that runs again gets a finished task's saved result; a crash between the
helpdesk's answer and the saved result repeats the delivery, and the helpdesk answers the repeat
with its first delivery.

## The mock LLM

With `LLM_MODE=mock` (the default) the platform's mock chat model answers from
`helpdesk_responder` in `mock_llm.py`. It tells the four prompts apart by the instruction each
starts with (in `prompts.py`) and reads only the ticket after the `Ticket:` line. Anything else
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
  has been moved up the queue. Each category has a fixed draft.

## Settings

`settings.py` builds the chat model from the platform's `LlmSettings` and the HTTP client for
`HELPDESK_URL` (default `http://127.0.0.1:8002`), which waits at most `HELPDESK_TIMEOUT_S`
(default 10 s) on each step of a call, each once per process and only on first use.

## Running it locally

```
python -m helpdesk                                   # in another terminal
python -m managers.helpdesk --input ticket.json --decision approve
```

This runs the whole graph with LangGraph's in-memory checkpointer, with no broker or database, and
writes the final state as one JSON line. The local approval carries no response, so the draft goes
out as it is and closes the ticket.
