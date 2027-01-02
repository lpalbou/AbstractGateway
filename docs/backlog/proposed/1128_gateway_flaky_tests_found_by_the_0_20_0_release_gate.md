
## Progress (2026-11-07, branch `feat/0210-mail-and-fixes`, unreleased)

- **Item 3 done**: `perf.yml` installs on the restored pip cache (`cache-dependency-path: pyproject.toml`, no
  `--no-cache-dir`, pip `--timeout 60 --retries 5`) inside its own `timeout-minutes: 10`; the job bound is 25 so the
  load test keeps its 15. Pinned by `tests/test_perf_workflow_install.py` (red with `--no-cache-dir` back, red with an
  install bound that leaves the test less than 15 minutes). The proof that the install no longer times out is the
  next perf run.
- **Item 4 done**: `test_address_is_never_identity` checks every manifest field (a string holding the host, or the
  port as a value of its own) instead of grepping the serialized manifest;
  `test_the_address_check_finds_an_address_and_ignores_coincidences` proves the check is red on an address written
  into a manifest and green on `…38.248080` and SHA hex.
- **Item 5 done**: `test_base_install_is_remote_light_server` asserts the `abstractavatar` floor `>= 0.1.1` (red at
  0.1.0), and the new `markdown-it-py >= 3.0.0` floor (backlog 1011).
- **Item 6 done**: `kit_release.release_tag` maps the ui-kit version to the oldest abstractuic tag whose
  `ui-kit/package.json` carries it (0.9.15 -> v0.10.2, 0.9.16 -> v0.10.3 on the real checkout); the drift pins rebuild
  the islands bundle from that tag and byte-compare it, and fail with the fix (never skip) when no tag carries the
  version, the kit's packages are not installed, or an `ABSTRACTUIC_SRC` kit is not built. Only a checkout with no
  abstractuic beside it (CI, ci_local) still skips.
- Items 1 and 7: `a86ddab9`, `a6d4b689` and `ce55cc8f` are in this branch's base. Items 2 and 8 and the
  `automation.pause` question were not looked at here.

## Two more observed (2027-01-02, the 1222 push gate's full-suite receipt, branch `swarm`)

Both failed in the 6,024-test receipt run and reproduce intermittently when
hammered alone; both are PRE-EXISTING — the baseline at origin/main
(`c9f523f7`, before the branch) fails at the same or higher rate than the
branch, and the branch touches neither path (`git diff origin/main..swarm
--name-only` has no `model_host.py`, no runs-listing code, and neither test
file).

- `test_gateway_sigterm_bounded_shutdown.py::test_sigterm_with_a_live_stream_exits_zero_within_the_budget`
  — NOT a budget miss: the shutdown finishes in ~2.4 s of the 5 s budget, but
  the serve process dies with exit -6 (SIGABRT): `Fatal Python error:
  _enter_buffered_busy: could not acquire lock for <_io.BufferedWriter
  name='<stderr>'> at interpreter shutdown, possibly due to daemon threads` —
  the crashing thread is `model_host.py` `_warm_loop` → `_mh_ensure()`
  writing stderr while the interpreter finalizes. Fail rates: 5/8 at the
  c9f523f7 baseline, 2/6 on `swarm`. The fix shape: the warm loop must stop
  (or stop writing) before interpreter finalization — join it in the stop
  staging, or guard its stderr writes with a shutdown flag.
- `test_gateway_runs_listing_coalesced.py::test_a_listing_asked_after_a_write_never_joins_an_older_computation`
  — intermittent, 2/8 at the baseline, 1/8 on `swarm`; a timing-sensitive
  join-vs-recompute race assertion. Not yet root-caused; reproduce with a
  loop of the single test.
