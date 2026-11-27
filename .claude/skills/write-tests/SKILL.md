---
name: write-tests
description: Write tests for dagrunner at the right level, with the right fixtures and markers. Use when adding behaviour, fixing a bug, or closing a coverage gap.
---

# Write tests

1. **Find where they go.** Tests sit in the `tests/` folder of their module or `core`
   package: `modules/retry/tests/test_exponential_backoff.py` tests
   `modules/retry/services/exponential_backoff.py`. End-to-end
   scenarios go in `tests/e2e/`, the API fuzz test in `tests/fuzz/`, shared sample graphs,
   fakes and builders in `tests/support/`.
2. **Pick the level.**
   - Unit: pure rules (state machines, retry delay, error classifier, limit rules,
     settings validation, the supervision table). No network, no database, a `Clock`
     you control. No marker.
   - Integration: anything that touches Postgres, RabbitMQ or HTTP. Mark the module
     `pytestmark = pytest.mark.integration` and use the real services: the
     `postgres_url` fixture from the root `conftest.py`, and the RabbitMQ fixture once
     the queue adapter exists. Never mock the database or the queue.
   - End-to-end: `@pytest.mark.e2e`, the services as subprocesses against testcontainers.
   - Fuzz: `@pytest.mark.fuzz`, only the API test driven from `openapi.json`.
3. **Write each test.** One behaviour, named as a sentence, with a docstring. Arrange
   with builders, act once, assert what matters. Third parties are fakes that speak the
   real protocol (the simulated external service, the mock chat model). Git hooks and
   scripts use the `git_repo` and `git` fixtures, a temporary repository.
4. **See it fail.** For new code, run the test before the code exists and check it fails
   for the reason you expect: `uv run pytest path/to/test_file.py -q` (add `-m
   integration` for integration tests).
5. **Make it pass, then cover everything.** `make coverage` must report 100% of lines
   and branches. Do not skip, mark as expected to fail, or exclude anything; a line no
   test can reach is deleted.

## Done when

The verify skill passes, including `make test-integration` for integration tests.
