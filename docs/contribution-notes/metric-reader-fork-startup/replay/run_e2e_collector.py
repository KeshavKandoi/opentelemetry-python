# Copyright The OpenTelemetry Authors
# SPDX-License-Identifier: Apache-2.0
"""End-to-end integration test: Flask + Gunicorn (preload_app=True) + local OTel SDK + OTLP HTTP/gRPC + otelcol-contrib."""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil
import requests
from replay_paths import (
    E2E_GUNICORN,
    OTELCOL_BIN,
    OTELCOL_TMPL,
    SCRIPTS_DIR,
    build_pythonpath,
)


def wait_http(url: str, timeout_s: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            r = requests.get(url, timeout=1.0)
            if r.status_code == 200:
                return True
        except requests.RequestException:
            pass
        time.sleep(0.1)
    return False


def parse_collector_file(metrics_file: Path) -> dict:
    """Parses otelcol file exporter JSONL (OTLP ExportMetricsServiceRequest JSON)."""
    batches = 0
    metric_names = set()
    sample_attrs = {}
    timestamps = []
    temporalities = {}
    # Keyed by (service.instance.id, route, method, status_code)
    cum_req_by_inst_route: dict[tuple, int] = {}
    cum_hist_by_inst_route: dict[tuple, int] = {}
    delta_req_by_route: dict[tuple, int] = {}
    delta_hist_by_route: dict[tuple, int] = {}
    error_cum_by_inst: dict[str, int] = {}
    error_delta_total = 0
    gauge_pids = set()

    if not metrics_file.exists():
        return {"batches": 0, "metric_names": []}

    def attrs_to_dict(attrs):
        out = {}
        for a in attrs or []:
            k = a.get("key")
            v = a.get("value", {})
            if "stringValue" in v:
                out[k] = v["stringValue"]
            elif "intValue" in v:
                out[k] = int(v["intValue"])
            elif "doubleValue" in v:
                out[k] = float(v["doubleValue"])
        return out

    for line in metrics_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        doc = json.loads(line)
        batches += 1
        for rm in doc.get("resourceMetrics", []):
            res_attrs = attrs_to_dict(rm.get("resource", {}).get("attributes", []))
            inst_id = str(res_attrs.get("service.instance.id", "unknown"))
            for sm in rm.get("scopeMetrics", []):
                for m in sm.get("metrics", []):
                    name = m.get("name")
                    metric_names.add(name)
                    if "sum" in m:
                        s = m["sum"]
                        temp = s.get("aggregationTemporality")
                        temporalities[name] = temp
                        for dp in s.get("dataPoints", []):
                            da = attrs_to_dict(dp.get("attributes", []))
                            ts = dp.get("timeUnixNano")
                            if ts:
                                timestamps.append(int(ts))
                            val = int(dp.get("asInt", dp.get("asDouble", 0)))
                            route = da.get("route")
                            method = da.get("method")
                            status = da.get("status_code")
                            key = (inst_id, route, method, status)
                            sample_attrs.setdefault(name, da)
                            if name == "http.server.requests":
                                if temp == 2 or temp == "AGGREGATION_TEMPORALITY_CUMULATIVE":
                                    cum_req_by_inst_route[key] = max(cum_req_by_inst_route.get(key, 0), val)
                                else:
                                    delta_req_by_route[(route, method, status)] = (
                                        delta_req_by_route.get((route, method, status), 0) + val
                                    )
                            elif name == "http.server.errors":
                                if temp == 2 or temp == "AGGREGATION_TEMPORALITY_CUMULATIVE":
                                    error_cum_by_inst[inst_id] = max(error_cum_by_inst.get(inst_id, 0), val)
                                else:
                                    error_delta_total += val
                    elif "histogram" in m:
                        h = m["histogram"]
                        temp = h.get("aggregationTemporality")
                        temporalities[name] = temp
                        for dp in h.get("dataPoints", []):
                            da = attrs_to_dict(dp.get("attributes", []))
                            ts = dp.get("timeUnixNano")
                            if ts:
                                timestamps.append(int(ts))
                            cnt = int(dp.get("count", 0))
                            key = (inst_id, da.get("route"), da.get("method"), da.get("status_code"))
                            sample_attrs.setdefault(name, da)
                            if name == "http.server.duration":
                                if temp == 2 or temp == "AGGREGATION_TEMPORALITY_CUMULATIVE":
                                    cum_hist_by_inst_route[key] = max(cum_hist_by_inst_route.get(key, 0), cnt)
                                else:
                                    rkey = (da.get("route"), da.get("method"), da.get("status_code"))
                                    delta_hist_by_route[rkey] = delta_hist_by_route.get(rkey, 0) + cnt
                    elif "gauge" in m:
                        temporalities[name] = "GAUGE"
                        for dp in m["gauge"].get("dataPoints", []):
                            da = attrs_to_dict(dp.get("attributes", []))
                            if "worker.pid" in da:
                                gauge_pids.add(da["worker.pid"])
                            sample_attrs.setdefault(name, da)

    cum_req_totals: dict[str, int] = {}
    for (_inst, route, _m, _s), v in cum_req_by_inst_route.items():
        cum_req_totals[str(route)] = cum_req_totals.get(str(route), 0) + v
    cum_hist_totals: dict[str, int] = {}
    for (_inst, route, _m, _s), v in cum_hist_by_inst_route.items():
        cum_hist_totals[str(route)] = cum_hist_totals.get(str(route), 0) + v
    delta_req_totals: dict[str, int] = {}
    for (route, _m, _s), v in delta_req_by_route.items():
        delta_req_totals[str(route)] = delta_req_totals.get(str(route), 0) + v
    delta_hist_totals: dict[str, int] = {}
    for (route, _m, _s), v in delta_hist_by_route.items():
        delta_hist_totals[str(route)] = delta_hist_totals.get(str(route), 0) + v

    return {
        "batches": batches,
        "metric_names": sorted(metric_names),
        "temporalities": temporalities,
        "sample_attrs": sample_attrs,
        "timestamp_count": len(timestamps),
        "min_ts_ns": min(timestamps) if timestamps else None,
        "max_ts_ns": max(timestamps) if timestamps else None,
        "unique_instance_ids_cum": len({k[0] for k in cum_req_by_inst_route}),
        "cum_req_totals": cum_req_totals,
        "cum_hist_totals": cum_hist_totals,
        "cum_error_total": sum(error_cum_by_inst.values()),
        "delta_req_totals": delta_req_totals,
        "delta_hist_totals": delta_hist_totals,
        "delta_error_total": error_delta_total,
        "gauge_worker_pids": sorted(gauge_pids),
    }


def run_scenario(
    name: str,
    variant: str,
    exporter_mode: str,
    temporality: str,
    port: int,
    test_hup: bool = False,
    prefork_marker: bool = False,
) -> dict:
    tmpdir = Path(tempfile.mkdtemp(prefix=f"otel_e2e_{name}_"))
    metrics_out = tmpdir / "collector_metrics.jsonl"
    cfg_path = tmpdir / "otelcol.yaml"
    cfg_path.write_text(OTELCOL_TMPL.read_text().replace("__METRICS_OUT__", str(metrics_out)))

    col_log = open(tmpdir / "otelcol.log", "w")
    col_proc = subprocess.Popen(
        [str(OTELCOL_BIN), "--config", str(cfg_path)],
        stdout=col_log,
        stderr=subprocess.STDOUT,
    )

    gun_log_path = tmpdir / "gunicorn.log"
    gun_log = open(gun_log_path, "w")
    env = os.environ.copy()
    env.update(
        {
            "PYTHONPATH": build_pythonpath(variant),
            "OTEL_EXPORTER_MODE": exporter_mode,
            "OTEL_TEMPORALITY": temporality,
            "OTEL_EXPORT_INTERVAL_MS": "500",
            "GUNICORN_BIND": f"127.0.0.1:{port}",
            "GUNICORN_WORKERS": "2",
            "RECORD_PREFORK_MARKER": "1" if prefork_marker else "0",
            "SERVICE_NAME": f"e2e-{name}",
            "no_proxy": "localhost,127.0.0.1",
            "NO_PROXY": "localhost,127.0.0.1",
        }
    )
    if exporter_mode == "grpc":
        env["GRPC_ENABLE_FORK_SUPPORT"] = "1"
        env["GRPC_POLL_STRATEGY"] = "poll"

    gun_proc = subprocess.Popen(
        [str(E2E_GUNICORN), "-c", str(SCRIPTS_DIR / "gunicorn_conf.py"), "flask_app:app"],
        env=env,
        stdout=gun_log,
        stderr=subprocess.STDOUT,
    )

    base_url = f"http://127.0.0.1:{port}"
    try:
        ready = wait_http(f"{base_url}/health", timeout_s=12.0)
        if not ready:
            return {
                "scenario": name,
                "ready": False,
                "gunicorn_log": gun_log_path.read_text()[:2000],
                "otelcol_log": (tmpdir / "otelcol.log").read_text()[:2000],
            }

        # Check initial worker PIDs & reader_alive
        seen_pids_before = set()
        reader_alive_states = []
        for _ in range(10):
            r = requests.get(f"{base_url}/health", timeout=2.0).json()
            seen_pids_before.add(r["pid"])
            reader_alive_states.append(r["reader_alive"])

        # Send known workload: 40 GET /api/items, 20 POST /api/work, 10 GET /api/error
        sent = {"/api/items": 0, "/api/work": 0, "/api/error": 0}
        http_failures = 0
        for _ in range(20):
            r = requests.get(f"{base_url}/api/items", timeout=5.0)
            sent["/api/items"] += 1
            if r.status_code != 200:
                http_failures += 1
        for _ in range(10):
            r = requests.post(f"{base_url}/api/work", json={"units": 2}, timeout=5.0)
            sent["/api/work"] += 1
            if r.status_code != 200:
                http_failures += 1
        for _ in range(5):
            r = requests.get(f"{base_url}/api/error", timeout=5.0)
            sent["/api/error"] += 1
            if r.status_code != 500:
                http_failures += 1

        # Optional Gunicorn SIGHUP graceful worker reload mid-workload!
        seen_pids_after = set()
        if test_hup:
            time.sleep(0.8)  # Let first batch export
            gun_proc.send_signal(signal.SIGHUP)
            time.sleep(1.5)
            for _ in range(10):
                r = requests.get(f"{base_url}/health", timeout=2.0).json()
                seen_pids_after.add(r["pid"])
                reader_alive_states.append(r["reader_alive"])

        for _ in range(20):
            r = requests.get(f"{base_url}/api/items", timeout=5.0)
            sent["/api/items"] += 1
            if r.status_code != 200:
                http_failures += 1
        for _ in range(10):
            r = requests.post(f"{base_url}/api/work", json={"units": 2}, timeout=5.0)
            sent["/api/work"] += 1
            if r.status_code != 200:
                http_failures += 1
        for _ in range(5):
            r = requests.get(f"{base_url}/api/error", timeout=5.0)
            sent["/api/error"] += 1
            if r.status_code != 500:
                http_failures += 1

        # Wait for periodic reader export + graceful shutdown
        time.sleep(1.5)
        gun_proc.send_signal(signal.SIGTERM)
        try:
            gun_rc = gun_proc.wait(timeout=10.0)
        except subprocess.TimeoutExpired:
            gun_proc.kill()
            gun_rc = gun_proc.wait()

        # Check for zombies belonging to gunicorn
        zombies = []
        for p in psutil.process_iter(["pid", "ppid", "status", "name"]):
            try:
                if p.info["ppid"] == gun_proc.pid and p.info["status"] == psutil.STATUS_ZOMBIE:
                    zombies.append(p.info["pid"])
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

        # Wait for collector batch processor to flush to file
        time.sleep(1.2)
        col_proc.send_signal(signal.SIGTERM)
        col_proc.wait(timeout=5.0)

        parsed = parse_collector_file(metrics_out)
        req_totals = parsed["cum_req_totals"] if temporality == "cumulative" else parsed["delta_req_totals"]
        hist_totals = parsed["cum_hist_totals"] if temporality == "cumulative" else parsed["delta_hist_totals"]
        err_total = parsed["cum_error_total"] if temporality == "cumulative" else parsed["delta_error_total"]
        exact_match = (
            req_totals.get("/api/items") == sent["/api/items"]
            and req_totals.get("/api/work") == sent["/api/work"]
            and req_totals.get("/api/error") == sent["/api/error"]
            and hist_totals.get("/api/items") == sent["/api/items"]
            and hist_totals.get("/api/work") == sent["/api/work"]
            and hist_totals.get("/api/error") == sent["/api/error"]
            and err_total == sent["/api/error"]
        )

        gun_log_text = gun_log_path.read_text(encoding="utf-8", errors="replace")
        col_log_text = (tmpdir / "otelcol.log").read_text(encoding="utf-8", errors="replace")

        return {
            "scenario": name,
            "variant": variant,
            "exporter_mode": exporter_mode,
            "temporality": temporality,
            "prefork_marker": prefork_marker,
            "test_hup": test_hup,
            "ready": True,
            "gunicorn_exitcode": gun_rc,
            "http_failures": http_failures,
            "all_readers_alive": all(reader_alive_states),
            "pids_before": sorted(seen_pids_before),
            "pids_after_hup": sorted(seen_pids_after),
            "zombies": zombies,
            "sent": sent,
            "received_req_totals": req_totals,
            "received_hist_totals": hist_totals,
            "received_error_total": err_total,
            "exact_match": exact_match,
            "collector": parsed,
            "gunicorn_log_errors": [
                line
                for line in gun_log_text.splitlines()
                if any(k in line for k in ("ERROR", "Exception", "Traceback", "WARNING"))
            ][:20],
            "otelcol_log_tail": col_log_text.splitlines()[-10:],
        }
    finally:
        for p in (gun_proc, col_proc):
            if p.poll() is None:
                p.kill()
                p.wait()
        gun_log.close()
        col_log.close()
        shutil.rmtree(tmpdir, ignore_errors=True)


def main() -> None:
    scenarios = [
        ("patched_http_cumulative", "patched", "http", "cumulative", 8101, False, False),
        ("patched_http_delta", "patched", "http", "delta", 8102, False, False),
        ("patched_http_cum_hup", "patched", "http", "cumulative", 8103, True, False),
        ("patched_grpc_cumulative", "patched", "grpc", "cumulative", 8104, False, False),
        ("baseline_http_cumulative", "baseline", "http", "cumulative", 8105, False, False),
        ("patched_http_delta_prefork_6061", "patched", "http", "delta", 8106, False, True),
        ("baseline_http_delta_prefork_6061", "baseline", "http", "delta", 8107, False, True),
    ]
    out = []
    for args in scenarios:
        print(f"Running E2E scenario: {args[0]} ...", file=sys.stderr, flush=True)
        res = run_scenario(*args)
        out.append(res)
        print(
            f"  done: exact_match={res.get('exact_match')} req={res.get('received_req_totals')} errs={res.get('gunicorn_log_errors', [])[:2]}",
            file=sys.stderr,
            flush=True,
        )
    print(
        json.dumps(
            {
                "otelcol_version": subprocess.check_output([OTELCOL_BIN, "--version"], text=True).strip(),
                "scenarios": out,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
