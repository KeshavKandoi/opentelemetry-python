# Copyright The OpenTelemetry Authors
# SPDX-License-Identifier: Apache-2.0
"""Performance, latency percentile, throughput, memory, FD, thread, and cardinality benchmarks."""

from __future__ import annotations

import gc
import json
import math
import os
import statistics
import sys
import threading
import time
import warnings

import psutil

from opentelemetry.sdk.metrics import Counter, MeterProvider
from opentelemetry.sdk.metrics.export import (
    MetricExporter,
    MetricExportResult,
    PeriodicExportingMetricReader,
)

warnings.filterwarnings("ignore", message="This process", category=DeprecationWarning)


def percentile_stats(samples_ns: list[float], unit_divisor: float = 1_000.0) -> dict:
    """unit_divisor=1000 -> microseconds; 1_000_000 -> milliseconds."""
    if not samples_ns:
        return {"n": 0}
    vals = sorted(x / unit_divisor for x in samples_ns)
    n = len(vals)

    def pct(p: float) -> float:
        if n == 1:
            return vals[0]
        k = (n - 1) * (p / 100.0)
        f = math.floor(k)
        c = math.ceil(k)
        if f == c:
            return vals[int(k)]
        return vals[f] * (c - k) + vals[c] * (k - f)

    mean = statistics.fmean(vals)
    stdev = statistics.stdev(vals) if n > 1 else 0.0
    return {
        "n": n,
        "min": round(vals[0], 3),
        "mean": round(mean, 3),
        "p50": round(pct(50.0), 3),
        "p90": round(pct(90.0), 3),
        "p95": round(pct(95.0), 3),
        "p99": round(pct(99.0), 3),
        "p99.5": round(pct(99.5), 3),
        "p100_max": round(vals[-1], 3),
        "stdev": round(stdev, 3),
        "cv_pct": round((stdev / mean * 100.0) if mean > 0 else 0.0, 2),
    }


class NoopExporter(MetricExporter):
    def __init__(self, cardinality_limits=None):
        super().__init__()
        self._cardinality_limits = cardinality_limits

    def export(self, metrics_data, timeout_millis=10_000, **kwargs):
        return MetricExportResult.SUCCESS

    def shutdown(self, timeout_millis=30_000, **kwargs):
        pass

    def force_flush(self, timeout_millis=10_000):
        return True


def bench_recording_and_collection() -> dict:
    exp = NoopExporter()
    reader = PeriodicExportingMetricReader(exp, export_interval_millis=600_000)
    provider = MeterProvider(metric_readers=[reader], shutdown_on_exit=False)
    meter = provider.get_meter("bench")
    counter = meter.create_counter("bench.counter")
    hist = meter.create_histogram("bench.hist")
    attrs = {"route": "/api/items", "method": "GET", "status": 200}

    # Warm-up
    for _ in range(2000):
        counter.add(1, attrs)
        hist.record(12.5, attrs)
    for _ in range(100):
        reader.collect()

    # Counter recording latency (n=20,000)
    c_samples = []
    t_all0 = time.perf_counter()
    for _ in range(20_000):
        t0 = time.perf_counter_ns()
        counter.add(1, attrs)
        c_samples.append(time.perf_counter_ns() - t0)
    c_wall = time.perf_counter() - t_all0

    # Histogram recording latency (n=20,000)
    h_samples = []
    t_all0 = time.perf_counter()
    for i in range(20_000):
        t0 = time.perf_counter_ns()
        hist.record(float(i % 100), attrs)
        h_samples.append(time.perf_counter_ns() - t0)
    h_wall = time.perf_counter() - t_all0

    # Collection latency (n=1,000)
    col_samples = []
    t_all0 = time.perf_counter()
    for _ in range(1000):
        counter.add(1, attrs)
        t0 = time.perf_counter_ns()
        provider._measurement_consumer.collect(reader)
        col_samples.append(time.perf_counter_ns() - t0)
    col_wall = time.perf_counter() - t_all0

    # Export (receive_metrics) latency with NoopExporter (n=1,000)
    metrics_data = provider._measurement_consumer.collect(reader)
    exp_samples = []
    for _ in range(1000):
        t0 = time.perf_counter_ns()
        reader._receive_metrics(metrics_data)
        exp_samples.append(time.perf_counter_ns() - t0)

    # Multi-thread recording throughput (8 threads x 10,000 ops = 80,000 ops)
    barrier = threading.Barrier(8)

    def worker():
        barrier.wait()
        for _ in range(10_000):
            counter.add(1, attrs)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    t0 = time.perf_counter()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    mt_wall = time.perf_counter() - t0

    provider.shutdown()
    return {
        "counter_record_us": percentile_stats(c_samples, 1_000.0),
        "counter_record_ops_per_s": round(20_000 / c_wall, 1),
        "histogram_record_us": percentile_stats(h_samples, 1_000.0),
        "histogram_record_ops_per_s": round(20_000 / h_wall, 1),
        "collect_us": percentile_stats(col_samples, 1_000.0),
        "collect_ops_per_s": round(1000 / col_wall, 1),
        "receive_metrics_noop_us": percentile_stats(exp_samples, 1_000.0),
        "mt8_counter_ops_per_s": round(80_000 / mt_wall, 1),
        "mt8_wall_s": round(mt_wall, 4),
    }


def bench_reader_startup_shutdown(iters: int = 100) -> dict:
    # Warm-up
    for _ in range(10):
        r = PeriodicExportingMetricReader(NoopExporter(), export_interval_millis=600_000)
        p = MeterProvider(metric_readers=[r], shutdown_on_exit=False)
        p.shutdown()
    startup_ns = []
    shutdown_ns = []
    for _ in range(iters):
        t0 = time.perf_counter_ns()
        r = PeriodicExportingMetricReader(NoopExporter(), export_interval_millis=600_000)
        p = MeterProvider(metric_readers=[r], shutdown_on_exit=False)
        startup_ns.append(time.perf_counter_ns() - t0)
        t1 = time.perf_counter_ns()
        p.shutdown()
        shutdown_ns.append(time.perf_counter_ns() - t1)
    return {
        "startup_us": percentile_stats(startup_ns, 1_000.0),
        "shutdown_us": percentile_stats(shutdown_ns, 1_000.0),
    }


def bench_fork_overhead(reader_count: int = 2, iters: int = 50) -> dict:
    readers = [
        PeriodicExportingMetricReader(NoopExporter(), export_interval_millis=600_000) for _ in range(reader_count)
    ]
    provider = MeterProvider(metric_readers=readers, shutdown_on_exit=False)
    provider.get_meter("fork_bench").create_counter("c").add(1)
    proc = psutil.Process(os.getpid())
    fds_before = proc.num_fds()
    threads_before = proc.num_threads()
    rss_before = proc.memory_info().rss

    # Warm-up
    for _ in range(5):
        pid = os.fork()
        if pid == 0:
            os._exit(0)
        os.waitpid(pid, 0)

    fork_total_ns = []
    child_init_ns = []
    child_rss_samples = []
    for _ in range(iters):
        r_fd, w_fd = os.pipe()
        t0 = time.perf_counter_ns()
        pid = os.fork()
        if pid == 0:
            t_child = time.perf_counter_ns()
            os.close(r_fd)
            c_rss = psutil.Process(os.getpid()).memory_info().rss
            os.write(w_fd, f"{t_child},{c_rss}".encode())
            os.close(w_fd)
            os._exit(0)
        os.close(w_fd)
        raw = os.read(r_fd, 128).decode()
        os.close(r_fd)
        os.waitpid(pid, 0)
        t_done = time.perf_counter_ns()
        t_child_s, c_rss_s = raw.split(",")
        fork_total_ns.append(t_done - t0)
        child_init_ns.append(int(t_child_s) - t0)
        child_rss_samples.append(int(c_rss_s) / (1024 * 1024))

    fds_after = proc.num_fds()
    threads_after = proc.num_threads()
    rss_after = proc.memory_info().rss
    # Check zombies
    zombies = sum(1 for p in proc.children(recursive=False) if p.status() == psutil.STATUS_ZOMBIE)
    provider.shutdown()
    time.sleep(0.05)
    threads_post_shutdown = proc.num_threads()
    return {
        "reader_count": reader_count,
        "fork_roundtrip_ms": percentile_stats(fork_total_ns, 1_000_000.0),
        "fork_to_child_entry_ms": percentile_stats(child_init_ns, 1_000_000.0),
        "avg_child_rss_mb": round(sum(child_rss_samples) / len(child_rss_samples), 2),
        "parent_rss_before_mb": round(rss_before / (1024 * 1024), 2),
        "parent_rss_after_mb": round(rss_after / (1024 * 1024), 2),
        "parent_fds_delta": fds_after - fds_before,
        "parent_threads_before": threads_before,
        "parent_threads_after": threads_after,
        "parent_threads_post_shutdown": threads_post_shutdown,
        "zombies": zombies,
    }


def bench_cardinality_memory() -> list[dict]:
    out = []
    for card in (100, 1000, 5000):
        gc.collect()
        proc = psutil.Process(os.getpid())
        rss0 = proc.memory_info().rss
        reader = PeriodicExportingMetricReader(
            NoopExporter(),
            export_interval_millis=600_000,
            cardinality_limits={Counter: 10_000},
        )
        provider = MeterProvider(metric_readers=[reader], shutdown_on_exit=False)
        c = provider.get_meter("card").create_counter("card_counter")
        for i in range(card):
            c.add(1, {"k": f"val_{i}", "bucket": i % 16})
        t0 = time.perf_counter_ns()
        data = provider._measurement_consumer.collect(reader)
        col_ms = (time.perf_counter_ns() - t0) / 1_000_000.0
        n_pts = sum(
            len(m.data.data_points) for rm in data.resource_metrics for sm in rm.scope_metrics for m in sm.metrics
        )
        rss1 = proc.memory_info().rss
        provider.shutdown()
        out.append(
            {
                "cardinality": card,
                "collected_points": n_pts,
                "rss_delta_mb": round((rss1 - rss0) / (1024 * 1024), 2),
                "collect_ms": round(col_ms, 3),
            }
        )
    return out


def main() -> None:
    label = sys.argv[1] if len(sys.argv) > 1 else "unknown"
    import opentelemetry.sdk.metrics._internal as mi  # noqa: PLC0415
    import opentelemetry.sdk.metrics._internal.export as me  # noqa: PLC0415

    proc = psutil.Process(os.getpid())
    cpu0 = sum(proc.cpu_times()[:2])
    res = {
        "label": label,
        "metrics_internal": mi.__file__,
        "metrics_export": me.__file__,
        "rec_and_col": bench_recording_and_collection(),
        "startup_shutdown": bench_reader_startup_shutdown(iters=100),
        "fork_2r": bench_fork_overhead(reader_count=2, iters=50),
        "fork_8r": bench_fork_overhead(reader_count=8, iters=50),
        "cardinality": bench_cardinality_memory(),
    }
    cpu1 = sum(proc.cpu_times()[:2])
    res["total_bench_cpu_s"] = round(cpu1 - cpu0, 3)
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
