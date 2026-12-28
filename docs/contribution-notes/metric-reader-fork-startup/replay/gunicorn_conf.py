# Copyright The OpenTelemetry Authors
# SPDX-License-Identifier: Apache-2.0
import os

bind = os.environ.get("GUNICORN_BIND", "127.0.0.1:8000")
workers = int(os.environ.get("GUNICORN_WORKERS", "2"))
worker_class = "sync"
preload_app = True  # Critical: loads MeterProvider & starts PeriodicExportingMetricReader BEFORE forking!
timeout = 30
graceful_timeout = 10
loglevel = "warning"
accesslog = None
errorlog = "-"


def post_fork(server, worker):
    # Gunicorn worker started after fork; PeriodicExportingMetricReader must be running cleanly.
    pass


def worker_exit(server, worker):
    # Explicit graceful shutdown on worker exit / restart.
    try:
        import flask_app  # noqa: PLC0415

        flask_app._provider.shutdown(timeout_millis=5000)
    except Exception as exc:
        server.log.warning("provider shutdown error in worker %s: %s", worker.pid, exc)
