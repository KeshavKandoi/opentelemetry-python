# Periodic metric reader startup after fork

**PR #6187 follow-up.** [Current reader validation](REVIEW_VALIDATION.md) covers manual export, the shutdown condition, residual lifecycle risks and new paired measurements. The earlier runs below used different revisions.

A child can start collecting before the SDK replaces locks inherited from the parent. A reader waiting on the old lock can stay blocked even when every subsequent collection uses a fresh lock. This branch delays the first collection by a provider-bound periodic reader until the consumer and provider have run their child callbacks.

**Review scope.** [PR #5788](https://github.com/open-telemetry/opentelemetry-python/pull/5788) supplies child lock reinitialization. This contribution changes the order of reader startup and handles repeated registration and removal. [Issue #3697](https://github.com/open-telemetry/opentelemetry-python/issues/3697) prompted the investigation. Its partial traceback does not establish that the application forked or that this race caused the reported stall.

## Review the change

| Revision | Role |
| --- | --- |
| `e525b59e3d0b26258a690fc6383b6d1de542e201` | PR #5788 head used as the baseline |
| `a20dc88d1c71df65bab2ff6933f74c355aa94e71` | Initial ordering change and deterministic regression |
| `b1b331f86ba0352d5f065c905c6b6d1a5b05d70e` | Initial ordering patch complete (before lifecycle hardening; **legacy `load.json` k6 runs used this revision**) |
| `d5a4f1fbcdae01e75c72940adfacb18c8f69c503` | Hardened review branch with lifecycle fixes and two additional regressions (**final replay, keep-alive k6, 5-round benchmarks, Python 3.12 gates, Collector E2E, and SDK tests**) |
| `e73f91c0f` | Documentation commit containing these notes at the start of final production-readiness validation |

Original validation snapshots were captured on the working trees corresponding to these revisions (`e525b59e3..b1b331f86` diff SHA-256 `4258c2435f1f3a56ca2a5a2b106bb044118ebc47daccfb9c5053e29b90e63a90`; `b1b331f86..d5a4f1fbc` diff SHA-256 `669e90dd8b564738b8f4643a24c90581f0d531756764bd237c0a6efd0dadd127`). The measurements have no independent build attestation.

- [MeterProvider](../../../opentelemetry-sdk/src/opentelemetry/sdk/metrics/_internal/__init__.py) registers its child callback before binding the readers.
- [MetricReader and PeriodicExportingMetricReader](../../../opentelemetry-sdk/src/opentelemetry/sdk/metrics/_internal/export/__init__.py) separate early export-lock replacement from the restart of attached readers. A per-reader guard limits registration to one late callback.
- [Fork regressions](../../../opentelemetry-sdk/tests/metrics/test_periodic_exporting_metric_reader.py) check startup, detachment and repeated binding.

## Evidence at a glance

- **Fork ordering & lifecycle:** Lock-order matrix improved from **0/175 to 175/175**. Hardening eliminated both duplicate-start cases (`2 → 0` in the removal window, `2 → 1` on repeated binding). All 13 concurrency cases and 30 repeated forks completed cleanly. `exit_probe.py` passed on both baseline and hardened (`{"exitcode": 0, "child_vals": [42], "passed": true}`).
- **Real-world public log replay ([final_validation.json](final_validation.json)):** **6,400,000** sanitized HTTP requests replayed against localhost Gunicorn (`gthread` 4×16, keep-alive) + Flask + local OTel SDK + `otelcol-contrib` v0.167.0 across NASA HTTP July 1995 and FIFA World Cup 1998 (`100k`, `500k`, `1M` × baseline and hardened): **0.00% HTTP failures, 0 dropped iterations, 0 Gunicorn errors, 0 zombies, 6,400,000/6,400,000 exact Collector request counts** (`5,021–5,312` sustainable ok req/s).
- **Keep-alive k6 stress (50 / 100 / 200 / 500 VUs, hardened vs baseline):** Eliminated the earlier `sync` + `Connection: close` macOS ephemeral port failures: **0.00%** failure at 50 and 100 VUs (`~4,646–4,691` ok req/s), **0.09%** at 200 VUs (`~5,227–5,251` ok req/s), and `0.64%` (hardened) / `3.19%` (baseline) at 500 VUs with **0 Gunicorn errors**.
- **Clean Python 3.12 quality gates:** Repository-wide `pyright`: **0 errors, 0 warnings, 0 informations**; full `pylint opentelemetry-sdk`: **10.00/10**; full `opentelemetry-sdk/tests/metrics`: **376 passed, 1 skipped**; full `opentelemetry-sdk/tests`: **1,043 passed, 3 skipped, 0 failed** (root-caused the earlier `test_console_exporters` failure to a stale editable `.dist-info/entry_points.txt` in the cached tox env).
- **5-round deep microbenchmark (`n=50,000`/round = `250,000`/build):** Earlier `−3.62%` histogram delta was a single OS scheduling preemption outlier; median histogram throughput is **213,825 vs 213,086 ops/s (−0.35%)** and p50 is **4.533 vs 4.542 µs (+0.19%)**. Illustrative cost per 1M successful requests at 1M log replay is **`\$0.0108–\$0.0109` on both builds**.

| Review question | Evidence |
| --- | --- |
| How can a child wait forever? | [Root cause and reader lifecycle](ROOT_CAUSE.md) |
| Which checks passed and what failed? | [Tests, integration and tooling](TEST_RESULTS.md) |
| Which build did each measurement use? | [Benchmarks, replay, and raw summaries](BENCHMARKS.md) |
| How can I check it locally? | [Reproduction](REPRODUCTION.md) |
| Final replay, keep-alive k6, 5-round & gate data | [final_validation.json](final_validation.json) |
| Bottleneck attribution & 68-run randomized stress | [bottleneck_and_stress.json](bottleneck_and_stress.json) |

## Remaining limits

Inherited delta observations can still be exported by more than one process. See [the separate delta issue](https://github.com/open-telemetry/opentelemetry-python/issues/6061). The evidence covers POSIX fork on one machine (Apple M1 Pro, macOS Darwin 27.2.0, CPython 3.12.13) and synthetic workloads only. No production traffic was used.

*Note on upstream PR scope:* This directory is a standalone review/evidence bundle and should stay **outside** the upstream PR diff, which contains only the three SDK and test files listed above.
