# modules/retry

When a node fails, its segment ends and the platform decides what happens next. Retries are the
platform's, not LangGraph's: the run waits in `retry_wait`, holding no worker, and is
dispatched again later. This module holds the two pieces that decision needs, and the settings
they read.

**`DefaultErrorClassifier`** (`services/default_error_classifier.py`) turns the exception a
node raised into a `BaseError`. It runs in the child process, where the exception object
exists. A `BaseError` comes back as its own class, with its own attributes, on a copy that has
the node and the traceback filled in where they were missing. Any other exception is wrapped in
a `BaseError` whose `type` is its class name. Either way the result is permanent, so the run
fails without retrying, when the exception or any explicit cause of it is:

- a permanent `BaseError`, such as `PermanentError` (or a subclass), which workflow code raises
  on purpose;
- a pydantic `ValidationError`;
- a `MemoryError`;
- an `httpx.HTTPStatusError` with a 4xx status other than 408 and 429.

Everything else retries. The causes are the explicit `raise ... from` chain, so
`raise RuntimeError(...) from PermanentError(...)`, `raise SomeModuleError(...) from
PermanentError(...)` and `raise BaseError(...) from <an httpx 404>` are all permanent. The
implicit `__context__` is ignored, since an error raised while handling another was not
necessarily caused by it, a chain that loops is followed once, and an `ExceptionGroup` is not
looked inside.

The message keeps its last `MESSAGE_LIMIT_BYTES` (2 KB) and the traceback its last
`TRACEBACK_LIMIT_BYTES` (8 KB), the module's two tunables in `constants/retry_constants.py`.
Lone surrogates are written as backslash escapes, and an exception whose `__str__` fails gets a
placeholder message.

**`ProviderErrorClassifier`** (`services/provider_error_classifier.py`) wraps another classifier
and can only make its result permanent. An LLM provider's SDK raises its own exception classes,
which the default classifier does not know and so retries; what the Anthropic and OpenAI SDKs'
errors share is an integer `status_code`. When the exception or an explicit cause carries 400,
401, 403, 404 or 422 (a bad request, a bad key, no access, an unknown model, a refused input),
the result becomes permanent. Any other status (408, 409, 429, 5xx) and an error with no status
(a dropped connection, a timeout) keep retrying. It marks a copy, so the raised error is left as
it was. `build_error_classifier()` in `retry_module.py` chains the two, and the segment app uses
it.

**`ExponentialBackoff`** (`services/exponential_backoff.py`) decides whether to retry and how
long to wait. `attempt` is the number of the attempt that just failed, counting from 1, and
attempts are counted per node. It retries when the error is not permanent and
`attempt < max_attempts`, since `max_attempts` counts the first try; otherwise it answers
`RetryDecision(False, 0.0)`. When it retries, the delay is

```
min(max_delay_s, initial_delay_s * backoff_factor ** (attempt - 1)) * (0.5 + 0.5 * rand())
```

The random factor spreads out runs that failed together. `rand` is passed in, so tests fix it
and the app passes `random.random`.

| Name | What it is |
| --- | --- |
| `RetrySettings`, `RetryDecision` | the settings a node retries with and the policy's answer, in `dto/` |
| `RetryPolicy`, `ErrorClassifier` | the protocols, in `protocols/` |
| `ExponentialBackoff`, `DefaultErrorClassifier`, `ProviderErrorClassifier` | the policy and the classifiers, in `services/` |
| `RetryError`, `PermanentError`, `InvalidAttempt` | the module's base error, the permanent one workflow code raises, and the one the backoff raises for an attempt below 1, in `errors/` |

Everything above is importable from `modules.retry`, which imports only `core`; the builder is
in `modules.retry.retry_module`.

Extending it: a different retry rule is a new class behind `RetryPolicy`, and a different way of
reading errors a new class behind `ErrorClassifier`; each is passed in where the old one was.
A workflow's own permanent error subclasses `PermanentError`.
