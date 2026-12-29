# PR #6187: reader startup after fork

The [review request](https://github.com/open-telemetry/opentelemetry-python/pull/6187#issuecomment-8174324443) separates child initialization from shutdown recovery. The local change restores the original shutdown methods. **Two of three reduced restart runs exceeded the Gunicorn stop deadline.** The cause is unresolved. The inherited-lock regressions passed on both platforms. Neither finding establishes the cause of [#3697](https://github.com/open-telemetry/opentelemetry-python/issues/3697).

## Scope and provenance

| Source | Identity |
| --- | --- |
| Local review branch | `fix/metric-reader-fork-order-review` |
| Before, PR head | `a444ecb84c66a4fa43bf25af98fbe68a33fee8d6` |
| Before lifecycle hardening | `d5a4f1fbcdae01e75c72940adfacb18c8f69c503` |
| Separate development snapshot | `85bfa21667dde19ae283ac37fc13f75bea7f6c22` |
| Reduced provider blob | `c13bcf1894ead9208e0036e41a3da2729bc86d83` |
| Reduced periodic reader blob | `a177346a4d662b4f331f2415d60ebbf5edbf324a` |

The reduced build has no commit ID. Compare the two blobs with git hash-object. Both SDKs were loaded by source path, with the same API and dependencies. The comparison uses the prior PR revision with custom shutdown as the control. No earlier performance or correctness totals are used below.

The current PR retains the following:

- The child recreates the export lock for periodic and manual readers. An infinite interval starts no worker. The shutdown event is replaced in the child because an inherited condition mutex can be locked. A stopped reader keeps a signaled event and stays stopped.
- Attached tickers start after collection lock reset and provider resource refresh. The provider checks readers whose collection callback was already bound when fork interrupted first registration. The late hook records actual registration in the child. The registration lock, registration flag and per-process restart marker prevent missed and duplicate starts in that window and on a nested fork.
- Detachment, callback rebinding, manual collection, repeated registration, nested fork and startup-order tests are unchanged. The local periodic reader test file is identical to the PR head.

The two shutdown methods match the syntax trees from the pre-hardening revision. The reader and provider again use `Once`. Their custom shutdown locks, progress and completion flags, per-reader completion set, exporter-start guard and shutdown lock recovery are excluded. The separate lifecycle test file remains on the development branch. To inspect it without switching branches, use `git show fix/metric-reader-fork-startup-order:opentelemetry-sdk/tests/metrics/test_shutdown_fork_safety.py`. No production change in this review adds a reader start, reorders callback binding or changes export temporality.

The PR targets main. The changelog workflow checks every newly added fragment against the PR number. The PR inherited a fragment named for #5788. There was no Skip Changelog label at review time. Its reader and metrics lock scope is now summarized in [the #6187 fragment](../../../.changelog/6187.fixed). The draft rendered successfully. The main changelog was untouched.

## Fresh checks on the reduced tree

Both full suites remain red. The exception was an AttributeError importing the console log exporter. The same test failed in separate unchanged-SDK controls on macOS and Linux. A baseline test failure does not clear the release gate. This report gives results for the review build only. The older development validation files are excluded from these counts.

| Check | Observation |
| --- | --- |
| macOS arm64, CPython 3.12.13 | 10 focused startup and inheritance cases passed five times. SDK metrics: 382 passed, 1 skipped, 68 subtests passed. |
| Full macOS SDK | 1,048 passed, 3 skipped, 142 passing subtests, 1 failure. |
| Linux arm64, isolated Docker Python 3.12.16 | 26 periodic reader cases passed. Full SDK: 1,049 passed, 2 skipped, 142 passing subtests, 1 failure. |
| Matched failure control | The console exporter import test failed on both platforms and on unchanged HEAD in the same environments. The logs export module lacked ConsoleLogRecordExporter. This remains a failed check. |
| Repository Ruff | Lint passed. All 881 files passed the format check. |
| SDK Pylint | Single-process Python 3.12 reported R1732 on the pre-existing nonblocking child registration lock acquisition. Exit code 8, rounded score 10/10. The lock acquisition line is unchanged. |
| Repository Pyright | The 3.12 target reported three errors. The API metadata test references SelectableGroups and the typecheck environment supplied two Python 3.15 template-string diagnostics. No changed module had a diagnostic. |

The CPython runs emitted multithreaded-fork warnings. The Linux fixture used read-only source mounts, local package entry points and disabled external networking. Only focused checks and the two full suites above are claimed. No new dependency, security audit or cross-platform CI result is inferred from the earlier review.

### Concurrency and telemetry

The 13-case matrix covered one to 24 readers, one to 32 writers, healthy, delayed, unavailable and raising exporters. There were no recorded worker errors, deadlocks, incomplete threads or lingering reader threads. Thirty additional forks with four readers reported no deadlock, failure or lost measurement. Failed delivery remains possible under deliberately failing exporters. All five startup checks entered collection with a fresh child lock and instance ID. The process-exit check exported 42 and exited zero.

On both SDKs, a parent, child and grandchild each used one manual reader alone or alongside a periodic reader. Four writers each recorded 250 values while two threads flushed. Each reader produced 1,000 histogram observations using the last cumulative count or summed delta counts. The exporter guard detected no overlapping exports and all tickers stopped. The runs began with empty histograms.

Flask reload and Gunicorn startup with post-load, preload and gated preload served four requests each. All four servers exited zero. The local OTLP HTTP and gRPC runs used Gunicorn, a preloaded Flask app and Collector Contrib 0.128.0. All seven scenarios matched their expected route, histogram and error counts. The reduced cases covered HTTP cumulative and delta, HTTP HUP reload, gRPC cumulative and HTTP delta with a pre-fork marker. Two control scenarios checked HTTP cumulative and the marker. Every process group returned zero and reported live readers before shutdown and no zombies after. One pre-fork delta marker still appeared three times on both builds.

The inherited-lock phase probes for manual export, flush, periodic export, event wait, detached, standalone and stopped readers all returned zero in the child. A fork paused during Event.set preserved the stopped state.

### Audit boundaries

Provider and reader shutdown still own individual once-only guards. The synchronous consumer serializes collection and updates its storage mapping under its own lock. PR #5788 already resets the consumer, storage, view and aggregation locks in the child. The provider resets its registry and meter locks before invoking the retained registration fallback. The reader recreates its export mutex before any permitted ticker start. Its event is independent of that mutex. A detached collector has no late start. Rebinding cannot register a second child restart. Replacing a lock in the child cannot free a thread already waiting on an earlier copy, which is why the ordering checks remain essential.

The export mutex serializes export calls on one reader. Calling force_flush collects and then invokes the exporter's own flush hook outside that critical section. This PR makes no promise about fork behavior of application callbacks, locks inside transport clients, or simultaneous reuse of the same exporter by independent readers. A returned shutdown call alone does not prove a child ticker stopped. The fork tests also inspect worker liveness. No shutdown cleanup policy is added for a fork halfway through reader construction.

### Registration coverage

The first hardening probe targeted a local function inside a once-only registration guard that does not exist in this PR. It expired while waiting for its test gate. The original review control likewise lacked that gate. Neither attempt is a registration pass or a child hang. Instead, the retained real-fork regression holds the dedicated registration lock and checks that repeated child binding registers exactly one callback. The parameterized test forks immediately before and after OS registration and checks the grandchild. Both cases passed on every focused repetition. The retained tests were run verbatim.

## Deferred shutdown work

The development implementation tracks partial shutdown. Those guarantees are deliberately outside this PR. A gated helper thread paused at entry to the real once-only shutdown callback. The main thread then forked and the parent released the helper. In separate reader and provider trials, the child called shutdown and remained in Once.do_once until a three-second alarm terminated it. The provider probe was run independently after the old registration probe could no longer reach its gate. The removed registration-Once control could not reach its old gate because registration still uses the dedicated child restart lock. The unchanged registration regressions are the relevant controls there.

Resetting the event solves an inherited condition wait. It cannot release an inherited Once lock mid-transition. Repeating a half-finished exporter shutdown also requires a policy on cleanup ownership. Keep the separate reader and provider shutdown implementation and its tests on the development branch for that discussion.

### Reproducing the inherited shutdown guard risk

In a separate subprocess for each guard, create a periodic reader with a 60 s interval and attach it to a provider with automatic shutdown disabled. On a helper thread use a Python call trace filtered to the reader or provider's inner shutdown callback. At entry, signal a parent event and wait on a release event for at most six seconds. This gate is inside the existing Once critical section. Have the main thread wait up to three seconds for the entry signal and fork. Release the helper in the parent. In the child arm a three-second process alarm, schedule repeated stack dumps and invoke shutdown on the same object. The parent joins the helper and reaps the child. In the reduced build both children stopped at the inherited guard. The old helper designed for a callback registration Once did not reach its gate. That is expected with the retained registration lock.

## Matched timing sample

Five interleaved rounds per revision ran on the same macOS machine under 3.12.13 in the order B A A B A B B A B A. Before includes the shutdown redesign and after is this scope reduction. Each round, per mode, timed 2,000 explicit collections and 2,000 direct dispatches to a counting no-op sink. The harness timed 25 provider startups with first recording, 25 child fork/collect/shutdown/exit/wait round trips and 25 parent shutdowns. Every child was waited for. Manual uses infinity and periodic uses a 60-second interval with explicit measurements during the run.

Microseconds, before → after. Each column shows the median of five per-round nearest-rank estimates. For 25 observations, P99 and P99.5 both select the largest observation. There is no network export in these samples.

| Reader | Operation | P50 | P95 | P99 | P99.5 | Max | P50 change |
| --- | --- | --- | --- | --- | --- | --- | --- |
| manual | Collection | 7.042 → 7.041 | 7.667 → 7.458 | 10.041 → 9.958 | 22.417 → 11.209 | 111.084 → 57.458 | -0.0% |
| manual | Export dispatch | 0.625 → 0.625 | 0.666 → 0.625 | 0.709 → 0.667 | 0.750 → 0.708 | 4.125 → 2.625 | +0.0% |
| manual | Startup | 525.833 → 523.375 | 795.458 → 824.958 | 903.250 → 957.292 | 903.250 → 957.292 | 903.250 → 957.292 | -0.5% |
| manual | Fork round trip | 2,683.250 → 2,740.375 | 4,333.833 → 3,677.708 | 5,904.458 → 3,864.291 | 5,904.458 → 3,864.291 | 5,904.458 → 3,864.291 | +2.1% |
| manual | Shutdown | 62.917 → 68.000 | 104.500 → 115.625 | 118.500 → 125.917 | 118.500 → 125.917 | 118.500 → 125.917 | +8.1% |
| periodic | Collection | 7.000 → 7.000 | 7.459 → 7.459 | 9.875 → 9.792 | 17.208 → 11.291 | 76.417 → 61.583 | +0.0% |
| periodic | Export dispatch | 0.625 → 0.584 | 0.625 → 0.625 | 0.708 → 0.708 | 0.709 → 0.750 | 3.625 → 9.666 | -6.6% |
| periodic | Startup | 417.500 → 436.291 | 567.958 → 582.125 | 590.708 → 696.625 | 590.708 → 696.625 | 590.708 → 696.625 | +4.5% |
| periodic | Fork round trip | 2,778.000 → 2,962.584 | 3,745.916 → 4,082.125 | 3,998.833 → 4,865.041 | 3,998.833 → 4,865.041 | 3,998.833 → 4,865.041 | +6.6% |
| periodic | Shutdown | 279.000 → 287.750 | 336.000 → 368.875 | 406.667 → 624.083 | 406.667 → 624.083 | 406.667 → 624.083 | +3.1% |

Rates are calls per second. CPU uses process time divided by wall duration × 100. RSS is parent resident memory in MiB. Growth is the within-round RSS change. Thread counts are the largest sampled start/high/end counts across rounds. FD is the largest end-minus-start descriptor change. The final column sums zombies detected after reaping.

| Reader | Build | Collections/s | Dispatches/s | CPU % | RSS MiB | Growth MiB | FD delta | Threads | Zombies |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| manual | before | 135846.66 | 1630789.3 | 46.38 | 31.64 | 0.7 | 0 | 1/2/1 | 0 |
| manual | after | 138858.31 | 1635607.84 | 47.17 | 30.62 | 0.78 | 0 | 1/2/1 | 0 |
| periodic | before | 137499.56 | 1637201.14 | 49.13 | 32.48 | 0.53 | 0 | 1/4/1 | 0 |
| periodic | after | 137421.62 | 1633812.07 | 47.8 | 31.58 | 0.53 | 0 | 1/2/1 | 0 |

Median fork round trips rose 2.1% in manual and 6.6% in periodic mode. Scheduler noise, short runs and limited tail samples prevent attribution to a particular line. No stable speedup is established.

## HTTP traffic and termination

Synthetic loopback requests, Flask and four preloaded Gunicorn workers with HTTP OTLP, local Collector and k6. Baseline means the prior revision. Patched means the reduced working diff. Inputs used matched client schedules. Percentiles and stop latency are milliseconds. Every k6 process exited zero. A request success alone does not demonstrate graceful service shutdown.

| Scenario | Variant | Requests | HTTP failures | RPS | P50 | P95 | P99 | P99.5 | Max | Stop ms | Server exit |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| smoke | baseline | 90 | 0 | 17.88 | 2.341 | 8.8 | 16.371 | 17.021 | 17.67 | 290.01 | 0 |
| smoke | patched | 89 | 0 | 17.76 | 2.028 | 7.661 | 12.415 | 14.574 | 16.733 | 289.15 | 0 |
| normal | baseline | 1823 | 0 | 181.29 | 2.303 | 5.98 | 10.957 | 11.935 | 28.145 | 397.66 | 0 |
| normal | patched | 1678 | 0 | 167.05 | 1.622 | 16.582 | 143.39 | 186.344 | 267.683 | 275.74 | 0 |
| restart 1 | baseline | 5223 | 0 | 371.84 | 1.657 | 6.146 | 19.785 | 30.68 | 67.284 | 5279.92 | 0 |
| restart 1 | patched | 5216 | 0 | 372.35 | 1.496 | 4.845 | 31.251 | 61.282 | 100.412 | 10010.37 | -9 |
| restart 2 | baseline | 5264 | 0 | 367.38 | 1.57 | 5.275 | 15.054 | 20.469 | 179.373 | 5395.93 | 0 |
| restart 2 | patched | 5181 | 0 | 368.92 | 1.6 | 7.095 | 22.828 | 33.037 | 63.431 | 7940.27 | 0 |
| restart 3 | baseline | 5139 | 0 | 366.87 | 2.137 | 6.324 | 15.055 | 28.012 | 63.283 | 5261.18 | 0 |
| restart 3 | patched | 5146 | 0 | 366.72 | 2.168 | 6.336 | 9.347 | 46.681 | 79.879 | 10012.33 | -9 |

The restart harness sends SIGHUP after five seconds, then SIGTERM after traffic and a final export period. If the master is still present after ten seconds, the harness sends SIGKILL. Two of three reduced runs reached that deadline versus zero of three prior runs. No zombies were reported. The runs lack stack captures and cannot distinguish a reader wait from worker drainage, exporter retries or another cause. Obtain worker and master stacks before the kill deadline in a separate diagnostic run. This finding prevents a clean shutdown sign-off. The original historical raw traces were unavailable on this branch. No previous numbers or synthetic substitutes are presented as a real-traffic replay.

## Recheck without switching branches

Use an existing Python 3.12 SDK test environment from the repository root. Run the commands independently, since the console exporter check can fail. Use the development branch's existing replay fixtures only for local testing. The fixture directory was extracted as a temporary archive with no Git metadata.

~~~sh
export PATH="$PWD/.tox/py312-test-opentelemetry-sdk/bin:$PATH"
export PYTHONDONTWRITEBYTECODE=1
D=$(mktemp -d)
export BASE="$D" PATCH="$PWD"
git archive HEAD opentelemetry-sdk/src | tar -xf - -C "$D"
git archive fix/metric-reader-fork-startup-order docs/contribution-notes/metric-reader-fork-startup/replay | tar -xf - -C "$D" --strip-components=3
T=opentelemetry-sdk/tests/metrics/test_periodic_exporting_metric_reader.py
python -m pytest -p no:cacheprovider -q "$T" -k 'fork or inherited_locks or child_restarts'
python -m pytest -p no:cacheprovider -q opentelemetry-sdk/tests/metrics
python -m pytest -p no:cacheprovider -q opentelemetry-sdk/tests
PYTHONPATH="$BASE/opentelemetry-sdk/src" python -m pytest -q -p no:cacheprovider opentelemetry-sdk/tests/test_configurator.py::TestImportExporters::test_console_exporters
ruff check --no-cache .
ruff format --check --no-cache .
python -m pylint -j 1 opentelemetry-sdk
.tox/typecheck/bin/pyright --pythonversion 3.12 --pythonpath "$PWD/.tox/typecheck/bin/python"
towncrier build --draft --version Unreleased
~~~

Use the existing integration environment with Gunicorn, Flask, psutil, requests, gRPC, matching OTLP packages, k6 and otelcol-contrib on PATH. Verify SDK paths for both workers. Localhost Collector ports 4317 and 4318 must be free. Use a fresh temporary directory to avoid saving transcripts in the checkout.

~~~sh
R="$D/replay"
python "$R/concurrency.py" scoped > "$D/matrix.json"
python "$R/fork_probe.py" > "$D/startup.json"
python "$R/exit_probe.py" > "$D/exit.json"
python "$R/run_e2e_collector.py" > "$D/integration.json"
python "$R/run_k6_suite.py" smoke normal restart > "$D/load.json"
python "$R/run_k6_suite.py" restart restart > "$D/retry.json"
~~~

The validation scripts and measurement inputs are local. Keep raw output private because it can contain process IDs, worker logs and source paths. The tables above include only the relevant summaries. No branch creation, commit or publication is part of this comparison.
