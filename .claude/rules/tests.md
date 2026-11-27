---
paths:
  - "**/tests/**"
  - "tests/**"
  - "conftest.py"
---

# Tests

- Tests sit in a `tests/` folder next to the code they test, one behaviour per test,
  named as a sentence (`test_a_second_approval_gets_a_conflict`) with a docstring that
  says what it shows.
- Levels: unit tests are pure (no database, no network beyond loopback, no clock they do
  not control). Anything that needs Docker, or a network service beyond loopback, is
  `@pytest.mark.integration` and runs against the real service from testcontainers. A test
  that serves the simulated external service on loopback in a thread is a unit test. The
  database and the queue are never mocked. End-to-end scenarios in `tests/e2e` carry `@pytest.mark.e2e`; the API fuzz test
  carries `@pytest.mark.fuzz`. `make test` runs only the unit tests.
- Third parties are fakes that speak the real protocol: the simulated external service,
  the mock chat model. No `unittest.mock` stand-ins for our own code; pass a fake that
  implements the protocol.
- Coverage is 100% of lines and branches across every level, child processes included.
  A line no test reaches gets a test or is deleted; nothing is excluded, skipped or
  marked as expected to fail.
- Shared fixtures live in the nearest `conftest.py`: `postgres_url`, `git_repo` and `git`
  are in the root one. Builders and sample graphs go in `tests/support/`.
- A bug fix comes with a test that fails without it.
