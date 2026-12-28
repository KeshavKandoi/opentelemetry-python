# Reproduction from the repository root

Use POSIX fork, preferably an isolated Linux host, CPython 3.12, Bash, Git, tar, uv and GNU `timeout`. On macOS, install GNU coreutils (`gtimeout`) and note the platform-specific requirements below. The original validation used Apple M1 Pro (`arm64`), macOS `Darwin 27.2.0` and CPython `3.12.13`.

## Platform-specific requirements and warnings

- **macOS Objective-C fork safety:** Gunicorn with `preload_app=True` and `requests` (system proxy lookup) can abort forked workers on macOS with `+[Swift.__SharedStringStorage initialize] may have been in progress in another thread when fork() was called`. The portable replay scripts intentionally omit macOS-only overrides; if reproducing on macOS, export `OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES` and `no_proxy=localhost,127.0.0.1` for local E2E/k6 runs only.
- **macOS ephemeral loopback ports:** Default macOS provides ~16,384 ephemeral ports (`49152–65535`) with `TIME_WAIT` retention. Because Gunicorn sync workers default to `Connection: close`, rapid back-to-back 50–100 VU k6 runs can hit `dial tcp ...: connect: can't assign requested address`. Allow sockets to drain between runs (or test on Linux).
- **OTLP gRPC across fork:** `run_e2e_collector.py` sets `GRPC_ENABLE_FORK_SUPPORT=1` and `GRPC_POLL_STRATEGY=poll` for the gRPC scenario.
- **Python 3.15 tooling incompatibilities:** Running `tox -e typecheck` under Python 3.15 triggers 2 errors in stdlib `string/templatelib.py` with `pyright 1.1.405` (repo code has 0 errors); running multiprocess `tox -e lint-opentelemetry-sdk` under Python 3.15 hits a `dill` `code.co_lnotab` crash. Use the focused Python 3.12 / `-j 1` commands below.
- **SDK test `PATH` requirement:** `TestTracer.test_shutdown` invokes `python` via subprocess; ensure the SDK virtualenv's `bin/` directory is on `PATH` when invoking `pytest` directly.
- **Bytecode caches:** `PYTHONDONTWRITEBYTECODE=1` prevents Python from creating `replay/__pycache__/` inside this directory.

## Prepare isolated source trees

Run these commands in the same shell from the branch root. Use a clean environment without inherited telemetry settings or credentials. The archives select only the SDK under comparison. Both variants share the current branch's API, semantic conventions, tests and dependencies. Check the four implementation and regression commits against the [overview](README.md) before running.

```bash
set -eu
NOTES="$PWD/docs/contribution-notes/metric-reader-fork-startup"
R="$NOTES/replay"
OUT=$(mktemp -d)
export BASE="$OUT/base" PATCH="$OUT/patched"
mkdir "$BASE" "$PATCH" "$OUT/initial"
git archive e525b59e3d0b26258a690fc6383b6d1de542e201 opentelemetry-sdk | tar -xf - -C "$BASE"
git archive b1b331f86ba0352d5f065c905c6b6d1a5b05d70e opentelemetry-sdk | tar -xf - -C "$OUT/initial"
git archive d5a4f1fbcdae01e75c72940adfacb18c8f69c503 opentelemetry-sdk | tar -xf - -C "$PATCH"
git log -5 --oneline
uv venv --python 3.12 "$OUT/env"
. "$OUT/env/bin/activate"
uv pip install ./opentelemetry-api ./opentelemetry-semantic-conventions ./opentelemetry-sdk \
  ./tests/opentelemetry-test-utils ./opentelemetry-proto \
  ./exporter/opentelemetry-exporter-http-transport ./exporter/opentelemetry-exporter-otlp-common \
  ./exporter/opentelemetry-exporter-otlp-proto-common \
  ./exporter/opentelemetry-exporter-otlp-proto-http ./exporter/opentelemetry-exporter-otlp-proto-grpc \
  pytest pytest-timeout flaky psutil requests flask gunicorn
uv pip check
export PYTHONDONTWRITEBYTECODE=1
use_sdk() {
  export PYTHONPATH="$1/opentelemetry-sdk/src"
  python -c 'import opentelemetry.sdk.metrics as m, os, pathlib; print(m.__file__); assert pathlib.Path(m.__file__).is_relative_to(os.environ["PYTHONPATH"])'
}
echo "Local results: $OUT"
```

Exact tested hashes are used above (`e525b59e3d0b26258a690fc6383b6d1de542e201` baseline, `b1b331f86ba0352d5f065c905c6b6d1a5b05d70e` initial patch, `d5a4f1fbcdae01e75c72940adfacb18c8f69c503` hardened branch). Resolve package versions against the recorded environment in [TEST_RESULTS.md](TEST_RESULTS.md) for closer comparisons. Local installs can differ from the historical dependency set.

## Minimal deterministic reproduction

The test holds a consumer lock while forking and inspects the lock object at each ticker start. A child exit status of one with the reader-start assertion is the expected baseline failure. A skip, timeout or import failure gives no evidence about ordering.

```bash
T=opentelemetry-sdk/tests/metrics/test_periodic_exporting_metric_reader.py
order=test_child_restarts_readers_after_collection_locks_are_reset
use_sdk "$BASE"
if timeout 30 python -m pytest -c /dev/null -p no:cacheprovider -q "$T" -k "$order"; then
  echo "Unexpected baseline pass"
else
  echo "Check for the inherited lock assertion above"
fi
use_sdk "$OUT/initial"
if timeout 30 python -m pytest -c /dev/null -p no:cacheprovider -q "$T" -k 'fork_between_callback_removal or repeated_set_collect_callback'; then
  echo "Unexpected initial lifecycle pass"
fi
use_sdk "$PATCH"
for i in $(seq 1 20); do
  timeout 30 python -m pytest -c /dev/null -p no:cacheprovider -q "$T" \
    -k "$order or fork_between_callback_removal or repeated_set_collect_callback"
done
```

The initial lifecycle checks should each observe two starts. The hardened version should observe zero during removal and one after repeated callback binding.

## Live forks and recording

The [probe](replay/fork_probe.py) holds the original lock in a second thread and delays reset by 150 ms with an actual 5 ms ticker. Inspect child-only hits and the inherited-lock field. A timeout on a daemon join can let shutdown return even if collection stopped progressing. The [exit check](replay/exit_probe.py) requires a clean child exit and one exported value of 42. The [matrix](replay/concurrency.py) reports child outcomes inside JSON. Check for timeouts, incomplete threads and lingering readers.

```bash
for build in baseline hardened; do
  if [ "$build" = baseline ]; then use_sdk "$BASE"; else use_sdk "$PATCH"; fi
  timeout 60 python "$R/fork_probe.py" > "$OUT/$build-order.json"
  timeout 180 python "$R/concurrency.py" "$build" > "$OUT/$build-matrix.json"
  timeout 30 python "$R/exit_probe.py" > "$OUT/$build-exit.json" || cat "$OUT/$build-exit.json"
done
```

## Interleaved SDK measurements

Run on an idle machine with other benchmarks stopped. Compare against [six saved summaries](micro.json). For each operation, average each percentile across three rounds before computing the percentage change. Results printed by the original harness include import paths. Keep new logs local.

```bash
for round in 1 2 3; do
  for build in baseline hardened; do
    if [ "$build" = baseline ]; then use_sdk "$BASE"; else use_sdk "$PATCH"; fi
    timeout 300 python "$R/bench_perf_and_mem.py" "$build" > "$OUT/$build-$round.json"
  done
done
unset PYTHONPATH
```

## Collector and load tests

Use verified `otelcol-contrib` and `k6` binaries on PATH. The run used Collector Contrib 0.167.0 and k6 2.4.0. Reserve loopback ports 4317, 4318, 8101–8107, 8201–8212 and the Collector's monitoring port. Run locally with the temporary environment active and synthetic inputs only. The [Collector config](replay/config_template.yaml) writes temporary JSON lines. The [integration runner](replay/run_e2e_collector.py) uses two preloaded workers, a 500 ms export interval and seven scenarios. Inspect the error route and inherited marker expectations in [test results](TEST_RESULTS.md).

```bash
otelcol-contrib --version
k6 version
gunicorn --version
export NO_PROXY=localhost,127.0.0.1
export no_proxy="$NO_PROXY"
python "$R/run_e2e_collector.py" > "$OUT/integration.json"
python - "$OUT/integration.json" <<'PY'
import json, sys
with open(sys.argv[1]) as stream:
    runs = json.load(stream)["scenarios"]
assert len(runs) == 7
for run in runs:
    print(run["scenario"], run.get("exact_match"))
    assert run["exact_match"] and run["all_readers_alive"]
    assert not run["zombies"] and run["gunicorn_exitcode"] == 0
PY
```

The [load runner](replay/run_k6_suite.py) starts a new Collector and four-worker Gunicorn server per variant. The first two batches used the initial ordering change. The restart scenario signals the master five seconds into the run. Reproduce that comparison as follows.

```bash
PATCH="$OUT/initial" python "$R/run_k6_suite.py" smoke normal increasing > "$OUT/batch1.json"
PATCH="$OUT/initial" python "$R/run_k6_suite.py" stress sustained restart > "$OUT/batch2.json"
PATCH="$OUT/initial" python "$R/run_k6_suite.py" stress > "$OUT/retry.json"
```

Omit the temporary PATCH assignment for a fresh hardened comparison. Keep batch order when studying socket pressure. The retry failed on nearly all patched requests. Inspect HTTP failures and process exit codes even if k6 reports success. Use a clean host with free ports and allow sockets to drain between independent series. The adapted runners derive paths and tool versions at runtime. See [load data](load.json) for the original measurements.

## SDK and tooling

Run each gate separately so a known failure does not suppress later checks. Check the SDK environment's Python is on PATH when running pytest directly. The following commands use the [repository workflow](../../../CONTRIBUTING.md).

```bash
unset PYTHONPATH
uvx --with tox-uv tox -e py312-test-opentelemetry-sdk -- -q -k periodic_exporting_metric_reader
uvx --with tox-uv tox -e py312-test-opentelemetry-sdk -- -q -k metrics
uvx --with tox-uv tox -e py312-test-opentelemetry-sdk -- -q --tb=short
internal=opentelemetry-sdk/src/opentelemetry/sdk/metrics/_internal
set -- "$internal/__init__.py" "$internal/export/__init__.py" "$T"
uvx ruff check "$@"
uvx ruff format --check "$@"
uvx bandit -q "$1" "$2"
uvx pip-audit --path "$(python -c 'import sysconfig; print(sysconfig.get_path("purelib"))')"
uvx --with tox-uv tox -e typecheck
uvx --with tox-uv tox -e lint-opentelemetry-sdk
```

For the focused fallbacks after tox creates its environments:

```bash
.tox/typecheck/bin/pyright --pythonversion 3.12 "$@"
.tox/lint-opentelemetry-sdk/bin/pylint -j 1 "$@"
```

Compare failures with [the recorded controls](TEST_RESULTS.md). The original test suite, audits, Collector and load runs were executed on macOS Darwin 27.2.0 (`arm64`) with CPython 3.12.13. The helpers here use a portable layout and do not require access to the original benchmark host.


For privacy, keep generated output under the temporary directory. In particular, import paths, numeric worker IDs, process instance attributes and Collector log tails may appear in local integration output. The retained summaries here exclude those fields. Use a clean shell without default OTLP authentication headers or exporter overrides. The runners require the [replay path helper](replay/replay_paths.py), [Flask app](replay/flask_app.py), [Gunicorn hooks](replay/gunicorn_conf.py) and [k6 scenario file](replay/load_test.js) in the same directory.
