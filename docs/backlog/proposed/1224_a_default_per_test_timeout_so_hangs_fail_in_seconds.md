# 1224: A default per-test timeout so a hang fails in seconds, not 90 CI minutes

> Package: AbstractGateway

## Metadata
- Created: 2027-01-01
- Status: Proposed
- Completed: N/A
- Source: adversarial review of the disconnect-watch spin fix (2027-01-01): both suite hangs cost ~3 hours each locally; in CI a hang is only caught by the job-level `timeout-minutes: 90`.

## Current code reality

`pytest-timeout` is not a dev dependency, no default `--timeout` exists in
addopts, and CI relies on the workflow's 90-minute job timeout. A test that
hangs (the event-loop spin class, an uninterruptible wait) burns the whole
budget before anything goes red, and the failure names the job, not the test.

## Scope and expected outcome

Add `pytest-timeout` to the dev extra and a default per-test timeout in
addopts, sized above the slowest legitimate test (cold service boots run ~60s
under load; real-model e2e tests run minutes — measure before pinning).
Document the escape hatch (`@pytest.mark.timeout`) for the known-slow tests.
A hanging test then fails in seconds-to-minutes WITH its own name and a stack.

## Validation

A deliberately hanging scratch test fails inside the chosen budget with the
test's name in the report, locally and in CI.
