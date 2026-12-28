# Copyright The OpenTelemetry Authors
# SPDX-License-Identifier: Apache-2.0
import json
import os
import shutil
import sys
import tempfile

from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import MetricExporter, MetricExportResult, PeriodicExportingMetricReader


class MemExp(MetricExporter):
    def __init__(self, out_path=None):
        super().__init__()
        self.out_path = out_path
        self.calls = 0

    def export(self, metrics_data, timeout_millis=10_000, **kwargs):
        self.calls += 1
        if self.out_path:
            vals = []
            for rm in metrics_data.resource_metrics:
                for sm in rm.scope_metrics:
                    for m in sm.metrics:
                        for dp in m.data.data_points:
                            vals.append({"name": m.name, "value": getattr(dp, "value", None), "pid": os.getpid()})
            with open(self.out_path, "a") as fh:
                fh.write(json.dumps(vals) + "\n")
        return MetricExportResult.SUCCESS

    def shutdown(self, timeout_millis=30_000, **kwargs):
        pass

    def force_flush(self, timeout_millis=10_000):
        return True


def test_atexit_clean():
    tmpdir = tempfile.mkdtemp()
    out = os.path.join(tmpdir, "atexit.jsonl")
    exp = MemExp(out)
    reader = PeriodicExportingMetricReader(exp, export_interval_millis=60_000)
    provider = MeterProvider(metric_readers=[reader], shutdown_on_exit=True)
    c = provider.get_meter("a").create_counter("atexit_c")
    pid = os.fork()
    if pid == 0:
        c.add(42)
        sys.exit(0)
    _, st = os.waitpid(pid, 0)
    ec = os.waitstatus_to_exitcode(st)
    provider.shutdown()
    lines = [json.loads(batch) for batch in open(out).read().splitlines()] if os.path.exists(out) else []
    child_vals = [x["value"] for batch in lines for x in batch if x["pid"] == pid and x["name"] == "atexit_c"]
    shutil.rmtree(tmpdir, ignore_errors=True)
    return {"exitcode": ec, "child_vals": child_vals, "passed": ec == 0 and child_vals == [42]}


if __name__ == "__main__":
    result = test_atexit_clean()
    print(json.dumps(result))
    sys.exit(0 if result["passed"] else 1)
