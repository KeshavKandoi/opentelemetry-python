# Copyright The OpenTelemetry Authors
# SPDX-License-Identifier: Apache-2.0
"""Concurrency, fork stress, exporter behavior, and Gunicorn-style multi-worker stress tests."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import warnings

import opentelemetry.sdk.metrics._internal as metrics_internal
import opentelemetry.sdk.metrics._internal.export as metrics_export
from opentelemetry.sdk.metrics import Counter, MeterProvider
from opentelemetry.sdk.metrics._internal.aggregation import AggregationTemporality
from opentelemetry.sdk.metrics._internal.point import MetricsData
from opentelemetry.sdk.metrics.export import (
    MetricExporter,
    MetricExportResult,
    PeriodicExportingMetricReader,
)

warnings.filterwarnings("ignore", message="This process", category=DeprecationWarning)


class ConfigurableExporter(MetricExporter):
    def __init__(self, delay_s: float = 0.0, mode: str = "healthy") -> None:
        super().__init__(preferred_temporality={Counter: AggregationTemporality.CUMULATIVE})
        self.delay_s = delay_s
        self.mode = mode  # healthy | slow | unavailable | raises
        self._lock = threading.Lock()
        self.success_count = 0
        self.failure_count = 0
        self.last_counter_values: dict[str, int] = {}
        self.export_times_ms: list[float] = []

    def export(self, metrics_data: MetricsData, timeout_millis: float = 10_000, **kwargs) -> MetricExportResult:
        t0 = time.perf_counter()
        if self.delay_s > 0:
            time.sleep(self.delay_s)
        dt = (time.perf_counter() - t0) * 1000.0
        if self.mode == "raises":
            with self._lock:
                self.failure_count += 1
                self.export_times_ms.append(dt)
            raise RuntimeError("simulated exporter outage")
        if self.mode == "unavailable":
            with self._lock:
                self.failure_count += 1
                self.export_times_ms.append(dt)
            return MetricExportResult.FAILURE
        with self._lock:
            self.success_count += 1
            self.export_times_ms.append(dt)
            for rm in metrics_data.resource_metrics:
                for sm in rm.scope_metrics:
                    for m in sm.metrics:
                        if m.name == "stress_total":
                            for dp in m.data.data_points:
                                key = str(dp.attributes.get("worker", "unknown"))
                                self.last_counter_values[key] = dp.value
        return MetricExportResult.SUCCESS

    def shutdown(self, timeout_millis: float = 30_000, **kwargs) -> None:
        pass

    def force_flush(self, timeout_millis: float = 10_000) -> bool:
        return True


def wait_child(pid: int, timeout_s: float = 15.0) -> dict:
    deadline = time.monotonic() + timeout_s
    while True:
        wpid, status = os.waitpid(pid, os.WNOHANG)
        if wpid == pid:
            if os.WIFSIGNALED(status):
                return {"ok": False, "timeout": False, "signal": os.WTERMSIG(status), "exitcode": None}
            ec = os.waitstatus_to_exitcode(status)
            return {"ok": ec == 0, "timeout": False, "signal": None, "exitcode": ec}
        if time.monotonic() >= deadline:
            os.kill(pid, 9)
            os.waitpid(pid, 0)
            return {"ok": False, "timeout": True, "signal": 9, "exitcode": None}
        time.sleep(0.01)


def run_matrix_case(
    num_readers: int, num_threads: int, ops_per_thread: int = 200, exporter_mode: str = "healthy"
) -> dict:
    delay_s = 0.02 if exporter_mode == "slow" else 0.0
    exporters = [ConfigurableExporter(delay_s=delay_s, mode=exporter_mode) for _ in range(num_readers)]
    readers = [
        PeriodicExportingMetricReader(exp, export_interval_millis=15, export_timeout_millis=500) for exp in exporters
    ]
    provider = MeterProvider(metric_readers=readers, shutdown_on_exit=False)
    meter = provider.get_meter("stress")
    counter = meter.create_counter("stress_total")

    # Concurrent instrument initialization in parent + background recording/collecting during fork!
    stop_parent = threading.Event()
    parent_errors = []

    def parent_worker(tid: int):
        try:
            # Also exercise concurrent instrument creation
            local_c = meter.create_counter(f"init_c_{tid % 4}")
            for i in range(50):
                if stop_parent.is_set():
                    break
                counter.add(1, {"worker": "parent"})
                local_c.add(1, {"tid": tid})
                if i % 10 == 0:
                    time.sleep(0.001)
        except Exception as exc:
            parent_errors.append(repr(exc))

    p_threads = [threading.Thread(target=parent_worker, args=(i,)) for i in range(min(num_threads, 8))]
    for t in p_threads:
        t.start()

    # Wait until at least some activity is underway, then fork!
    time.sleep(0.02)
    r_fd, w_fd = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(r_fd)
        # Child runs full thread matrix + concurrent instrument init + periodic collection
        barrier = threading.Barrier(num_threads)
        child_errors = []

        # Track whether child's consumer._lock was still locked/replaced cleanly
        consumer = provider._measurement_consumer
        lock_ok = consumer._lock.acquire(timeout=1.0)
        if lock_ok:
            consumer._lock.release()

        def child_worker(tid: int):
            try:
                c2 = meter.create_counter(f"child_init_{tid % 4}")
                barrier.wait(timeout=5.0)
                for _ in range(ops_per_thread):
                    counter.add(1, {"worker": "child"})
                    c2.add(1, {"tid": tid})
            except Exception as exc:
                child_errors.append(repr(exc))

        c_threads = [threading.Thread(target=child_worker, args=(i,)) for i in range(num_threads)]
        t0 = time.perf_counter()
        for t in c_threads:
            t.start()
        for t in c_threads:
            t.join(timeout=10.0)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        incomplete_threads = sum(1 for t in c_threads if t.is_alive())

        deadlocked = False
        sh_t = threading.Thread(target=provider.shutdown, kwargs={"timeout_millis": 2000}, daemon=True)
        sh_t.start()
        sh_t.join(timeout=5.0)
        if sh_t.is_alive():
            deadlocked = True

        # Check remaining reader threads after shutdown
        lingering_readers = sum(1 for r in readers if r._daemon_thread is not None and r._daemon_thread.is_alive())
        total_success = sum(e.success_count for e in exporters)
        total_fail = sum(e.failure_count for e in exporters)
        per_reader_vals = [e.last_counter_values.get("child", 0) for e in exporters]
        expected_child = num_threads * ops_per_thread
        lost_by_reader = [expected_child - v for v in per_reader_vals] if exporter_mode == "healthy" else None

        res = {
            "readers": num_readers,
            "threads": num_threads,
            "exporter_mode": exporter_mode,
            "lock_ok_on_entry": lock_ok,
            "elapsed_ms": round(elapsed_ms, 2),
            "incomplete_threads": incomplete_threads,
            "deadlocked": deadlocked,
            "lingering_readers": lingering_readers,
            "child_errors": child_errors,
            "total_success_exports": total_success,
            "total_failed_exports": total_fail,
            "expected_child_count": expected_child,
            "min_reader_child_count": min(per_reader_vals) if per_reader_vals else 0,
            "max_reader_child_count": max(per_reader_vals) if per_reader_vals else 0,
            "lost_any": any(x != 0 for x in lost_by_reader) if lost_by_reader is not None else None,
        }
        os.write(w_fd, json.dumps(res).encode())
        os.close(w_fd)
        os._exit(2 if (deadlocked or incomplete_threads > 0 or not lock_ok) else (1 if child_errors else 0))

    os.close(w_fd)
    stop_parent.set()
    for t in p_threads:
        t.join(timeout=5.0)
    raw = b""
    while chunk := os.read(r_fd, 65536):
        raw += chunk
    os.close(r_fd)
    child_wait = wait_child(pid, timeout_s=15.0)
    provider.shutdown(timeout_millis=2000)
    parent_lingering = sum(1 for r in readers if r._daemon_thread is not None and r._daemon_thread.is_alive())
    rec = (
        json.loads(raw.decode())
        if raw
        else {"readers": num_readers, "threads": num_threads, "exporter_mode": exporter_mode, "deadlocked": True}
    )
    rec["child_wait"] = child_wait
    rec["parent_errors"] = parent_errors
    rec["parent_lingering_readers"] = parent_lingering
    return rec


def run_repeated_forks(forks: int = 30, readers_count: int = 4) -> dict:
    """Repeated forks with active parent threads and short export interval; checks zombies, deadlocks, and counts."""
    exporters = [ConfigurableExporter() for _ in range(readers_count)]
    readers = [
        PeriodicExportingMetricReader(e, export_interval_millis=10, export_timeout_millis=500) for e in exporters
    ]
    provider = MeterProvider(metric_readers=readers, shutdown_on_exit=False)
    counter = provider.get_meter("repeated_fork").create_counter("stress_total")

    stop = threading.Event()

    def hammer():
        while not stop.is_set():
            counter.add(1, {"worker": "parent"})
            time.sleep(0.0005)

    t = threading.Thread(target=hammer, daemon=True)
    t.start()

    deadlocks = 0
    failures = 0
    lost = 0
    t0 = time.perf_counter()
    for i in range(forks):
        pid = os.fork()
        if pid == 0:
            counter.add(10, {"worker": f"child_{i}"})
            sh_t = threading.Thread(target=provider.shutdown, kwargs={"timeout_millis": 1500}, daemon=True)
            sh_t.start()
            sh_t.join(timeout=4.0)
            if sh_t.is_alive():
                os._exit(2)
            ok = all(e.last_counter_values.get(f"child_{i}") == 10 for e in exporters)
            os._exit(0 if ok else 3)
        cw = wait_child(pid, timeout_s=8.0)
        if cw["timeout"] or cw["exitcode"] == 2:
            deadlocks += 1
        elif cw["exitcode"] == 3:
            lost += 1
        elif not cw["ok"]:
            failures += 1

    elapsed_s = time.perf_counter() - t0
    stop.set()
    t.join(2.0)
    provider.shutdown(timeout_millis=2000)
    return {
        "test": "repeated_forks",
        "forks": forks,
        "readers": readers_count,
        "elapsed_s": round(elapsed_s, 3),
        "deadlocks": deadlocks,
        "failures": failures,
        "lost_measurements": lost,
    }


def main() -> None:
    label = sys.argv[1] if len(sys.argv) > 1 else "unknown"
    matrix = [
        # Vary readers: 1, 2, 4, 8, 16, 24
        (1, 1, 200, "healthy"),
        (2, 4, 200, "healthy"),
        (4, 8, 200, "healthy"),
        (8, 16, 150, "healthy"),
        (16, 16, 100, "healthy"),
        (24, 32, 80, "healthy"),
        # Vary threads with 4 readers: 1, 4, 8, 16, 32
        (4, 1, 200, "healthy"),
        (4, 4, 200, "healthy"),
        (4, 16, 150, "healthy"),
        (4, 32, 100, "healthy"),
        # Exporter modes
        (4, 8, 100, "slow"),
        (4, 8, 100, "unavailable"),
        (4, 8, 100, "raises"),
    ]
    results = []
    for nr, nt, ops, mode in matrix:
        results.append(run_matrix_case(nr, nt, ops, mode))
    repeated = run_repeated_forks(forks=30, readers_count=4)
    print(
        json.dumps(
            {
                "label": label,
                "metrics_internal_file": metrics_internal.__file__,
                "metrics_export_file": metrics_export.__file__,
                "matrix": results,
                "repeated_forks": repeated,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
