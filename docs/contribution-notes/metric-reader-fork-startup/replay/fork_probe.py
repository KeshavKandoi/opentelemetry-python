# Copyright The OpenTelemetry Authors
# SPDX-License-Identifier: Apache-2.0
import json
import os
import threading
import time

from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics._internal.measurement_consumer import SynchronousMeasurementConsumer
from opentelemetry.sdk.metrics.export import MetricExporter, MetricExportResult, PeriodicExportingMetricReader


class E(MetricExporter):
    def export(self, m, timeout_millis=10000, **kw):
        return MetricExportResult.SUCCESS

    def shutdown(self, timeout_millis=30000, **kw):
        pass

    def force_flush(self, timeout_millis=10000):
        return True


orig_reinit = SynchronousMeasurementConsumer._at_fork_reinit
parent_pid = os.getpid()
reinit_started = []


def slow_reinit(self):
    if os.getpid() != parent_pid:
        reinit_started.append(time.monotonic())
        time.sleep(0.15)
    return orig_reinit(self)


# Patch BEFORE MeterProvider so WeakMethod binds to slow_reinit!
SynchronousMeasurementConsumer._at_fork_reinit = slow_reinit

iters = 5
results = []
for _ in range(iters):
    r = PeriodicExportingMetricReader(E(), export_interval_millis=5, export_timeout_millis=500)
    p = MeterProvider(metric_readers=[r], shutdown_on_exit=False)
    p.get_meter("t").create_counter("c").add(1)
    c = p._measurement_consumer
    inherited = c._lock
    parent_inst = p._sdk_config.resource.attributes.get("service.instance.id")
    orig_collect = r._collect
    hits = []

    def tracked(mr, timeout_millis=10000):
        if os.getpid() != parent_pid:
            hits.append(
                {
                    "lock_is_inherited": c._lock is inherited,
                    "stale_instance_id": p._sdk_config.resource.attributes.get("service.instance.id") == parent_inst,
                }
            )
        return orig_collect(mr, timeout_millis=timeout_millis)

    r._collect = tracked
    hold, rel = threading.Event(), threading.Event()

    def locker():
        with inherited:
            hold.set()
            rel.wait()

    lt = threading.Thread(target=locker)
    lt.start()
    assert hold.wait(2.0)

    r_fd, w_fd = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(r_fd)
        # Note: if ticker fired during slow_reinit (150ms), it acquired `inherited` and is PERMANENTLY DEADLOCKED!
        time.sleep(0.03)
        sh_t = threading.Thread(target=p.shutdown, kwargs={"timeout_millis": 300}, daemon=True)
        sh_t.start()
        sh_t.join(timeout=0.5)
        os.write(
            w_fd,
            json.dumps(
                {
                    "deadlocked": sh_t.is_alive(),
                    "saw_inherited_lock": any(h["lock_is_inherited"] for h in hits),
                    "saw_stale_instance_id": any(h["stale_instance_id"] for h in hits),
                    "reinit_ran_in_child": len(reinit_started) > 0,
                    "hits": len(hits),
                }
            ).encode(),
        )
        os.close(w_fd)
        os._exit(0)
    os.close(w_fd)
    rel.set()
    lt.join(2.0)
    raw = os.read(r_fd, 4096)
    os.close(r_fd)
    os.waitpid(pid, 0)
    p.shutdown()
    results.append(json.loads(raw.decode()))

print(
    json.dumps(
        {
            "iters": iters,
            "reinit_ran": sum(1 for x in results if x["reinit_ran_in_child"]),
            "deadlocks": sum(1 for x in results if x["deadlocked"]),
            "saw_inherited_lock": sum(1 for x in results if x["saw_inherited_lock"]),
            "saw_stale_instance_id": sum(1 for x in results if x["saw_stale_instance_id"]),
            "results": results,
        },
        indent=2,
    )
)
