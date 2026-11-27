# core/errors

`BaseError` is the base of every error in the repo, and also the form an error is stored in: a
run's or a step's `error` is a `BaseError`. It carries five fields:

- `type`, a short code. Each subclass sets its own as a class attribute (`invalid_entity`,
  `permanent_error`); the retry classifier sets a foreign exception's class name when it wraps
  one.
- `message`, what went wrong, in words.
- `permanent`, whether a retry could ever help. Each subclass sets its own default.
- `node`, the node that raised it, when one is known.
- `traceback`, the formatted traceback, once the classifier has taken it.

Two errors are equal when those five fields are, and only those. That keeps a run holding an
error comparable by value, and it makes an error unhashable. A subclass's own attributes (the
machine and state of an `InvalidTransition`, say) describe the error but do not take part.

`with_node(node)` and `replace(message=, node=, traceback=)` return a copy of the same class with
the same extra attributes. They copy the attributes rather than call the constructor again,
because a subclass's constructor takes its own arguments; `replace` also sets `args` to the new
message, so `str()` and a pickled copy agree with it. For the same reason `__reduce__` rebuilds an
error from its class, `args` and attributes, so every subclass survives `pickle`, `copy.copy` and
`copy.deepcopy`.

Each module's errors live in its own `errors/` folder: `base_error.py` defines
`<Module>Error(BaseError)` and every concrete error has its own file. `tests/test_conventions.py`
fails on an error that does not inherit `BaseError` or lives anywhere else.

`InvalidEntity` is raised when a value is built with fields that cannot all be true at once.

`Problem` (`problem_schema.py`) is the shape every HTTP error leaves the API in, the problem
details of RFC 9457 sent as `application/problem+json`: `type` (the error's short code, or
`about:blank` for a plain HTTP error), `title`, `status` and `detail`, and on a 409 the run's
`state` and its `allowed_actions`. `problem_responses(*statuses)` declares those statuses on a
route with the schema inline under `application/problem+json`, so the OpenAPI document names
the media type that is really sent.
