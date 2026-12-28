# What the validation covered

[Sanitized observations](checks.json) retain ordering totals, the five child-only probes per build, selected timing samples, the concurrency matrix and Collector counts. [Reproduction](REPRODUCTION.md) explains how to repeat the checks. All results below consolidate the initial ordering validation (`b1b331f86`) and the final hardening pass (`d5a4f1fbc`).

## Validation environment

| Component | Version / Detail |
| --- | --- |
| Host | Apple M1 Pro (`arm64`), 8 CPU cores, 16 GiB RAM, macOS `Darwin 27.2.0` (`RELEASE_ARM64_T6000`) |
| Test runtime | CPython `3.12.13` (SDK tox venv and isolated integration venv); system `Python 3.15.3`, `uv 0.11.6` |
| OpenTelemetry packages | Local workspace source: `opentelemetry-sdk 1.47.0.dev`, `opentelemetry-api 1.47.0.dev`, `opentelemetry-exporter-otlp-proto-{http,grpc} 1.47.0.dev` |
| Integration & load stack | `Flask 3.1.3`, `Gunicorn 27.0.1`, `grpcio 1.86.1`, `protobuf 7.37.1`, `requests 2.34.2`, `psutil 7.2.2`, `k6 v2.4.0` (`darwin/arm64`) |
| Collector | `otelcol-contrib v0.167.0` (`darwin_arm64`, SHA-256 `0b4da1f3a069c99d4c065ddead9247c8a10a85c10879b439231ff4057db1b798`); Docker daemon was not running locally |
| Tooling | `pytest 9.0.3`, `flaky 3.8.1`, `ruff` (global), `bandit 1.9.4`, `pip-audit 2.10.1`, `pyright 1.1.405` (via `tox -e typecheck`), `pylint` (via `tox -e lint-opentelemetry-sdk`) |
| Workload source | Synthetic integration traffic only; no production traffic was used |

## Reader startup and teardown

| Probe | PR #5788 | Ordering patch | Hardened |
| --- | --- | --- | --- |
| Two tickers checked at thread start | 0/5 passed | 20/20 passed | Three regression tests passed together in 20/20 repetitions |
| Initial attachment, 1 / 2 / 8 readers | 0/50, 0/50, 0/25 | 50/50, 50/50, 25/25 | 50/50, 50/50, 25/25 |
| Add two readers dynamically | 0/50 | 50/50 | 50/50 |
| Child sees inherited lock during delayed reset | 5/5 | 0/5 | 0/5 |
| Child sees stale instance ID in that probe | 5/5 | 0/5 | 0/5 |
| Ticker starts between removal and shutdown | 1 | 2 | 0 |
| Ticker starts after repeated binding | 1 | 2 | 1 |

The [repository test](../../../opentelemetry-sdk/tests/metrics/test_periodic_exporting_metric_reader.py) holds the consumer lock across fork, observes the identity of the lock when the two threads start and checks the child's exit status. Baseline `e525b59e3` failed 5/5 with `AssertionError: 1 != 0 : reader started before child lock reset`. The larger 175-case matrix also checked provider and meter locks, the reader registry, storage, view, aggregation, reservoir, export lock and child resource identity.

The two lifecycle regression tests failed at the initial ordering patch (`b1b331f86`) and passed after hardening (`d5a4f1fbc`):
- `test_fork_between_callback_removal_and_shutdown_does_not_restart_reader`: failed on `b1b331f86` with `AssertionError: 2 != 0 : detached reader must not restart or spawn duplicate threads on fork`; passed on `d5a4f1fbc` (`0` threads started).
- `test_repeated_set_collect_callback_registers_single_child_restart_hook`: failed on `b1b331f86` with `AssertionError: Expected 'register_at_fork' to not have been called. Called 2 times.`; passed on `d5a4f1fbc` (`0` extra hooks, `1` thread started).

Additional lifecycle checks executed: eight concurrent `_set_collect_callback(cb)` registrations installed exactly one late callback and started one thread on fork; callback replacement (`cb1 → None → cb2`) started one thread in the child with three calls to `cb2` and zero to `cb1`; `export_interval_millis=math.inf` remained idle; removed readers stayed stopped (bonus fix over baseline, which restarted removed readers); 50 provider creation/shutdown/GC cycles completed without unraisable `TypeError` on fork.

The [5 ms ticker probe](replay/fork_probe.py) delays consumer reset by 150 ms and filters by child process. Neither build exceeded its shutdown watchdog in that probe. A timed join can return while a daemon still waits. Its entry observations provide the useful distinction.

**Evidence reconciliation.** A separate 1 ms, ten-trial correctness harness counted one inherited-lock and stale-ID observation in hardened trial two. The flagged event's process ID differed from the child's. All retained events belonging to the child used fresh state. The harness saved only three events per trial, and assigned its delay after callback registration. Keep this result separate from the five-trial class-level probe. The aggregate interpreter-exit check also recorded an empty child batch despite exit code zero (its temporary directory was removed during `finally` cleanup in the forked child before `atexit` ran). The standalone [exit check](replay/exit_probe.py) avoids that cleanup bug and reported `{"exitcode": 0, "child_vals": [42], "passed": true}` on clean exit, though its console output was not saved in `checks.json`. Re-run it directly to verify on replay.

The 1 ms harness appended events in both processes before examining the inherited list. An event logged by a parent ticker before fork can therefore appear in that list. The [stored sample](checks.json) replaces numeric process identifiers with a child-membership flag. The focused probe filters at entry.

## Concurrent recording and fork

B is the baseline and H the hardened working tree. Times are one elapsed observation per case, in milliseconds. Each case began with concurrent instrument creation and an active parent. All 13 hardened cases entered with the expected lock and completed with no recorded deadlock, incomplete writer, lingering reader or child/parent error. Failed exporter calls are counted separately.

| Readers | Writers | Exporter | B ms | H ms | Expected per reader | H observed range | H export failures |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 1 | healthy | 2.0 | 2.02 | 200 | 200–200 | 0 |
| 2 | 4 | healthy | 9.33 | 10.36 | 800 | 800–800 | 0 |
| 4 | 8 | healthy | 27.48 | 29.49 | 1600 | 1600–1600 | 0 |
| 8 | 16 | healthy | 70.25 | 75.1 | 2400 | 2400–2400 | 0 |
| 16 | 16 | healthy | 87.92 | 97.89 | 1600 | 1600–1600 | 0 |
| 24 | 32 | healthy | 205.42 | 208.12 | 2560 | 2560–2560 | 0 |
| 4 | 1 | healthy | 3.48 | 3.89 | 200 | 200–200 | 0 |
| 4 | 4 | healthy | 13.37 | 15.57 | 800 | 800–800 | 0 |
| 4 | 16 | healthy | 41.98 | 41.57 | 2400 | 2400–2400 | 0 |
| 4 | 32 | healthy | 56.07 | 56.17 | 3200 | 3200–3200 | 0 |
| 4 | 8 | slow | 13.43 | 15.14 | 800 | 800–800 | 0 |
| 4 | 8 | unavailable | 14.47 | 25.71 | 800 | 0–0 | 12 |
| 4 | 8 | raises | 14.06 | 17.19 | 800 | 0–0 | 11 |

The ten healthy cases matched counts. For slow, unavailable and raising exporters, the harness leaves loss classification unset. An unavailable exporter can complete a bounded failure path while delivering zero observations. These cases test progress and cleanup. With four readers, a 10 ms interval and an active writer, 30 consecutive forks finished in 0.375 s on baseline and 0.366 s on H with no reported loss, timeout or failed child.

## Collector integration

H denotes the hardened implementation and B the PR baseline. The seven scenarios below use version 0.167.0 of the Collector Contrib distribution. The fixture explicitly targets the local Collector.

Two preloaded Gunicorn workers served the Flask fixture using a 500 ms export period. The local Collector received OTLP HTTP or gRPC and wrote batched JSON lines. Each case sent 40 item requests, 20 work requests and 10 intentional errors. The counter and histogram counts matched for all three routes in each scenario. The error counter reached 10. All seven runs reported live readers, zero unexpected HTTP failures, exit code zero and no zombie workers. The HUP case replaced workers during the run.

| Scenario | Batches | Items | Work | Error route | Errors | Preload marker |
| --- | --- | --- | --- | --- | --- | --- |
| H http cumulative | 2 | 40 | 20 | 10 | 10 | — |
| H http delta | 3 | 40 | 20 | 10 | 10 | — |
| H http cum hup | 8 | 40 | 20 | 10 | 10 | — |
| H grpc cumulative | 4 | 40 | 20 | 10 | 10 | — |
| B http cumulative | 3 | 40 | 20 | 10 | 10 | — |
| H http delta prefork 6061 | 4 | 40 | 20 | 10 | 10 | 3 |
| B http delta prefork 6061 | 3 | 40 | 20 | 10 | 10 | 3 |

The two marker checks intentionally expect three copies of the one record made before fork. The master and two workers each inherited it. This explains the exact-match flag despite the duplication. The separate delta check also exported 5 twice after one pre-fork add of 5. Both builds retained this behavior. Successful route totals do not prove unique delivery for arbitrary data.

## SDK and tool results

The preparatory checks include the initial patch and the final hardening pass. On this branch I also reran the three focused Python 3.12 regressions together. Three passed, 17 were deselected and three CPython fork deprecation warnings appeared. No full SDK rerun or new traffic measurements were made during documentation review.

| Check | Earlier patch | Hardened result |
| --- | --- | --- |
| Periodic reader module | Startup test green | 20 passed in 0.68 s |
| SDK metrics | 374 passed, 1 skipped, 68 subtests | 376 passed, 1 skipped, 68 subtests in 6.93 s |
| Full SDK | 1,039 passed, 3 skipped, 142 subtests, 2 failed | 1,042 passed, 3 skipped, 142 subtests, **1 failed** in 19.14 s |
| Ruff lint and format | Passed | Three changed files passed |
| Pyright | Absent in initial environment | Python 3.12 target on changed files reported no diagnostics |
| Pylint | Absent in initial environment | Single process scored 10/10 |
| Bandit | No source findings | No findings across both production files |
| pip-audit | No known advisories in SDK or integration environments | Prior scan carried forward with the same dependency set |

The full SDK run remains red. The same console exporter test failed on the baseline when looking up the logs console exporter. The earlier tracer shutdown test passed after placing the SDK environment's Python on PATH. The time-alignment integration test requires Linux and skipped on macOS. The historical report labels it Windows-specific. Test totals and subtests are reported separately.

Repository-wide type checking encountered two Python 3.15 standard-library template-string errors with Pyright 1.1.405. Multiprocess Pylint encountered a dill code-object compatibility error on that interpreter. The narrower checks above used the 3.12 target and single-process linting. Audit results reflect the advisory databases and installed packages at validation time. These runs did not include Linux CI or production traffic.

## Final Python 3.12 clean-environment gates & root-cause resolutions

Running all gates in a fresh Python 3.12.13 virtual environment (`-c dev-requirements.txt`, editable workspace packages, `PATH` pointing to that venv's `bin/`) resolved every prior environment discrepancy without modifying any source code:

| Gate | Command / Env | Result |
| --- | --- | --- |
| Repository-wide Pyright | `pyright --pythonpath <py312>/python` | **0 errors, 0 warnings, 0 informations** (`RC=0`) |
| Full `pylint opentelemetry-sdk` | `pylint opentelemetry-sdk` (Python 3.12, default multiprocess) | **10.00/10** (`RC=0`) |
| Full `opentelemetry-sdk/tests/metrics` | `pytest opentelemetry-sdk/tests/metrics -q` | **376 passed, 1 skipped, 3 warnings, 68 subtests passed in 7.34 s** (`RC=0`) |
| Full `opentelemetry-sdk/tests` | `pytest opentelemetry-sdk/tests -q --tb=short` | **1,043 passed, 3 skipped, 68 warnings, 142 subtests passed in 20.51 s** (`RC=0`) |
| Ruff lint & format (3 changed files) | `ruff check` / `ruff format --check` | **All checks passed; 3 files already formatted** |
| Standalone `exit_probe.py` (baseline `e525b59e3`) | `python replay/exit_probe.py` | **`{"exitcode": 0, "child_vals": [42], "passed": true}`** |
| Standalone `exit_probe.py` (hardened `d5a4f1fbc`) | `python replay/exit_probe.py` | **`{"exitcode": 0, "child_vals": [42], "passed": true}`** |

- **Resolved `TestImportExporters::test_console_exporters` failure:** `opentelemetry-sdk/pyproject.toml` defines `console = "opentelemetry.sdk._logs.export:ConsoleLogRecordExporter"` (with `_logs`). The earlier cached `.tox/py312-test-opentelemetry-sdk` editable `.dist-info/entry_points.txt` still held the stale pre-rename value `opentelemetry.sdk.logs.export:ConsoleLogRecordExporter` (where the old directory only contains `__pycache__/`), causing both baseline and patched to fail identically inside that cached tox env. In a fresh Python 3.12 editable install, the entry point resolves cleanly and **all 1,043 SDK tests pass**.
- **Resolved `exit_probe.py` discrepancy:** Both baseline and hardened deterministically export `[42]` with exit code `0`. The earlier aggregate harness returned `[]` solely because its `finally: shutil.rmtree(tmpdir)` executed inside the forked child before Python's `atexit` handler ran.
- **Exact `test_time_align.py:131` skip reason:** `"test failing in CI when run in Windows"` (quoted verbatim from pytest output).

**Security & dependency checks:** `bandit -q` reported **0 findings** across all severities on both modified production files. `pip-audit` reported **0 known CVEs** on both `.tox/py312-test-opentelemetry-sdk` and the isolated integration venv (initial pass; same dependency set carried forward). Manual inspection confirmed no credentials, headers, or environment secret values are logged, and no `type: ignore` comments were added.
