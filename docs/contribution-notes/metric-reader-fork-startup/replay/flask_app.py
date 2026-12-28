# Copyright The OpenTelemetry Authors
# SPDX-License-Identifier: Apache-2.0
"""Real Flask + Gunicorn app wired with local OpenTelemetry Python SDK and OTLP HTTP/gRPC exporters.

Environment variables:
  OTEL_EXPORTER_MODE: 'http' or 'grpc'
  OTEL_TEMPORALITY: 'cumulative' or 'delta'
  OTEL_EXPORT_INTERVAL_MS: export interval in ms (default: 1000)
  OTEL_COLLECTOR_HTTP: default http://127.0.0.1:4318/v1/metrics
  OTEL_COLLECTOR_GRPC: default 127.0.0.1:4317
  SERVICE_NAME: default otel-fork-validation
  CARDINALITY_MOD: optional modulo for attribute cardinality testing (default: 0 = fixed)
  SIMULATED_WORK_MS: optional artificial CPU/sleep work in ms (default: 0)
  OTEL_PREFORK_PROVIDER: '1' (default) creates MeterProvider at module import (before Gunicorn fork!)
"""

from __future__ import annotations

import os
import threading
import time

from flask import Flask, jsonify, request

from opentelemetry.metrics import Observation
from opentelemetry.sdk.metrics import Counter, Histogram, MeterProvider
from opentelemetry.sdk.metrics._internal.aggregation import AggregationTemporality
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource

EXPORTER_MODE = os.environ.get("OTEL_EXPORTER_MODE", "http").lower()
TEMPORALITY_MODE = os.environ.get("OTEL_TEMPORALITY", "cumulative").lower()
EXPORT_INTERVAL_MS = float(os.environ.get("OTEL_EXPORT_INTERVAL_MS", "1000"))
SERVICE_NAME = os.environ.get("SERVICE_NAME", "otel-fork-validation")
CARDINALITY_MOD = int(os.environ.get("CARDINALITY_MOD", "0"))
SIMULATED_WORK_MS = float(os.environ.get("SIMULATED_WORK_MS", "0"))

if TEMPORALITY_MODE == "delta":
    PREFERRED_TEMPORALITY = {
        Counter: AggregationTemporality.DELTA,
        Histogram: AggregationTemporality.DELTA,
    }
else:
    PREFERRED_TEMPORALITY = {
        Counter: AggregationTemporality.CUMULATIVE,
        Histogram: AggregationTemporality.CUMULATIVE,
    }


def _build_exporter():
    if EXPORTER_MODE == "grpc":
        from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter as GrpcExporter  # noqa: PLC0415

        endpoint = os.environ.get("OTEL_COLLECTOR_GRPC", "127.0.0.1:4317")
        return GrpcExporter(
            endpoint=endpoint,
            insecure=True,
            preferred_temporality=PREFERRED_TEMPORALITY,
        )
    from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter as HttpExporter  # noqa: PLC0415

    endpoint = os.environ.get("OTEL_COLLECTOR_HTTP", "http://127.0.0.1:4318/v1/metrics")
    return HttpExporter(
        endpoint=endpoint,
        preferred_temporality=PREFERRED_TEMPORALITY,
    )


# Intentionally constructed BEFORE Gunicorn forks workers (the exact real-world preload pattern)!
_resource = Resource.create({"service.name": SERVICE_NAME, "deployment.environment": "local-validation"})
_exporter = _build_exporter()
_reader = PeriodicExportingMetricReader(
    _exporter,
    export_interval_millis=EXPORT_INTERVAL_MS,
    export_timeout_millis=5000,
)
_provider = MeterProvider(
    metric_readers=[_reader],
    resource=_resource,
    shutdown_on_exit=True,
)
_meter = _provider.get_meter("validation.flask.app", "1.0.0")
_req_counter = _meter.create_counter(
    "http.server.requests",
    unit="1",
    description="Total HTTP requests handled by Flask/Gunicorn worker",
)
_req_duration = _meter.create_histogram(
    "http.server.duration",
    unit="ms",
    description="HTTP request duration in milliseconds",
)
_error_counter = _meter.create_counter(
    "http.server.errors",
    unit="1",
    description="Total HTTP error responses",
)
_worker_state = {"in_flight": 0, "total_handled": 0}
_state_lock = threading.Lock()


def _observe_in_flight(options):
    yield Observation(_worker_state["total_handled"], {"worker.pid": str(os.getpid())})


_meter.create_observable_gauge(
    "app.worker.requests_handled",
    callbacks=[_observe_in_flight],
    unit="1",
    description="Total requests handled by this worker PID",
)

# Record a single pre-fork marker so we can inspect inherited behavior (e.g., #6061 in delta mode)
if os.environ.get("RECORD_PREFORK_MARKER", "0") == "1":
    _req_counter.add(1, {"route": "/prefork", "method": "INTERNAL", "status_code": 200})

app = Flask(__name__)
_seq = 0
_seq_lock = threading.Lock()


@app.route("/health")
def health():
    return jsonify(
        {
            "status": "ok",
            "pid": os.getpid(),
            "reader_alive": bool(_reader._daemon_thread and _reader._daemon_thread.is_alive()),
            "exporter_mode": EXPORTER_MODE,
            "temporality": TEMPORALITY_MODE,
        }
    )


@app.route("/api/items")
def items():
    global _seq
    t0 = time.perf_counter()
    if SIMULATED_WORK_MS > 0:
        time.sleep(SIMULATED_WORK_MS / 1000.0)
    with _seq_lock:
        _seq += 1
        idx = _seq
    attrs = {"route": "/api/items", "method": "GET", "status_code": 200}
    if CARDINALITY_MOD > 0:
        attrs["item.bucket"] = str(idx % CARDINALITY_MOD)
    _req_counter.add(1, attrs)
    with _state_lock:
        _worker_state["total_handled"] += 1
    dur_ms = (time.perf_counter() - t0) * 1000.0
    _req_duration.record(dur_ms, attrs)
    return jsonify({"ok": True, "pid": os.getpid(), "seq": idx})


@app.route("/api/work", methods=["POST"])
def work():
    t0 = time.perf_counter()
    payload = request.get_json(silent=True) or {}
    units = int(payload.get("units", 1))
    # Tiny deterministic CPU work
    acc = 0
    for i in range(min(units, 50) * 100):
        acc += i * i
    attrs = {"route": "/api/work", "method": "POST", "status_code": 200}
    _req_counter.add(1, attrs)
    with _state_lock:
        _worker_state["total_handled"] += 1
    dur_ms = (time.perf_counter() - t0) * 1000.0
    _req_duration.record(dur_ms, attrs)
    return jsonify({"ok": True, "pid": os.getpid(), "acc": acc})


@app.route("/api/error")
def error():
    t0 = time.perf_counter()
    attrs = {"route": "/api/error", "method": "GET", "status_code": 500}
    _req_counter.add(1, attrs)
    _error_counter.add(1, attrs)
    with _state_lock:
        _worker_state["total_handled"] += 1
    dur_ms = (time.perf_counter() - t0) * 1000.0
    _req_duration.record(dur_ms, attrs)
    return jsonify({"ok": False, "pid": os.getpid()}), 500


@app.route("/metrics/flush", methods=["POST"])
def flush():
    ok = _provider.force_flush(timeout_millis=5000)
    return jsonify({"flushed": ok, "pid": os.getpid()})


@app.route("/debug/stats")
def debug_stats():
    import psutil  # noqa: PLC0415

    proc = psutil.Process(os.getpid())
    return jsonify(
        {
            "pid": os.getpid(),
            "ppid": os.getppid(),
            "rss_bytes": proc.memory_info().rss,
            "num_threads": proc.num_threads(),
            "num_fds": proc.num_fds(),
            "reader_alive": bool(_reader._daemon_thread and _reader._daemon_thread.is_alive()),
            "total_handled": _worker_state["total_handled"],
        }
    )
