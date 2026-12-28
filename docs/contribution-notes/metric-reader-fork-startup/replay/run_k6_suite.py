# Copyright The OpenTelemetry Authors
# SPDX-License-Identifier: Apache-2.0
"""Reproducible k6 load test runner comparing baseline and patched SDK with Gunicorn + OTel Collector."""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import psutil
from replay_paths import (
    E2E_GUNICORN,
    OTELCOL_BIN,
    OTELCOL_TMPL,
    SCRIPTS_DIR,
    build_pythonpath,
)

K6_SCRIPT = SCRIPTS_DIR / "load_test.js"


def wait_port(url: str, timeout_s: float = 10.0) -> bool:
    import requests  # noqa: PLC0415

    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            if requests.get(url, timeout=1.0).status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(0.1)
    return False


def count_collector_requests(metrics_file: Path) -> dict:
    if not metrics_file.exists():
        return {"batches": 0, "total_metric_requests": 0, "unique_instances": 0}
    batches = 0
    cum_by_inst: dict[tuple, int] = {}

    def attrs_to_dict(attrs):
        out = {}
        for a in attrs or []:
            k = a.get("key")
            v = a.get("value", {})
            out[k] = v.get("stringValue", v.get("intValue", v.get("doubleValue")))
        return out

    for line in metrics_file.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        batches += 1
        doc = json.loads(line)
        for rm in doc.get("resourceMetrics", []):
            inst = str(attrs_to_dict(rm.get("resource", {}).get("attributes", [])).get("service.instance.id", ""))
            for sm in rm.get("scopeMetrics", []):
                for m in sm.get("metrics", []):
                    if m.get("name") == "http.server.requests" and "sum" in m:
                        for dp in m["sum"].get("dataPoints", []):
                            da = attrs_to_dict(dp.get("attributes", []))
                            key = (inst, str(da.get("route")), str(da.get("method")), str(da.get("status_code")))
                            val = int(dp.get("asInt", dp.get("asDouble", 0)))
                            cum_by_inst[key] = max(cum_by_inst.get(key, 0), val)
    return {
        "batches": batches,
        "total_metric_requests": sum(cum_by_inst.values()),
        "unique_instances": len({k[0] for k in cum_by_inst}),
    }


def sample_tree_resources(root_pid: int, stop_event: threading.Event, samples: list[dict]) -> None:
    while not stop_event.is_set():
        try:
            parent = psutil.Process(root_pid)
            children = parent.children(recursive=True)

            p_rss = parent.memory_info().rss
            c_rss = 0
            p_cpu = sum(parent.cpu_times()[:2])
            c_cpu = 0.0
            threads = parent.num_threads()
            fds = parent.num_fds()
            for ch in children:
                try:
                    c_rss += ch.memory_info().rss
                    c_cpu += sum(ch.cpu_times()[:2])
                    threads += ch.num_threads()
                    fds += ch.num_fds()
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            samples.append(
                {
                    "t": time.monotonic(),
                    "parent_rss": p_rss,
                    "children_rss": c_rss,
                    "total_rss": p_rss + c_rss,
                    "parent_cpu_s": p_cpu,
                    "children_cpu_s": c_cpu,
                    "total_cpu_s": p_cpu + c_cpu,
                    "threads": threads,
                    "fds": fds,
                    "num_children": len(children),
                }
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            break
        time.sleep(0.25)


def run_one(variant: str, mode: str, port: int) -> dict:
    tmpdir = Path(tempfile.mkdtemp(prefix=f"otel_k6_{variant}_{mode}_"))
    metrics_out = tmpdir / "metrics.jsonl"
    cfg_path = tmpdir / "otelcol.yaml"
    cfg_path.write_text(OTELCOL_TMPL.read_text().replace("__METRICS_OUT__", str(metrics_out)))
    summary_path = tmpdir / "k6_summary.json"

    col_log = open(tmpdir / "otelcol.log", "w")
    col_proc = subprocess.Popen([str(OTELCOL_BIN), "--config", str(cfg_path)], stdout=col_log, stderr=subprocess.STDOUT)

    gun_log = open(tmpdir / "gunicorn.log", "w")
    env = os.environ.copy()
    env.update(
        {
            "PYTHONPATH": build_pythonpath(variant),
            "OTEL_EXPORTER_MODE": "http",
            "OTEL_TEMPORALITY": "cumulative",
            "OTEL_EXPORT_INTERVAL_MS": "1000",
            "GUNICORN_BIND": f"127.0.0.1:{port}",
            "GUNICORN_WORKERS": "4",
            "SERVICE_NAME": f"k6-{variant}-{mode}",
            "no_proxy": "localhost,127.0.0.1",
            "NO_PROXY": "localhost,127.0.0.1",
        }
    )
    gun_proc = subprocess.Popen(
        [str(E2E_GUNICORN), "-c", str(SCRIPTS_DIR / "gunicorn_conf.py"), "flask_app:app"],
        env=env,
        stdout=gun_log,
        stderr=subprocess.STDOUT,
    )

    try:
        base_url = f"http://127.0.0.1:{port}"
        if not wait_port(f"{base_url}/health", timeout_s=12.0):
            return {"variant": variant, "mode": mode, "error": "gunicorn_not_ready"}

        # Idle baseline snapshot
        time.sleep(0.5)
        idle_samples: list[dict] = []
        stop_idle = threading.Event()
        st_idle = threading.Thread(target=sample_tree_resources, args=(gun_proc.pid, stop_idle, idle_samples))
        st_idle.start()
        time.sleep(0.6)
        stop_idle.set()
        st_idle.join()
        idle_rss_mb = idle_samples[0]["total_rss"] / (1024 * 1024) if idle_samples else 0.0
        idle_parent_rss_mb = idle_samples[0]["parent_rss"] / (1024 * 1024) if idle_samples else 0.0
        idle_child_rss_mb = idle_samples[0]["children_rss"] / (1024 * 1024) if idle_samples else 0.0
        cpu_start = idle_samples[-1]["total_cpu_s"] if idle_samples else 0.0

        # Active sampling during k6
        samples: list[dict] = []
        stop_samp = threading.Event()
        sampler = threading.Thread(target=sample_tree_resources, args=(gun_proc.pid, stop_samp, samples))
        sampler.start()

        # Optional mid-traffic SIGHUP restart!
        hup_timer = None
        if mode == "restart":

            def send_hup():
                if gun_proc.poll() is None:
                    gun_proc.send_signal(signal.SIGHUP)

            hup_timer = threading.Timer(5.0, send_hup)
            hup_timer.start()

        t_start = time.monotonic()
        k6_res = subprocess.run(
            [
                "k6",
                "run",
                "--quiet",
                "--summary-export",
                str(summary_path),
                "-e",
                f"BASE_URL={base_url}",
                "-e",
                f"MODE={mode}",
                str(K6_SCRIPT),
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=120,
        )
        duration_s = time.monotonic() - t_start
        if hup_timer:
            hup_timer.cancel()

        stop_samp.set()
        sampler.join()

        # Wait for final export + graceful shutdown
        time.sleep(1.2)
        sh_t0 = time.monotonic()
        gun_proc.send_signal(signal.SIGTERM)
        try:
            gun_rc = gun_proc.wait(timeout=10.0)
        except subprocess.TimeoutExpired:
            gun_proc.kill()
            gun_rc = gun_proc.wait()
        shutdown_ms = (time.monotonic() - sh_t0) * 1000.0

        # Check zombies
        zombies = 0
        for p in psutil.process_iter(["ppid", "status"]):
            try:
                if p.info["ppid"] == gun_proc.pid and p.info["status"] == psutil.STATUS_ZOMBIE:
                    zombies += 1
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

        time.sleep(1.0)
        col_proc.send_signal(signal.SIGTERM)
        col_proc.wait(timeout=5.0)

        k6_summary = json.loads(summary_path.read_text()) if summary_path.exists() else {}
        metrics = k6_summary.get("metrics", {})
        http_reqs = metrics.get("http_reqs", {})
        http_failed = metrics.get("http_req_failed", {})
        http_dur = metrics.get("http_req_duration", {})

        rss_vals_mb = [s["total_rss"] / (1024 * 1024) for s in samples]
        cpu_end = samples[-1]["total_cpu_s"] if samples else cpu_start
        cpu_used_s = max(0.0, cpu_end - cpu_start)
        total_reqs = int(http_reqs.get("count", 0))
        fail_rate = float(http_failed.get("value", 0.0))
        failed_reqs = int(http_failed.get("passes", 0))

        # Memory growth slope (MB/s) during sustained load
        mem_growth_mb = (rss_vals_mb[-1] - rss_vals_mb[0]) if len(rss_vals_mb) >= 2 else 0.0
        col_stats = count_collector_requests(metrics_out)

        return {
            "variant": variant,
            "mode": mode,
            "duration_s": round(duration_s, 3),
            "k6_exitcode": k6_res.returncode,
            "total_requests": total_reqs,
            "rps": round(float(http_reqs.get("rate", 0.0)), 2),
            "failed_requests": failed_reqs,
            "successful_requests": total_reqs - failed_reqs,
            "http_failure_rate": round(fail_rate, 6),
            "latency_ms": {
                "min": round(float(http_dur.get("min", 0.0)), 3),
                "mean": round(float(http_dur.get("avg", 0.0)), 3),
                "p50": round(float(http_dur.get("med", 0.0)), 3),
                "p90": round(float(http_dur.get("p(90)", 0.0)), 3),
                "p95": round(float(http_dur.get("p(95)", 0.0)), 3),
                "p99": round(float(http_dur.get("p(99)", 0.0)), 3),
                "p99.5": round(float(http_dur.get("p(99.5)", 0.0)), 3),
                "max": round(float(http_dur.get("max", 0.0)), 3),
                "count": int(http_dur.get("count", 0)),
            },
            "resources": {
                "idle_total_rss_mb": round(idle_rss_mb, 2),
                "idle_parent_rss_mb": round(idle_parent_rss_mb, 2),
                "idle_children_rss_mb": round(idle_child_rss_mb, 2),
                "avg_rss_mb": round(sum(rss_vals_mb) / len(rss_vals_mb), 2) if rss_vals_mb else 0.0,
                "peak_rss_mb": round(max(rss_vals_mb), 2) if rss_vals_mb else 0.0,
                "mem_growth_mb": round(mem_growth_mb, 2),
                "avg_parent_rss_mb": round(sum(s["parent_rss"] for s in samples) / len(samples) / (1024 * 1024), 2)
                if samples
                else 0.0,
                "avg_children_rss_mb": round(sum(s["children_rss"] for s in samples) / len(samples) / (1024 * 1024), 2)
                if samples
                else 0.0,
                "cpu_seconds": round(cpu_used_s, 3),
                "peak_threads": max((s["threads"] for s in samples), default=0),
                "peak_fds": max((s["fds"] for s in samples), default=0),
                "min_fds": min((s["fds"] for s in samples), default=0),
                "sample_count": len(samples),
            },
            "shutdown_ms": round(shutdown_ms, 2),
            "gunicorn_exitcode": gun_rc,
            "zombies": zombies,
            "collector": col_stats,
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
    modes = sys.argv[1:] if len(sys.argv) > 1 else ["smoke", "normal", "increasing", "stress", "sustained", "restart"]
    variants = ["baseline", "patched"]
    results = []
    port = 8201
    for mode in modes:
        for variant in variants:
            print(f"k6 running: mode={mode} variant={variant} port={port}", file=sys.stderr, flush=True)
            res = run_one(variant, mode, port)
            results.append(res)
            port += 1
            print(
                f"  rps={res.get('rps')} reqs={res.get('total_requests')} fail={res.get('http_failure_rate')} "
                f"p50={res.get('latency_ms', {}).get('p50')} p99={res.get('latency_ms', {}).get('p99')} "
                f"col={res.get('collector', {}).get('total_metric_requests')}",
                file=sys.stderr,
                flush=True,
            )
    print(
        json.dumps(
            {"k6_version": subprocess.check_output(["k6", "version"], text=True).strip(), "results": results}, indent=2
        )
    )


if __name__ == "__main__":
    main()
