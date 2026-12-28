# Periodic metric reader startup after fork

A child can start collecting before the SDK replaces locks inherited from the parent. A reader waiting on the old lock can stay blocked even when every subsequent collection uses a fresh lock. This branch delays the first collection by a provider-bound periodic reader until the consumer and provider have run their child callbacks.

**Review scope.** [PR #5788](https://github.com/open-telemetry/opentelemetry-python/pull/5788) supplies child lock reinitialization. This contribution changes the order of reader startup and handles repeated registration and removal. [Issue #3697](https://github.com/open-telemetry/opentelemetry-python/issues/3697) prompted the investigation. Its partial traceback does not establish that the application forked or that this race caused the reported stall.

## Review the change

| Revision | Role |
| --- | --- |
| `e525b59e3d0b26258a690fc6383b6d1de542e201` | PR #5788 head used as the baseline |
| `a20dc88d1c71df65bab2ff6933f74c355aa94e71` | Initial ordering change and deterministic regression |
| `b1b331f86ba0352d5f065c905c6b6d1a5b05d70e` | Initial ordering patch complete (before lifecycle hardening; **k6 runs used this revision**) |
| `d5a4f1fbcdae01e75c72940adfacb18c8f69c503` | Hardened review branch with lifecycle fixes and two additional regressions (**microbenchmarks, matrix, Collector E2E, and SDK tests used this revision**) |

Original validation snapshots were captured on the working trees corresponding to these revisions (`e525b59e3..b1b331f86` diff SHA-256 `4258c2435f1f3a56ca2a5a2b106bb044118ebc47daccfb9c5053e29b90e63a90`; `b1b331f86..d5a4f1fbc` diff SHA-256 `669e90dd8b564738b8f4643a24c90581f0d531756764bd237c0a6efd0dadd127`). The measurements have no independent build attestation.

- [MeterProvider](../../../opentelemetry-sdk/src/opentelemetry/sdk/metrics/_internal/__init__.py) registers its child callback before binding the readers.
- [MetricReader and PeriodicExportingMetricReader](../../../opentelemetry-sdk/src/opentelemetry/sdk/metrics/_internal/export/__init__.py) separate early export-lock replacement from the restart of attached readers. A per-reader guard limits registration to one late callback.
- [Fork regressions](../../../opentelemetry-sdk/tests/metrics/test_periodic_exporting_metric_reader.py) check startup, detachment and repeated binding.

## Evidence at a glance

The [lock-order matrix](TEST_RESULTS.md) improved from **0/175 to 175/175**. Hardening eliminated both duplicate-start cases. All 13 concurrency cases and 30 repeated forks completed. All seven Collector scenarios matched the expected application counts. The hardened metrics suite had 376 passes and one skip. The SDK suite retained one failure also observed on the baseline.

In the hardened comparison (`d5a4f1fbc` vs `e525b59e3`), the mean of three two-reader fork medians fell from **4.764 to 3.181 ms**. Median shutdown fell from **33.723 to 27.118 µs**. Histogram throughput declined 3.62%. All k6 load tests were executed against the earlier initial ordering patch (`b1b331f86`), not the hardened branch. These measurements describe one host. High HTTP failure rates make the earlier stress run unsuitable for capacity claims.

| Review question | Evidence |
| --- | --- |
| How can a child wait forever? | [Root cause and reader lifecycle](ROOT_CAUSE.md) |
| Which checks passed and what failed? | [Tests, integration and tooling](TEST_RESULTS.md) |
| Which build did each measurement use? | [Benchmarks and raw summaries](BENCHMARKS.md) |
| How can I check it locally? | [Reproduction](REPRODUCTION.md) |

## Remaining limits

Inherited delta observations can still be exported by more than one process. See [the separate delta issue](https://github.com/open-telemetry/opentelemetry-python/issues/6061). The evidence covers POSIX fork on one machine (Apple M1 Pro, macOS Darwin 27.2.0, CPython 3.12.13) and synthetic workloads only. No production traffic was used.

*Note on upstream PR scope:* This directory is a standalone review/evidence bundle and should stay **outside** the upstream PR diff, which contains only the three SDK and test files listed above.
