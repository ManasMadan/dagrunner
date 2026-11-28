# ticket_triage

A sample workflow: classify a support ticket, draft a reply, wait for a human if the ticket is
high severity, then send the reply to the external service. Its settings are in
`workflows/ticket_triage.yaml`, and its input is `{"ticket": {"subject": ..., "description": ...}}`, declared as `TriageInput`, so the
platform refuses any other shape at submit.

```
classify -> draft -> approval (high severity only) -> send
```

## Nodes

- `classify` checks the ticket, then asks the LLM for `{category, severity}` as structured output.
  If the answer is not JSON or does not fit, I ask once more, showing the model its answer and
  the error; a second bad
  answer raises `UnusableClassification`, a `PermanentError`, so the run fails without retrying.
  Categories are billing, technical, account, security and other; severity is low or high.
- `draft` asks the LLM for a reply, then passes the `after_llm` fault point.
- `after_draft` sends a high severity ticket to `approval` and a low one straight to `send`.
- `approval` pauses the run with the draft and the classification until a human approves.
- `send` posts the ticket, the classification and the reply to the external service with
  `Idempotency-Key: {run_id}:send`, the same on every attempt, then passes the `after_send` fault
  point. The service's answer is the run's `delivery`.

Each LLM call and the send are LangGraph tasks (`ask_for_classification`, `ask_for_reply`,
`post_delivery`), so a node that runs again gets a finished task's saved result. A task's result is
saved a moment after it returns, so a crash in that moment repeats the task. For the send, the
stable key makes the service answer the repeat with its first answer, and only one delivery is
stored; a service that did not dedupe would store two.

## The mock LLM

With `LLM_MODE=mock` (the default) the platform's mock chat model answers from `triage_responder`
in `mock_llm.py`. It tells the two prompts apart by their first line, `TASK: classify` or
`TASK: reply`, and reads only the ticket text after the `Ticket:` line, so the instructions above
it never change the answer. Anything else raises `UnknownPrompt`.

- Severity is `high` when the text contains `outage`, `breach` or `data loss`, else `low`.
- The category is the first that matches: security (`breach`, `phishing`, `hacked`), billing
  (`invoice`, `refund`, `charge`), account (`password`, `login`, `account`), technical (`error`,
  `crash`, `outage`, `bug`, `data loss`), else other. Matching ignores case.
- The reply is a fixed text per category.

## Settings

`settings.py` is where this manager builds what its nodes use, each once per process and only on
first use: the chat model, from the platform's `LlmSettings` (`LLM_MODE`, `LLM_MODEL` and
`MOCK_LLM_DELAY_S`), and the HTTP client for `EXTERNAL_URL` (default `http://127.0.0.1:8001`).

## Running it locally

```
python -m external                                   # in another terminal
python -m managers.ticket_triage --input ticket.json --decision approve
```

This runs the whole graph with LangGraph's in-memory checkpointer, with no broker or database, and
writes the final state as one JSON line. Without `--decision` a high severity ticket stops at
approval and prints the approval payload; with `--decision reject` it ends there.
