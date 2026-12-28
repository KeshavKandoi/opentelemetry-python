# PR #6187 review follow-up: child export and shutdown

**Update (Scenario C follow-up):** See [Scenario C follow-up: registration guard fix, ownership matrix, and clean Python 3.12 validation](#scenario-c-follow-up-registration-guard-fix-ownership-matrix-and-clean-python-312-validation) below for the latest working-tree changes, 100× deterministic lifecycle verification, clean Python 3.12 SDK/Pyright/Pylint/Ruff/Bandit checks, and `otelcol-contrib 0.167.0` E2E results. All earlier sections below are preserved unchanged as historical evidence for the prior uncommitted diff.

**Result:** Both new inherited-lock cases timed out on the prior revision and passed with the two reader changes. The full SDK still has one baseline failure. Three other lifecycle windows can strand a child on an inherited once-only guard. This review covers the reader defects in the [review comment](https://github.com/open-telemetry/opentelemetry-python/pull/6187#issuecomment-8153782865). The evidence does not establish the cause of [#3697](https://github.com/open-telemetry/opentelemetry-python/issues/3697).

## Revision boundary

The branch is **fix/metric-reader-fork-startup-order**. Before is the SDK source from HEAD `68d83d5350f7fe88ae1aea143e320d40d3691487`. The PR source revision `d5a4f1fbcdae01e75c72940adfacb18c8f69c503` has the same SDK tree. The three intervening commits contain documentation only. After is the same SDK with the uncommitted [reader change](../../../opentelemetry-sdk/src/opentelemetry/sdk/metrics/_internal/export/__init__.py). Its Git blob is `360e4feceb8d0e4fc571e0e5086bca07e88be817`. The [test file](../../../opentelemetry-sdk/tests/metrics/test_periodic_exporting_metric_reader.py) has blob `49fb6d3a56f497476284c909374ad990a6602c70`. I extracted the previous SDK source with git archive and selected it by import path. No extra checkout or branch was used. Both snapshots used identical dependencies. Test-only cleanup followed the first reproduction. Prior hardening and PR #5788 results elsewhere in these notes are historical.

## Root causes

A reader with an infinite interval has no ticker. On the prior version this also skipped registration of the constructor fork callback. A child collecting or flushing while a parent thread was exporting could wait forever at `_receive_metrics → _export_lock`. Only the forking thread survives. The parent's eventual unlock cannot change the child's lock.

A periodic ticker waits on `_shutdown_event` and shutdown sets it. Both operations need the event's condition mutex. If another thread owns that mutex at fork, the child can get stuck in the ticker's wait or the shutdown caller's set. The latter occurs before the timed thread join. A short join timeout cannot bound it.

The constructor now registers a weak child callback for both intervals. It creates a child export lock, leaves a stopped reader stopped, and supplies a fresh event for each active reader. Only finite, active, never-attached readers with no collector can start early. Attached readers retain the later once-registered restart and the existing consumer and provider ordering. No parent lock is released by a child. The export critical section, exporter implementation, tick cadence, collection callback and shutdown deadlines are unchanged. No API or new production dependency was added. The callback retains only a weak reference. Python retains the registered wrapper even after a manual reader is collected. Churn in manual readers can increase the work at later forks.

The original callback retains a weak reference to the reader. Registration adds a wrapper for every manual reader on platforms supporting fork. Python keeps those wrappers for the life of the interpreter. They do not keep the reader alive. Repeated creation of short-lived manual readers can increase callback traversal cost. The matched runs are too short to quantify long-lived registration churn.

## Before and after

The two real-fork cases take the export mutex in manual mode or the shutdown event's condition in periodic mode. They release the parent copy immediately after fork. The child records, collects, flushes and shuts down under a five-second process alarm. The parent waits and verifies that it can still collect using its original reader. The alarm makes a regression observable without a hung test run. The fake exporter records calls within each process.

| Check | Previous SDK | Updated SDK |
| --- | --- | --- |
| Manual collection under inherited export lock | SIGALRM, exit −14 | Child returned 0, no ticker |
| Periodic shutdown with inherited condition | SIGALRM, exit −14 | Child returned 0, ticker joined |
| Already shut down, simulated hooks | Passed | Passed, zero ticker starts and event still set |
| Callback replacement and detach window | Existing tests retained | Passed, one restart after repeated attachment and none on removal |
| Startup after consumer lock reset | Existing test retained | Passed with two attached readers |

The original export-lock test invokes fork callbacks in the parent. Replacing the live parent event during that simulation initially stranded its ticker at teardown. The test now scopes the event replacement and mocks only reader startup so cleanup wakes the original thread. The actual child tests use real threads.

## Fresh checks

- CPython 3.12.13, macOS arm64. Three new cases plus three existing ordering and lifecycle cases passed in 20 successive runs. The reader module passed 23 tests. Each real-fork lock case also passed on Linux. SDK metrics passed 379 tests and 68 subtests with one platform skip. CPython issued warnings about forking a multithreaded process.
- Full SDK: 1,045 passed, 3 skipped, 142 subtests passed, **one failure**. `TestImportExporters.test_console_exporters` raised an attribute error looking up `ConsoleLogRecordExporter`. The identical selector also failed with the prior SDK source in the same environment.
- Linux arm64, CPython 3.12.16, isolated local Docker image with 3.12 slim and external networking disabled. Both controls hit their alarms before correction. The updated reader module passed 23 tests. An initial source-only SDK metrics run failed process PID detection because the environment lacked distribution entry points. Supplying matching package metadata yielded 380 passes and 68 passing subtests. The entire Linux SDK suite was not run.
- Ruff lint and format passed all 152 SDK files. Pylint on the changed files scored 10/10. The first package-wide run in the lint environment errored importing the tests namespace. A Python 3.12 single-worker Pylint run over the complete SDK scored 10/10. Repository Pyright with the typecheck environment and 3.12 target reported three errors: an API test reference to `SelectableGroups` and two Python 3.15 template-string diagnostics. No changed-file diagnostic appeared. An earlier run without that environment on the import path reported 124 errors and 20 warnings.
- Bandit found no findings in the changed production file. The dependency compatibility check passed. pip-audit reported no known advisories in the packages it could inspect. It skipped four unpublished local OpenTelemetry distributions (API, SDK, semantic conventions and test utilities). This leaves a coverage gap.
- All 13 [concurrency cases](replay/concurrency.py) completed without recorded deadlocks, incomplete workers or lingering reader threads. Four readers survived 30 repeated forks without recorded loss. Unavailable and raising exporters exercised failure handling. They provide no evidence of successful delivery. The [startup probe](replay/fork_probe.py) returned zero inherited-lock hits and stale IDs across five attempts. The [exit probe](replay/exit_probe.py) returned the expected single value 42.
- Additional isolated processes forked during a manual export, provider flush, periodic export and a condition wait. The original SDK timed out on manual collection, flush and the locked wait. All four updated children exited successfully, as did unattached, removed and stopped controls. Parent activity resumed. A thread trace gate paused entry into the event's set method after shutdown was marked. The child did not restart the reader.
- A bounded parent → child → grandchild check ran one manual reader alone and alongside one periodic reader on each revision. Four writers made 250 histogram observations each per process while two other threads flushed. Each reader delivered a cumulative final count of 1,000 or delta counts summing to 1,000. No overlap in the instrumented export method or surviving ticker was detected. These tests started with empty state. They cannot guarantee exactly-once delivery of pre-fork deltas, or serialize arbitrary exporter callbacks across processes.
- Flask debug reload, ordinary Gunicorn loading, preloading and gated preloading each served four requests and exited normally. The local Collector Contrib 0.128.0 matrix matched all seven sets of expected request, histogram and error totals with no unexpected HTTP failures or zombies. This included OTLP HTTP cumulative and delta, HTTP reload, gRPC cumulative and both pre-fork marker controls. Both builds still exported the marker three times. A first attempt used incompatible exporter imports and a retained Collector port. Those setup failures were corrected before repeating all scenarios with checkout exporters and one Collector at a time.

## Limits and next action

The high-load runs have significant HTTP failures, the full SDK and repository type check are still red, and the sanitized WorldCup and NASA input traces were unavailable. The repository contains the historical aggregates and checksums alone. No historical replay result is carried forward as evidence. Keep the [additional audit findings](#separate-lifecycle-findings) separate for human review. Confirm desired behavior for forks during partial shutdown or first attachment before extending the patch.

## Separate lifecycle findings

I reproduced all three windows with both the previous and updated SDK. The audit used a helper thread and entry tracing to stop inside each real once-only callback while its parent owned the guard lock. No lock implementation was replaced. Each child was bounded by a three-second alarm with repeated Python thread snapshots. The parent continued after the gate opened. All three cases terminated by SIGALRM in the child, with repeated frames in `Once.do_once`.

| Parent paused inside | Child operation | Blocked path |
| --- | --- | --- |
| Reader shutdown callback before setting the shutdown flag | Reader shutdown | Reader shutdown guard |
| Provider shutdown callback before setting its shutdown flag | Provider shutdown | Provider shutdown guard |
| First late-hook registration during dynamic reader addition | Rebinding the internal collection callback | Child restart registration guard |

The once-only helper checks its completion flag before acquiring a lock. An unfinished call inherits a false flag plus a locked mutex. This is distinct from acquiring the shutdown event. These cases expose an inherited-owner risk in existing synchronization. The audit did not establish a safe way to replay a partly completed registration or shutdown. Resetting those guards unconditionally could repeat side effects. No changes to these guards are included.

### How to reproduce the guard findings

In a throwaway process, create a provider, reader, two threading events and a helper thread. Use sys.settrace only inside that helper. Match the Python call event for the inner shutdown function or the registration closure, filtering on the exact reader or provider object in frame locals. Signal readiness at function entry and block the helper on the release event with a six-second deadline. This pauses execution after the guard lock has been acquired. In the main thread wait up to three seconds for readiness, fork and release the helper in the parent. In the child arm a three-second process alarm and arrange repeated all-thread dumps at 400 ms intervals. Invoke the operation in the second column. In the parent join the helper and reap the child. Use an outer nine-second process deadline for each scenario. The registration case starts with an empty provider, then adds the reader on the helper thread. The child rebinds the same consumer callback to isolate registration from registry membership.

### Other synchronization paths

- The consumer serializes collection and reader-map replacement. Reader storage, view, aggregation and exemplar locks participate in the existing #5788 hook chain. Provider child initialization resets meter, provider and global reader-registry locks. Registration locks used by an individual Meter and histogram mapping classes require separate coverage. Exporters and application callbacks may own independent locks.
- The reader serializes calls to the export method within its own process. Force flush enters collection, then calls the exporter's flush method outside the export lock. Concurrent flush hooks and exporter shutdown rely on exporter behavior. Shared exporter instances across readers have separate reader locks. The no-overlap observation applies to a single exporter per reader.
- Construction, asynchronous registration and callback removal are multi-step operations. Removal clears the collector before shutdown. The registration flag and callback check prevent reactivation during that window. A fork before the constructor has installed any hook or inside registration has no general atomicity guarantee. A completed shutdown stays terminal. A live, detached or stopped reader with a previously captured callback may still have in-flight work.
- A timed join cannot terminate arbitrary user export code. Replacing synchronization primitives does not rebuild exporter transports, repair partially updated aggregates or change temporality. A child returning from shutdown and a ticker actually terminating are separate checks.


## Matched reader measurements

Tests used the same CPython 3.12 environment and arm64 host, one histogram point and a no-op sink. Five rounds per variant ran B A A B A B B A B A. B is before, A is after. Each variant timed 10,000 collections and 10,000 receive calls per interval. Export dispatch means calling the reader's receive method on a prepared batch with the no-op exporter. Each round measured 25 startups, fork round trips and shutdowns. Startup includes provider creation and a first recording. Fork includes child collection, shutdown, exit and reaping. Shutdown measures the parent provider call. Periodic mode used 60 seconds with explicit collections. Manual mode used infinity. The sink counted the expected exports for each timed loop. Values were sampled on the local host. No production observations or historical benchmark values are mixed into the numbers below.

Latencies in microseconds are medians of five round statistics using nearest ranks. With only 25 forks per round P99, P99.5 and maximum select the same observation. Changes are relative to the corresponding baseline median.

| Mode | Operation | Build | P50 | P95 | P99 | P99.5 | Max | P50 change |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| manual | collect | before | 7.25 | 7.75 | 9.916 | 13.0 | 64.042 | — |
| manual | export dispatch | before | 0.625 | 0.708 | 0.791 | 0.834 | 15.0 | — |
| manual | start | before | 502.959 | 829.916 | 1100.209 | 1100.209 | 1100.209 | — |
| manual | shutdown | before | 117.25 | 190.208 | 588.0 | 588.0 | 588.0 | — |
| manual | fork | before | 2907.0 | 5781.958 | 6240.709 | 6240.709 | 6240.709 | — |
| manual | collect | after | 7.042 | 7.5 | 8.917 | 12.083 | 87.917 | -2.9% |
| manual | export dispatch | after | 0.625 | 0.667 | 0.75 | 0.792 | 21.25 | +0.0% |
| manual | start | after | 534.25 | 758.709 | 1028.0 | 1028.0 | 1028.0 | +6.2% |
| manual | shutdown | after | 124.416 | 322.333 | 587.333 | 587.333 | 587.333 | +6.1% |
| manual | fork | after | 3076.625 | 4713.833 | 6511.167 | 6511.167 | 6511.167 | +5.8% |
| periodic | collect | before | 7.167 | 7.583 | 9.75 | 14.541 | 54.667 | — |
| periodic | export dispatch | before | 0.625 | 0.667 | 0.75 | 0.791 | 5.084 | — |
| periodic | start | before | 431.458 | 641.417 | 1135.584 | 1135.584 | 1135.584 | — |
| periodic | shutdown | before | 291.166 | 437.25 | 583.833 | 583.833 | 583.833 | — |
| periodic | fork | before | 3129.625 | 3896.875 | 5201.208 | 5201.208 | 5201.208 | — |
| periodic | collect | after | 7.167 | 7.625 | 10.708 | 21.584 | 62.875 | +0.0% |
| periodic | export dispatch | after | 0.625 | 0.667 | 0.75 | 0.791 | 7.584 | +0.0% |
| periodic | start | after | 515.0 | 813.792 | 1293.417 | 1293.417 | 1293.417 | +19.4% |
| periodic | shutdown | after | 324.208 | 479.5 | 793.125 | 793.125 | 793.125 | +11.3% |
| periodic | fork | after | 3516.458 | 6100.791 | 8486.334 | 8486.334 | 8486.334 | +12.4% |

Collection and dispatch rates are per second. CPU is 100 times parent CPU seconds divided by wall seconds. RSS is final parent memory in MiB with growth relative to the round start. Thread counts give maxima across rounds for start, sampled high and end. FD is the largest descriptor delta. Every child was reaped. Parent ticker termination was checked after each shutdown.

| Mode | Build | Collections/s | Dispatches/s | CPU % | RSS MiB | Growth MiB | FD Δ | Threads | Zombies |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| manual | before | 135285.38 | 1541476.9 | 46.83 | 34.78 | 0.59 | 0 | 1/2/1 | 0 |
| manual | after | 138462.71 | 1542400.59 | 47.5 | 34.48 | 0.56 | 0 | 1/2/1 | 0 |
| periodic | before | 132020.77 | 1599430.6 | 50.05 | 35.34 | 0.45 | 0 | 1/4/1 | 0 |
| periodic | after | 134661.13 | 1566419.72 | 47.73 | 34.98 | 0.47 | 0 | 1/2/1 | 0 |

| Mode | Collection rate Δ | Dispatch rate Δ | Startup P50 Δ | Fork P50 Δ | Shutdown P50 Δ |
| --- | --- | --- | --- | --- | --- |
| manual | +2.3% | +0.1% | +6.2% | +5.8% | +6.1% |
| periodic | +2.0% | -2.1% | +19.4% | +12.4% | +11.3% |

Median fork cost increased in both modes. An active child now allocates an event and manual readers now participate in fork callbacks. This run also includes scheduling, collection and reaping. It cannot isolate the cost of the new hook. No recording-path synchronization changed.

## Synthetic k6 traffic

These are fresh loopback measurements with four preloaded Gunicorn workers, OTLP HTTP and a local Collector. Each scenario ran once per revision, before first. Stop and request percentiles are milliseconds. Attempted RPS includes failures. The same source API and OTLP exporters were used for both. The [load fixture](replay/load_test.js) targets only the test service.

| Scenario | Variant | Seconds | Requests | Failed | RPS | P50 | P95 | P99 | P99.5 | Max | Stop |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| smoke | baseline | 5.689 | 91 | 0 | 18.17 | 2.419 | 5.431 | 9.582 | 11.663 | 13.743 | 284.0 |
| smoke | patched | 5.506 | 91 | 0 | 18.12 | 2.122 | 5.137 | 5.587 | 6.066 | 6.546 | 280.56 |
| normal | baseline | 10.535 | 1814 | 0 | 180.44 | 2.572 | 5.652 | 7.523 | 13.547 | 14.993 | 283.32 |
| normal | patched | 10.516 | 1826 | 0 | 181.68 | 1.938 | 6.521 | 16.725 | 20.27 | 56.224 | 284.29 |
| restart | baseline | 14.505 | 5083 | 0 | 362.19 | 1.492 | 8.804 | 50.935 | 91.661 | 209.958 | 10008.54 |
| restart | patched | 14.64 | 5101 | 0 | 363.97 | 2.534 | 6.747 | 10.335 | 14.068 | 39.467 | 5325.89 |
| increasing | baseline | 18.668 | 9867 | 0 | 547.9 | 1.453 | 4.629 | 6.978 | 8.889 | 17.627 | 339.93 |
| increasing | patched | 18.523 | 9782 | 0 | 542.56 | 1.428 | 5.524 | 10.786 | 16.404 | 44.525 | 285.56 |
| stress | baseline | 10.156 | 12428 | 4618 | 1233.65 | 0.597 | 6.647 | 38.818 | 49.983 | 608.67 | 282.64 |
| stress | patched | 10.55 | 13307 | 3677 | 1320.6 | 0.836 | 7.641 | 44.144 | 121.25 | 803.576 | 282.7 |
| sustained | baseline | 20.539 | 17446 | 5956 | 869.98 | 0.924 | 3.791 | 11.184 | 21.179 | 75.538 | 284.44 |
| sustained | patched | 20.15 | 17767 | 4258 | 885.66 | 0.993 | 4.863 | 14.125 | 18.644 | 137.492 | 284.86 |

| Scenario | Variant | CPU s | Mean RSS MiB | Peak MiB | Peak threads | Peak FDs | Zombies |
| --- | --- | --- | --- | --- | --- | --- | --- |
| smoke | baseline | 0.324 | 170.45 | 172.45 | 11 | 46 | 0 |
| smoke | patched | 0.351 | 175.84 | 181.61 | 11 | 45 | 0 |
| normal | baseline | 2.617 | 173.81 | 176.73 | 11 | 47 | 0 |
| normal | patched | 2.249 | 163.45 | 168.47 | 11 | 50 | 0 |
| restart | baseline | 3.356 | 149.91 | 175.23 | 11 | 50 | 0 |
| restart | patched | 4.05 | 173.2 | 181.12 | 11 | 50 | 0 |
| increasing | baseline | 10.511 | 183.03 | 202.53 | 11 | 50 | 0 |
| increasing | patched | 9.729 | 158.16 | 182.27 | 11 | 53 | 0 |
| stress | baseline | 5.942 | 186.43 | 204.25 | 11 | 51 | 0 |
| stress | patched | 7.309 | 182.05 | 203.73 | 11 | 51 | 0 |
| sustained | baseline | 10.14 | 181.74 | 196.31 | 11 | 50 | 0 |
| sustained | patched | 11.921 | 165.42 | 199.09 | 11 | 51 | 0 |

CPU seconds come from Gunicorn process-tree sampling. Reload can remove an exited worker's history. A baseline restart needed SIGKILL after the harness's 10 s grace period. The corrected run exited within the deadline. No thread trace established the reason for the slow baseline exit. All k6 commands exited zero because the workload has no failure threshold. Normal traffic showed a higher patched P99. High failure rates under stress and sustained traffic make those runs unsuitable for successful-request latency or capacity comparisons. Health requests are excluded from the application metric. No historical request data went into these runs.

## Recheck the comparison

Use the SDK environment and paths in [reproduction](REPRODUCTION.md). For this review extract **HEAD** as the previous SDK and use the working directory as PATCH. Ensure the working diff matches the two file identities above. These commands run from the repository root. The first pytest invocation is an intentional failing control. Run it separately.

~~~bash
T=opentelemetry-sdk/tests/metrics/test_periodic_exporting_metric_reader.py
export BASE=$(mktemp -d)
export PATCH="$PWD"
git archive HEAD opentelemetry-sdk/src | tar -xf - -C "$BASE"
export PATH="$PWD/.tox/py312-test-opentelemetry-sdk/bin:$PATH"
export PYTHONDONTWRITEBYTECODE=1
PYTHONPATH="$BASE/opentelemetry-sdk/src" python -m pytest -p no:cacheprovider -q "$T" -k test_child_reader_with_inherited_locks
~~~

~~~bash
export PYTHONPATH="$PATCH/opentelemetry-sdk/src"
python -m pytest -p no:cacheprovider -q "$T"
python -m pytest -p no:cacheprovider -q opentelemetry-sdk/tests/metrics
python -m pytest -p no:cacheprovider -q opentelemetry-sdk/tests
~~~

Use [the Collector runner](replay/run_e2e_collector.py) and [k6 launcher](replay/run_k6_suite.py) with these BASE and PATCH directories in the integration environment. The two batches were smoke, normal and restart, then increasing, stress and sustained. The local adapter used loopback Docker forwarding and a temporary Collector file. Treat new reports as private until sanitized. The replay package benchmarks a broader range of SDK operations than the isolated sink harness above.


## Timing evidence

[Round summaries](reader-review-samples.json) retain the numerical observations behind the tables. The measurement arrays use the order P50, P95, P99, P99.5 and maximum in microseconds. The direct export sink returns success immediately. The first operation in each timed startup initializes a histogram. Each round records these measurements:

1. Use a new provider and one periodic reader in each of 25 iterations. Time construction through the first recording. Sample thread counts at that point.
2. In iteration zero, measure 2,000 calls to collect. Build one batch with an independent in-memory reader. Time 2,000 dispatches of that same batch and verify the two call counts.
3. For every iteration, start the round-trip timer before fork. In the child, arm a three-second alarm, collect once, shut down and check the daemon. The parent stops the fork timer after reaping a successful child. Time its provider shutdown separately.
4. Compute each operation rate from the sum of timed samples. Sample RSS, CPU time, descriptors and child status with psutil. No daemon startup is expected with an infinite interval. Process-wide peak thread snapshots may also include short-lived SDK resource-detection workers.

Checksums above identify Git objects, not commit signatures. To regenerate file IDs locally, run the following before editing either file:

~~~sh
git rev-parse HEAD HEAD~3
git hash-object opentelemetry-sdk/src/opentelemetry/sdk/metrics/_internal/export/__init__.py
git hash-object opentelemetry-sdk/tests/metrics/test_periodic_exporting_metric_reader.py
~~~

## Scenario C follow-up: registration guard fix, ownership matrix, and clean Python 3.12 validation

Building on the two preserved reader fixes above (`_export_lock` and `_shutdown_event` reset for both manual and periodic readers, keeping shut-down readers stopped), this follow-up investigated all three fork-during-`Once` deadlock scenarios, established exact regression ownership across five revisions, fixed the single patch-introduced defect (Scenario C), and re-ran clean Python 3.12 validation gates. Supporting sanitized JSON is stored in [scenario-c-validation.json](scenario-c-validation.json).

### Working-tree identity

- Branch: `fix/metric-reader-fork-startup-order` (`HEAD` `68d83d5350f7fe88ae1aea143e320d40d3691487`, PR #6187 source `d5a4f1fbcdae01e75c72940adfacb18c8f69c503`)
- [export/__init__.py](../../../opentelemetry-sdk/src/opentelemetry/sdk/metrics/_internal/export/__init__.py): blob `3232f2c52d264f0aa508ea2af95f5e11e94aec25`
- [test_periodic_exporting_metric_reader.py](../../../opentelemetry-sdk/tests/metrics/test_periodic_exporting_metric_reader.py): blob `58045be729ad2deffbd9b20f140ecc1347ee287f`
- Host: `Darwin 27.2.0 arm64`, CPython `3.12.13`, `pyright 1.1.405`, `otelcol-contrib 0.167.0`

### Regression ownership matrix

Each revision was exported with `git archive` (no extra clone, branch, or worktree) and tested with `sys.settrace` pausing a helper thread inside each real `Once` callback while the main thread called `os.fork()`. The child armed a 3-second `SIGALRM` and attempted the corresponding operation.

| Revision | A: Fork during reader `shutdown()` | B: Fork during `MeterProvider.shutdown()` | C: Fork during first callback registration |
| --- | --- | --- | --- |
| upstream `main` (`9b910c1b53ad1ad39bf57e74c7d5984668e054f5`) | `SIGNALED` (`SIGALRM` 14, deadlock) | `SIGNALED` (`SIGALRM` 14, deadlock) | `NOT_APPLICABLE` |
| pre-PR #5788 (`ae09fcb62`) | `SIGNALED` (`SIGALRM` 14, deadlock) | `SIGNALED` (`SIGALRM` 14, deadlock) | `NOT_APPLICABLE` |
| PR #5788 (`e525b59e3d0b26258a690fc6383b6d1de542e201`) | `SIGNALED` (`SIGALRM` 14, deadlock) | `SIGNALED` (`SIGALRM` 14, deadlock) | `NOT_APPLICABLE` |
| prev PR #6187 (`d5a4f1fbcdae01e75c72940adfacb18c8f69c503`) | `SIGNALED` (`SIGALRM` 14, deadlock) | `SIGNALED` (`SIGALRM` 14, deadlock) | `SIGNALED` (`SIGALRM` 14, deadlock) |
| prior uncommitted diff (blobs `360e4fe...` / `49fb6d3...`) | `SIGNALED` (`SIGALRM` 14, deadlock) | `SIGNALED` (`SIGALRM` 14, deadlock) | `SIGNALED` (`SIGALRM` 14, deadlock) |
| current working tree (blobs `3232f2c...` / `58045be...`) | `SIGNALED` (`SIGALRM` 14, inherited upstream) | `SIGNALED` (`SIGALRM` 14, inherited upstream) | **Fixed & verified** (see 100× checks below) |

- **Ownership:** Scenarios A and B are **inherited upstream defects** present on `main`, pre-PR #5788, and PR #5788. Per `AGENTS.md` scoping rules, they are **intentionally left unmodified in PR #6187** (no blind `Once` reset). Scenario C (`_child_restart_once` / `_child_restart_registered`) was **introduced by PR #6187 (`d5a4f1fbc`)** and is fixed here.
- **Separate upstream proposal for A & B:** Replace a held `_shutdown_once._lock` only when `acquire(blocking=False)` fails in child hooks with a completed `Once` (`_done = True`), mark `_shutdown = True`, and set a fresh `_shutdown_event` so a mid-shutdown child neither deadlocks, restarts, nor calls `exporter.shutdown()` / `metric_reader.shutdown()` twice.

### Scenario C root cause and fix

In `d5a4f1fbc`, `_register_child_restart()` guarded registration with `Once()`. A fork while a parent thread was inside the `Once` callback left the child with `_done = False` and a locked `_lock`, causing any subsequent `_set_collect_callback(...)` in the child to deadlock forever.

Minimal fix in [export/__init__.py](../../../opentelemetry-sdk/src/opentelemetry/sdk/metrics/_internal/export/__init__.py):

1. Replace `self._child_restart_once = Once()` with `self._child_restart_lock = Lock()` and `self._child_restart_pid: int | None = None` (keeping `self._child_restart_registered = False`).
2. In the constructor's `_after_in_child`, acquire `reader._child_restart_lock.acquire(blocking=False)` (releasing immediately if acquired; replacing with a fresh `Lock()` if held by a vanished parent thread). Both reviewer-reported fixes (`_export_lock = Lock()`, `if reader._shutdown: return`, `_shutdown_event = Event()`, and conditional early restart) are preserved unchanged.
3. In `_register_child_restart()`, synchronize on `self._child_restart_lock`, return immediately if `self._child_restart_registered`, and set `self._child_restart_registered = True` **before** calling `os.register_at_fork(after_in_child=_after_in_child)` (rolling it back on exception) so a fork right after registration cannot register a duplicate late callback.
4. In the late `_after_in_child`, additionally guard with `reader._child_restart_pid != os.getpid()` and record `reader._child_restart_pid = os.getpid()` so at most one ticker starts per child/grandchild PID.

Added deterministic regression test `test_fork_during_first_callback_registration_does_not_deadlock` in [test_periodic_exporting_metric_reader.py](../../../opentelemetry-sdk/tests/metrics/test_periodic_exporting_metric_reader.py), which holds `reader._child_restart_lock`, forks, invokes `reader._set_collect_callback(...)` under a 5-second `SIGALRM`, and asserts exit code 0 and `register.call_count <= 1`.

### 100× deterministic lifecycle verification

All scenarios passed 100/100 iterations with bounded execution and reliable child reaping:

| Scenario | Result |
| --- | --- |
| `scenario_c_first_registration` | **100/100** |
| `repeated_callback_registration` | **100/100** |
| `callback_removal_window` | **100/100** |
| `reader_shutdown` (`before_shutdown` / `after_shutdown`) | **100/100** / **100/100** |
| `provider_shutdown` (`before_shutdown` / `after_shutdown`) | **100/100** / **100/100** |
| `collect_flush_inherited_locks` | **100/100** |
| `parent_child_grandchild` | **100/100** |
| `ticker_startup_order` | **100/100** |
| Trace-gated `os.register_at_fork` (`before_register_call`) | **100/100** (0 deadlocks, 0 duplicate hooks) |
| Trace-gated `os.register_at_fork` (`after_register_call`) | **100/100** (0 deadlocks, 0 duplicate hooks) |

### Clean Python 3.12 quality gates and Pyright investigation

- **Full `opentelemetry-sdk/tests/metrics`:** `380 passed, 1 skipped, 5 warnings, 68 subtests passed in 6.93s` (`exit 0`).
- **Full `opentelemetry-sdk/tests`:** **`1047 passed, 3 skipped, 70 warnings, 142 subtests passed in 20.01s`** (`exit 0`). The earlier `TestImportExporters.test_console_exporters` failure was caused by a stale editable `.dist-info/entry_points.txt` in cached `.tox/py312-test-opentelemetry-sdk` and does not occur in a clean Python 3.12 environment.
- **Ruff (`check` + `format --check` on changed files):** `All checks passed! 2 files already formatted`.
- **Pyright (clean Python 3.12 venv, full repo and changed files):** **`0 errors, 0 warnings, 0 informations`**.
- **Origin of the 3 previously reported Pyright errors:** Running `pyright 1.1.405` inside a Python 3.15 virtualenv with `--pythonversion 3.12` produces 2 diagnostics in Homebrew Python 3.15 stdlib `string/templatelib.py` plus `SelectableGroups` on unchanged `opentelemetry-api/tests/util/test__importlib_metadata.py:10` (0 lines diff vs PR #5788 baseline `e525b59e3`). Running in a native Python 3.12 environment reports 0 errors across the entire repository.
- **Pylint (Python 3.12 env, changed files):** **`10.00/10`**.
- **Bandit (`export/__init__.py`):** **`0 findings`**.
- **Concurrency matrix:** `13/13` cases passed (`0` deadlocks, `0` incomplete workers, `0` lingering readers, `0` lost measurements across healthy exporters); `repeated_forks` (`30` forks, `4` readers): `0.381s`, `0` deadlocks, `0` failures, `0` lost measurements.
- **E2E Flask + Gunicorn + `otelcol-contrib 0.167.0`:** **`7/7` scenarios passed** (`patched_http_cumulative`, `patched_http_delta`, `patched_http_cum_hup`, `patched_grpc_cumulative`, `baseline_http_cumulative`, `patched_http_delta_prefork_6061`, `baseline_http_delta_prefork_6061`), all with `exact_match=True`, `http_failures=0`, `gunicorn_log_errors=[]`, `zombies=[]`. Pre-fork marker count remained `3` on both baseline and patched delta scenarios (inherited #6061).

### Single-round paired benchmark (`d5a4f1fbc` vs Scenario C fix)

Single round on `Darwin 27.2.0 arm64`, CPython `3.12.13` (`n=20,000` recordings, `n=1,000` collections/dispatches, `n=100` startups/shutdowns, `n=50` forks; small `n` tails include OS scheduling jitter).

| Metric | `d5a4f1fbc` (P50 / P95 / P99 / P99.5 / Max) | Fixed working tree (P50 / P95 / P99 / P99.5 / Max) |
| --- | --- | --- |
| `counter_record_us` | 4.375 / 4.708 / 11.791 / 27.584 / 1082.708 | 4.292 / 4.459 / 4.750 / 5.834 / 98.667 |
| `histogram_record_us` | 4.584 / 4.917 / 7.709 / 22.250 / 271.333 | 4.500 / 4.708 / 5.083 / 7.876 / 87.041 |
| `collect_us` | 9.833 / 10.711 / 24.045 / 35.028 / 152.709 | 9.917 / 10.833 / 24.876 / 31.751 / 116.167 |
| `receive_metrics_noop_us` | 0.625 / 0.666 / 0.708 / 0.750 / 18.542 | 0.625 / 0.625 / 0.708 / 0.709 / 10.209 |
| `startup_us` | 150.500 / 198.234 / 339.184 / 571.051 / 802.917 | 178.146 / 414.976 / 632.861 / 753.826 / 874.791 |
| `shutdown_us` | 34.438 / 42.446 / 55.720 / 58.381 / 61.042 | 33.521 / 59.059 / 220.285 / 702.580 / 1184.875 |
| `fork_2r` roundtrip (ms) | 2.634 / 3.217 / 4.328 / 4.702 / 5.077 | 3.410 / 4.611 / 7.158 / 7.894 / 8.631 |
| `fork_8r` roundtrip (ms) | 3.359 / 5.932 / 6.396 / 6.399 / 6.402 | 3.264 / 3.737 / 4.183 / 4.186 / 4.189 |

Throughput and resources: `collect_ops_per_s` `64,923.8 → 63,417.2`; `mt8_counter_ops_per_s` `227,607.0 → 217,641.6`; `total_bench_cpu_s` `0.791 → 0.811`; `fork_2r` `avg_child_rss_mb` `10.88 → 10.57`, `parent_fds_delta` `0 → 0`, `parent_threads_post_shutdown` `1 → 1`, `zombies` `0 → 0`.

### Remaining limitations

- **Inherited upstream defects (Scenarios A & B):** Partial-shutdown `_shutdown_once` deadlocks are tracked outside PR #6187 as a separate follow-up proposal.
- **Linux rerun:** Linux arm64 Docker validation above applies to the prior two reader fixes and was not repeated after the Scenario C change.
- **Issue scope:** Neither this fix nor the earlier runs establish that [#3697](https://github.com/open-telemetry/opentelemetry-python/issues/3697) is caused by this race; pre-fork delta duplication ([#6061](https://github.com/open-telemetry/opentelemetry-python/issues/6061)) remains separate.
- **Benchmark sample size:** The Scenario C benchmark is a single paired round (`n=50` forks, `n=100` startups/shutdowns) and should not be read as a multi-round statistical claim on tail latencies.

## Registration-flag race follow-up (`_child_restart_registered` timing)

A follow-up review identified a remaining defect in the Scenario C fix above: setting `self._child_restart_registered = True` *before* `os.register_at_fork(after_in_child=_after_in_child)` could expose a **false registration state** if a process forked in that window.

### Deterministic reproduction (before fix)

Wrapping `os.register_at_fork` to fork before delegating to the real call reproduced the bug deterministically on the prior working tree (blobs `3232f2c…` / `58045be…`):

- `child_saw_registered_on_entry`: `true` (even though Hook #2 was never registered in the child's `atfork` list)
- `child_register_calls`: `0` (subsequent `_set_collect_callback(...)` in the child skipped registration)
- Nested grandchild: `grandchild_ticker_alive: false`, `grandchild_exported: false`, `grandchild_counts: []`

### Final fix

Updated object hashes:

- [export/__init__.py](../../../opentelemetry-sdk/src/opentelemetry/sdk/metrics/_internal/export/__init__.py): blob `610d64d9252134ffae64fad0a78d7654cf4bfe0e`
- [test_periodic_exporting_metric_reader.py](../../../opentelemetry-sdk/tests/metrics/test_periodic_exporting_metric_reader.py): blob `e76b01e6c96c26d3dd80068b4e11fde89b05ccee`

In `_register_child_restart()`, `self._child_restart_registered` is now set to `True` **inside Hook #2 (`_after_in_child`)** and **after `os.register_at_fork(...)` returns** (removing the premature pre-set and rollback block):

- Fork **before** `os.register_at_fork` appends Hook #2 → child inherits `False`, completes registration exactly once on `_set_collect_callback(...)`, ignores repeated registration, and a nested grandchild executes Hook #2, restarts exactly one ticker, and exports metrics.
- Fork **after** `os.register_at_fork` appends Hook #2 (before the parent sets the flag) → Hook #2 executes during `fork()`, sets `_child_restart_registered = True` and `_child_restart_pid = os.getpid()`, restarts exactly one ticker, exports metrics, suppresses duplicate registration in the child, and restarts/exports again in a nested grandchild.
- If `os.register_at_fork` raises, `_child_restart_registered` stays `False`.

Invariant: in any child process, `_child_restart_registered` is `True` if and only if Hook #2 is actually present in that child's `atfork` list.

### Final verification results

- **Targeted regression test** (`test_fork_during_first_callback_registration_state_and_nested_fork[before_register|after_register]` and strengthened `test_fork_during_first_callback_registration_does_not_deadlock`): verifies truthful entry state, `_child_restart_pid == os.getpid()` (actual hook execution), `child_reg_calls == 1` (`before_register`) / `0` (`after_register`), `start_calls == 1` per eligible restart, real periodic metric export (`>= 5` in child, `>= 7` in grandchild), and nested grandchild fork.
- **macOS (`Darwin 27.2.0 arm64`, CPython `3.12.13`), 100× fresh-process runs:** `before_register: 100/100`, `after_register: 100/100`, `lock_held_deadlock_check: 100/100`.
- **Linux (`Linux-7.0.12-linuxkit-aarch64-with-glibc2.41`, CPython `3.12.16`, isolated Docker `python:3.12-slim --network none`), 100× fresh-process runs:** `before_register: 100/100`, `after_register: 100/100`, `lock_held_deadlock_check: 100/100`, `child_reader_manual: 100/100`, `child_reader_periodic: 100/100`, `shutdown_stays_stopped: 100/100`.
- **Linux reader + consumer pytest:** `37 passed, 7 warnings in 1.10s`.
- **macOS reader pytest:** `26 passed, 7 warnings in 0.78s`.
- **macOS full `opentelemetry-sdk/tests/metrics` (prior to helper-only test refactor):** `382 passed, 1 skipped, 7 warnings, 68 subtests passed in 7.25s`.
- **macOS full `opentelemetry-sdk/tests` (final working tree):** `1049 passed, 3 skipped, 72 warnings, 142 subtests passed in 19.27s`.
- **Ruff (`check` + `format --check` on changed files):** `All checks passed! 2 files already formatted`.
- **Pyright (clean Python 3.12 venv, full repo):** `0 errors, 0 warnings, 0 informations`.
- **Pylint (Python 3.12, changed files):** `9.99/10` (`export/__init__.py`: `10.00/10`; one `R0914: too-many-locals (16/15)` in the test function).
- **Bandit (`export/__init__.py`):** `0 findings`.
- **Linux limitation:** Full Linux `opentelemetry-sdk/tests` was not run in the read-only mounted `--network none` container because native C extensions from the host venv (such as `psutil`) are macOS binaries; the Linux validation exercised the full `test_periodic_exporting_metric_reader.py` and `test_measurement_consumer.py` suites plus 100× fork tests.

## Upstream shutdown deadlock fixes & final validation

This follow-up addresses the two previously inherited upstream `Once._lock` shutdown deadlocks (`PeriodicExportingMetricReader.shutdown()` and `MeterProvider.shutdown()`), resolves Pylint `R0914`, and guarantees automatic ticker restart when a fork occurs before late callback registration completes (even without explicit callback rebinding in the child). Supporting sanitized JSON is stored in [upstream-shutdown-validation.json](upstream-shutdown-validation.json).

### Separation from original PR #6187 changes

- **Original PR #6187 + reviewer follow-ups:** `PeriodicExportingMetricReader` child `_export_lock` and `_shutdown_event` reset for manual/periodic readers, leaving shut-down readers stopped, and Scenario C registration-lock/flag fixes.
- **Additional upstream shutdown fixes (logically separate):** Replacing `Once` in `PeriodicExportingMetricReader.shutdown()` and `MeterProvider.shutdown()` with fork-safe phase state + `Lock`, plus `MeterProvider._restart_unregistered_periodic_readers()` invoking the reader's `_restart_after_provider_fork(pid)` hook after consumer/provider locks reset.
- **Changed files and final Git object hashes:**
  - [export/__init__.py](../../../opentelemetry-sdk/src/opentelemetry/sdk/metrics/_internal/export/__init__.py): blob `720c8e4352c7e18b04849e9803c659177f41bef8`
  - [metrics/\_internal/\_\_init\_\_.py](../../../opentelemetry-sdk/src/opentelemetry/sdk/metrics/_internal/__init__.py): blob `a8723d9c574a0a762b3c591f678068967c308fca`
  - [test_periodic_exporting_metric_reader.py](../../../opentelemetry-sdk/tests/metrics/test_periodic_exporting_metric_reader.py): blob `bbe122b6e00cbb25ea693ed44fb720c87f1261cb`
  - [test_shutdown_fork_safety.py](../../../opentelemetry-sdk/tests/metrics/test_shutdown_fork_safety.py): blob `2f03b811a2855c57a6c294f6b08f11bc661979cd` (new standalone upstream shutdown test suite)

### Root causes and design decisions (no blind `Once` reset)

1. **`PeriodicExportingMetricReader.shutdown()`:** Replaced `_shutdown_once = Once()` with `_shutdown_lock = Lock()` plus explicit lifecycle flags (`_shutdown`, `_shutdown_in_progress`, `_shutdown_complete`, `_exporter_shutdown_started`).
   - Extracted `_handle_fork(self)` using `weakref.WeakMethod`. If `_shutdown_lock` is held at fork, the child replaces the lock, sets `_shutdown = True`, clears `_shutdown_in_progress`, and installs a fresh **set** `_shutdown_event` — **without** marking `_exporter_shutdown_started = True` if exporter shutdown never started.
   - If the child later calls `shutdown()`, it completes pending `exporter.shutdown()` **once** (no deadlock, no leaked exporter resources). If `exporter.shutdown()` had already started in the parent (fork during or after exporter shutdown), the child skips calling it a second time.
   - Concurrent `shutdown()` calls within the same process serialize on `_shutdown_lock` and exit via `_shutdown_in_progress or _shutdown_complete`.
2. **`MeterProvider.shutdown()`:** Replaced `_shutdown_once = Once()` with `_shutdown_lock = Lock()`, `_shutdown_in_progress`, `_shutdown_complete`, and `_shutdown_reader_indices: set[int]`.
   - In `_handle_fork()`, if `_shutdown_lock` is held at fork, replaces the lock and marks `_shutdown = True` while clearing `_shutdown_in_progress` and leaving un-shutdown reader indices pending.
   - Only readers actually attempted (`attempted = True`) are recorded in `_shutdown_reader_indices`, so a child forked between shutting down reader `0` and reader `1` skips reader `0` and shuts down reader `1` once.
   - Using integer indices avoids unhashable custom `MetricReader` issues and retains zero extra references.
3. **Fork before callback registration without explicit rebinding:** In `MeterProvider._handle_fork()`, when `not self._shutdown`, invokes `_restart_after_provider_fork(pid)` on attached readers in `consumer._reader_storages` (falling back to `self._metric_readers`). Only unregistered, attached, active, finite-interval readers whose `_child_restart_pid != pid` restart, keeping `_child_restart_registered` truthful (`False`) until Hook #2 is actually registered.

### Before-and-after deterministic reproduction

| Scenario | Before fix | After fix (macOS & Linux, 100× each) |
| --- | --- | --- |
| A: Fork holding reader shutdown guard | `SIGNALED` (`SIGALRM` 14) | **100/100** (manual & periodic) |
| B: Fork holding provider shutdown guard | `SIGNALED` (`SIGALRM` 14) | **100/100** (1, 2, and 8 readers) |
| C: Fork before `os.register_at_fork`, no rebind | `alive: false, exported: false` | **100/100** (child + grandchild export) |
| D: Fork during `_shutdown_event.set()` pre-exporter | `SIGNALED` (`SIGALRM` 14) | **100/100** (completes exporter shutdown once) |
| E: Fork between reader 1 and reader 2 shutdown | `{"e1": 1, "e2": 0}` | **100/100** (`r1` skipped, `e1=e2=e3=1`) |

Additional 100× scenarios (all **100/100** on both macOS and Linux): before shutdown (manual & periodic), during exporter shutdown (no duplicate call), after completed shutdown, slow/failing concurrent `shutdown()` + `force_flush()`, and parent → child → grandchild shutdown.

### Final validation summary

- **macOS (`Darwin 27.2.0 arm64`, CPython `3.12.13`):**
  - Full `opentelemetry-sdk/tests/metrics`: **`390 passed, 1 skipped, 13 warnings, 68 subtests passed in 8.03s`**
  - Full `opentelemetry-sdk/tests`: **`1057 passed, 3 skipped, 78 warnings, 142 subtests passed in 20.30s`**
- **Linux (`Linux-7.0.12-linuxkit-aarch64-with-glibc2.41`, CPython `3.12.16`, Docker `python:3.12-slim --network none`, `PYTHONPYCACHEPREFIX=/tmp/pyc`):**
  - Full `opentelemetry-sdk/tests/metrics`: **`391 passed, 13 warnings, 68 subtests passed in 8.45s`**
  - Full `opentelemetry-sdk/tests`: **`1058 passed, 2 skipped, 78 warnings, 142 subtests passed in 24.52s`**
  - *(Note: an initial full Linux run without `PYTHONPYCACHEPREFIX=/tmp/pyc` hit 5 traceback-line assertion failures due to host macOS `.pyc` files containing `<host-repo-path>` paths; isolating pycache resolved all 5.)*
- **Ruff (`check` + `format --check`, all 4 files):** **`All checks passed! 4 files already formatted`**.
- **Pyright (clean Python 3.12 venv, full repo):** **`0 errors, 0 warnings, 0 informations`**.
- **Pylint (Python 3.12, all 4 files):** `9.98/10` (`R0914`, `R0915`, `C0302`, `W0212` resolved; two `R1732` hints on `acquire(blocking=False)` in `export/__init__.py:_handle_fork`).
- **Bandit (`_internal/__init__.py`, `export/__init__.py`):** **`0 findings`**.
- **Concurrency matrix:** `13/13` cases, `0` failures; `repeated_forks`: `30` forks, `4` readers, `0.37s`, `0` deadlocks, `0` failures, `0` lost measurements.
- **E2E Flask + Gunicorn + `otelcol-contrib 0.167.0`:** **`7/7` scenarios passed** (`exact_match=True`, `http_failures=0`, `gunicorn_log_errors=[]`, `zombies=[]`).

### 3-round alternating paired benchmark (previous working tree vs final)

Medians across 3 alternating rounds (`prev_r1`, `final_r1`, `final_r2`, `prev_r2`, `prev_r3`, `final_r3`):

| Metric | Previous (P50 / P95 / P99 / P99.5 / Max) | Final (P50 / P95 / P99 / P99.5 / Max) |
| --- | --- | --- |
| `collect_us` | 9.916 / 11.046 / 21.763 / 40.149 / 141.833 | 9.833 / 10.419 / 16.535 / 32.306 / 120.834 |
| `startup_us` | 177.292 / 351.727 / 490.321 / 634.078 / 777.834 | 166.375 / 280.870 / 310.920 / 560.647 / 810.375 |
| `shutdown_us` | 33.291 / 62.224 / 79.283 / 109.808 / 140.334 | 33.979 / 54.066 / 70.250 / 70.271 / 70.291 |
| `fork_2r_ms` | 3.361 / 4.267 / 6.433 / 6.565 / 6.696 | 3.431 / 4.403 / 5.807 / 6.409 / 7.011 |
| `fork_8r_ms` | 3.733 / 4.371 / 5.715 / 6.329 / 6.943 | 4.108 / 4.681 / 6.884 / 7.941 / 8.470 |

Throughput and resources: `collect_ops_per_s` `64,664.2 → 66,154.2`; `mt8_counter_ops_per_s` `226,726.9 → 219,036.1`; `avg_child_rss_2r_mb` `10.50 → 10.80`; `avg_child_rss_8r_mb` `10.79 → 11.14`; `total_bench_cpu_s` `0.817 → 0.821`; `fds_delta_max` `0 → 0`; `threads_post_shutdown_max` `1 → 1`; `zombies_total` `0 → 0`. The `+0.375 ms` median delta on `fork_8r_ms` reflects the extra non-blocking `_shutdown_lock` check, fresh set `Event` handling, and provider unregistered-reader scan across 8 readers; collection, startup, and shutdown medians are unchanged or slightly faster.

### Remaining limitations

- No dependency files (`pyproject.toml`) changed; `pip-audit` was not re-run online (prior run skipped 4 unpublished local workspace packages).
- Pre-fork delta duplication (`#6061`) remains identical on baseline and patched delta E2E runs (count `3`).
- Issue `#3697` root cause remains unconfirmed.
