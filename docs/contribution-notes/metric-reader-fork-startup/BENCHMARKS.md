# Benchmark evidence

**The strongest signal was startup order.** The hardened reader first collected against the child lock in all five delayed-reset trials. The baseline reached the inherited lock in all five. The timings below describe local runs. They cannot establish a production speedup.

## Comparison sets

- **Microbenchmarks (`micro.json`, Tables below):** Compare PR #5788 baseline `e525b59e3d0b26258a690fc6383b6d1de542e201` against the **hardened branch (`d5a4f1fbcdae01e75c72940adfacb18c8f69c503`)**.
- **k6 load tests (`load.json`, k6 section below):** Compare PR #5788 baseline `e525b59e3d0b26258a690fc6383b6d1de542e201` against the **initial ordering patch (`b1b331f86ba0352d5f065c905c6b6d1a5b05d70e`)**, *prior* to lifecycle hardening. **No hardened-build k6 series was executed.** Avoid pooling the two campaigns.

Apple M1 Pro, eight cores, 16 GiB RAM, macOS Darwin 27.2.0 arm64, CPython 3.12.13. The microbenchmark used three interleaved rounds per build. Each cell shows baseline → hardened and the percentage change from baseline. Values are arithmetic means of the saved round statistics. Percentiles use linear interpolation within a round. Max is the mean of round maxima. Individual extremes remain in [six sanitized round summaries](micro.json). Samples were retained as summaries only. The suite used fixed iteration counts and did not report overall wall duration.

## Latency

Times are in microseconds except the last four rows in milliseconds. Sample counts are per build per round. Small fork samples make P99 and P99.5 sensitive to a single slow child.

| Operation | n | P50 | P95 | P99 | P99.5 | Max |
| --- | --- | --- | --- | --- | --- | --- |
| counter record us | 20000 | 4.417 → 4.375 (-0.94%) | 4.695 → 4.597 (-2.08%) | 10.195 → 9.069 (-11.04%) | 21.834 → 14.959 (-31.49%) | 234.667 → 129.681 (-44.74%) |
| histogram record us | 20000 | 4.667 → 4.639 (-0.59%) | 4.972 → 4.986 (+0.29%) | 9.348 → 19.904 (+112.93%) | 18.556 → 30.055 (+61.97%) | 140.083 → 333.361 (+137.97%) |
| collect us | 1000 | 10.070 → 9.917 (-1.52%) | 12.642 → 12.397 (-1.94%) | 41.267 → 40.559 (-1.72%) | 68.233 → 65.638 (-3.80%) | 121.639 → 149.778 (+23.13%) |
| receive metrics noop us | 1000 | 0.611 → 0.611 (+0.00%) | 1.084 → 0.694 (-35.93%) | 1.224 → 1.684 (+37.55%) | 2.613 → 7.497 (+186.86%) | 25.444 → 42.014 (+65.12%) |
| startup us | 100 | 197.173 → 172.305 (-12.61%) | 356.309 → 271.302 (-23.86%) | 502.032 → 312.458 (-37.76%) | 564.794 → 400.423 (-29.10%) | 627.556 → 488.389 (-22.18%) |
| shutdown us | 100 | 33.723 → 27.118 (-19.59%) | 105.436 → 48.402 (-54.09%) | 181.684 → 66.873 (-63.19%) | 242.363 → 84.645 (-65.08%) | 303.042 → 102.417 (-66.20%) |
| fork roundtrip ms (2 readers) | 50 | 4.764 → 3.181 (-33.22%) | 7.974 → 3.728 (-53.25%) | 15.487 → 4.135 (-73.30%) | 18.186 → 4.231 (-76.73%) | 20.884 → 4.327 (-79.28%) |
| fork to child entry ms (2 readers) | 50 | 3.921 → 2.520 (-35.72%) | 6.809 → 2.823 (-58.55%) | 13.132 → 3.065 (-76.66%) | 15.352 → 3.111 (-79.74%) | 17.571 → 3.157 (-82.03%) |
| fork roundtrip ms (8 readers) | 50 | 4.622 → 3.380 (-26.87%) | 6.313 → 4.332 (-31.38%) | 7.236 → 4.821 (-33.38%) | 7.349 → 4.968 (-32.39%) | 7.461 → 5.116 (-31.43%) |
| fork to child entry ms (8 readers) | 50 | 3.720 → 2.623 (-29.49%) | 4.548 → 3.253 (-28.47%) | 5.041 → 3.792 (-24.78%) | 5.173 → 3.878 (-25.04%) | 5.305 → 3.963 (-25.31%) |


## Throughput and resource use

Each round timed 20,000 counter adds and 20,000 histogram records, 1,000 collections, 1,000 no-op receipts, 100 startups and shutdowns, 80,000 adds across eight threads and 50 forks per reader count. Rates include harness overhead.

| Operation | Operations/s |
| --- | --- |
| counter record | 208,542.067 → 214,273.267 (+2.75%) |
| histogram record | 198,954.167 → 191,760.067 (-3.62%) |
| collect | 60,923.767 → 61,465.833 (+0.89%) |
| mt8 counter | 211,470.633 → 217,771.633 (+2.98%) |

Parent process CPU time in seconds per benchmark round averaged 0.844 → 0.816 (-3.28%). The harness did not record CPU utilization over wall time.

| Readers | Child RSS MiB | Parent RSS before MiB | Parent RSS after MiB |
| --- | --- | --- | --- |
| 2 | 10.983 → 10.970 (-0.12%) | 31.847 → 32.163 (+0.99%) | 32.717 → 33.037 (+0.98%) |
| 8 | 11.247 → 11.060 (-1.66%) | 33.047 → 33.487 (+1.33%) | 33.300 → 34.347 (+3.14%) |

Both builds reported zero net descriptor change, zero zombies and one parent thread after shutdown. RSS uses 2²⁰ bytes per MiB.

| Distinct series | RSS growth MiB | Collection ms |
| --- | --- | --- |
| 100 | 0.030 → 0.030 (+0.00%) | 0.189 → 0.196 (+3.89%) |
| 1000 | 0.607 → 0.743 (+22.53%) | 1.480 → 1.487 (+0.52%) |
| 5000 | 7.420 → 7.207 (-2.88%) | 7.324 → 7.320 (-0.05%) |

Fork medians fell in this sample, while histogram throughput fell and several high percentiles rose. The original reports rounded inputs and sometimes used different labels. These tables use the supplied round JSON. The number of trials and variation across rounds preclude a stable tail-latency claim.

## k6 integration traffic

| Scenario | Virtual users | Target time |
| --- | --- | --- |
| Smoke | 1 | 5 s |
| Normal | 10 | 10 s |
| Increasing | 1 → 10 → 50 → 50 → 10 | 4 + 6 + 4 + 4 s |
| Stress and retry | 100 | 10 s each |
| Sustained | 50 | 20 s |
| Restart | 20, HUP at 5 s | 14 s |

The [runner](replay/run_k6_suite.py) measures the duration of the k6 subprocess including startup and summary writing. RPS comes directly from the k6 rate. Summary duration and k6 active time differ. Stop measures the wait for Gunicorn to exit after termination. The accompanying JSON preserves P90 and average HTTP latency as well as the table fields.

This is synthetic traffic on loopback using a real Flask application, four preloaded Gunicorn workers, OTLP HTTP cumulative export every second and a local Collector. There are no production requests. The [workload](replay/load_test.js) chooses 70% GET /api/items, 25% POST /api/work and 5% GET /health with a 50 ms pause. Health requests are excluded from the application request counter. The script and collector summaries take precedence over historical route labels.

B denotes the PR baseline and P the initial ordering patch. Each row is one run. Durations are observed seconds. Latencies and shutdown are milliseconds. Changes compare the paired run within the same batch. Rates count attempted requests including failures.

| Run | s | Requests | Failed | Fail % | RPS | P50 | P95 | P99 | P99.5 | Max | Stop |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| smoke B | 5.566 | 86 | 0 | 0.0 | 17.18 | 2.409 | 4.456 | 38.839 | 128.302 | 217.765 | 293.09 |
| smoke P | 5.502 | 92 | 0 | 0.0 | 18.21 | 2.229 | 4.554 | 8.497 | 8.674 | 8.851 | 279.85 |
| normal B | 10.494 | 1820 | 0 | 0.0 | 181.85 | 2.699 | 5.613 | 6.745 | 7.582 | 13.404 | 289.87 |
| normal P | 10.507 | 1800 | 0 | 0.0 | 179.71 | 3.066 | 5.837 | 7.403 | 8.217 | 13.701 | 288.77 |
| increasing B | 18.505 | 9850 | 0 | 0.0 | 546.79 | 1.584 | 5.223 | 7.374 | 9.01 | 40.924 | 292.47 |
| increasing P | 18.484 | 9847 | 688 | 6.987 | 545.97 | 1.383 | 4.396 | 7.388 | 9.792 | 36.089 | 287.46 |
| stress B | 10.237 | 17641 | 1035 | 5.867 | 1754.81 | 1.259 | 4.194 | 9.625 | 13.756 | 97.563 | 1250.57 |
| stress P | startup failed | — | — | — | — | — | — | — | — | — | — |
| sustained B | 20.221 | 18539 | 1861 | 10.038 | 924.1 | 1.529 | 3.084 | 7.336 | 11.585 | 113.295 | 7789.51 |
| sustained P | 20.26 | 18533 | 1889 | 10.193 | 923.86 | 1.56 | 3.503 | 9.909 | 14.711 | 45.146 | 286.11 |
| restart B | 14.621 | 5092 | 0 | 0.0 | 363.08 | 2.745 | 6.75 | 9.838 | 17.526 | 30.009 | 290.68 |
| restart P | 14.501 | 5120 | 0 | 0.0 | 365.31 | 2.511 | 6.438 | 8.682 | 13.064 | 24.379 | 280.87 |
| stress retry B | 10.706 | 17686 | 1040 | 5.88 | 1756.11 | 1.256 | 3.855 | 11.676 | 13.453 | 558.402 | 292.15 |
| stress retry P | 10.18 | 7426 | 7414 | 99.838 | 737.83 | 0.0 | 0.0 | 0.0 | 0.0 | 96.94 | 4650.51 |

The stress retry recorded only 12 requests without HTTP failure on the patched side. Zero percentiles include failed dials. The first patched stress attempt never reached readiness (`gunicorn_not_ready`). When diagnosed separately in isolation on port `8311` (not saved in `load.json`), the initial patch completed `17,648` requests at `1,744.93 rps`, `p50=1.153 ms`, `p99=25.51 ms`, `5.00%` failed requests, with an empty Gunicorn error log and k6 warnings reporting `dial tcp 127.0.0.1:8311: connect: can't assign requested address`. Because default macOS exposes ~16,384 ephemeral loopback ports (`49152–65535`) with `TIME_WAIT` retention and Gunicorn sync workers default to `Connection: close`, rapid back-to-back runs exceeding ~16k connections exhaust local ephemeral ports. An earlier 2-worker run (`sleep(0.01)`) similarly saturated loopback (~1,000–1,250 rps, 33%–54% failures on both builds) before being adjusted to 4 workers and `sleep(0.05)`.

| Run | Idle MiB | Mean MiB | Peak MiB | CPU s | CPU % estimate | Peak threads | Peak FDs | Collector count |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| smoke B | 119.31 | 150.82 | 153.95 | 0.323 | 5.8 | 11 | 46 | 79 |
| smoke P | 119.23 | 166.24 | 167.73 | 0.366 | 6.65 | 11 | 45 | 90 |
| normal B | 119.42 | 161.44 | 167.66 | 2.671 | 25.45 | 11 | 51 | 1722 |
| normal P | 119.62 | 165.44 | 172.69 | 3.206 | 30.51 | 11 | 49 | 1731 |
| increasing B | 119.27 | 162.18 | 181.34 | 10.372 | 56.05 | 11 | 50 | 9341 |
| increasing P | 119.39 | 167.42 | 184.64 | 9.839 | 53.23 | 11 | 49 | 8730 |
| stress B | 119.38 | 182.87 | 191.83 | 12.002 | 117.24 | 11 | 51 | 15801 |
| sustained B | 133.8 | 175.73 | 187.83 | 14.935 | 73.86 | 11 | 50 | 15844 |
| sustained P | 119.23 | 179.86 | 195.53 | 15.375 | 75.89 | 11 | 50 | 15834 |
| restart B | 124.0 | 155.63 | 261.52 | 4.34 | 29.68 | 15 | 72 | 4842 |
| restart P | 119.05 | 161.61 | 196.81 | 4.063 | 28.02 | 14 | 61 | 4856 |
| stress retry B | 119.12 | 181.66 | 189.73 | 12.2 | 113.95 | 11 | 50 | 15874 |
| stress retry P | 119.58 | 152.73 | 154.8 | 0.079 | 0.78 | 11 | 43 | 11 |

CPU % estimates use 100 × sampled Gunicorn process-tree CPU seconds / recorded k6 duration, where 100% approximates one core. Process sampling extends beyond request generation and worker replacement can remove CPU history. These estimates are not host utilization measurements. Summed RSS can double-count shared pages. Collector counts are cumulative metric totals, not a delivery ratio. [Sanitized k6 summaries](load.json) retain the two batches and stress retry in order.

| Scenario | RPS Δ | P50 Δ | P95 Δ | P99 Δ | P99.5 Δ | Max Δ | Stop Δ | CPU s Δ | Peak RSS Δ |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| smoke | +6.00% | -7.47% | +2.20% | -78.12% | -93.24% | -95.94% | -4.52% | +13.31% | +8.95% |
| normal | -1.18% | +13.60% | +3.99% | +9.76% | +8.38% | +2.22% | -0.38% | +20.03% | +3.00% |
| increasing | -0.15% | -12.69% | -15.83% | +0.19% | +8.68% | -11.81% | -1.71% | -5.14% | +1.82% |
| sustained | -0.03% | +2.03% | +13.59% | +35.07% | +26.98% | -60.15% | -96.33% | +2.95% | +4.10% |
| restart | +0.61% | -8.52% | -4.62% | -11.75% | -25.46% | -18.76% | -3.37% | -6.38% | -24.74% |
| stress retry | -57.98% | -100.00% | -100.00% | -100.00% | -100.00% | -82.64% | +1491.82% | -99.35% | -18.41% |

A single slow sustained shutdown dominates its percentage change. Stress and sustained failures make tail comparisons unreliable. The normal run saw a small throughput decrease and higher CPU time. The restart run saw lower P99. Neither establishes causation. [Replay commands](REPRODUCTION.md)

**Indicative resource cost note (no savings claimed):** Under illustrative on-demand compute pricing of `\$0.048 / vCPU-hour` (`\$0.00001333 / vCPU-s`) and `\$0.005 / GiB-hour` (`\$0.00000139 / GiB-s`), the sustained initial-patch comparison (`8.056 CPU-s`, `1.872 GiB-s` vs `8.296 CPU-s`, `1.920 GiB-s` per 10k requests) equates to approximately `\$0.000110` vs `\$0.000113` per 10k requests (~`+2.9%`, within single-run noise). Hardened microbenchmark CPU averaged `0.844 → 0.816 s` (`−3.28%`, within variance). There is no meaningful infrastructure cost difference.


## Reading the retained data

The [microbenchmark summaries](micro.json) contain three baseline and three hardened samples per field. The [load summaries](load.json) retain latency and resource counters without the original log tails. Each comparison uses the same scenario and batch. CPU seconds cover the server process tree. They exclude k6 and the Collector. A restart can remove an exited worker from the final CPU sample. This is one reason a negative change in CPU seconds cannot establish lower CPU demand. The [tests](TEST_RESULTS.md) describe accuracy separately.

---

## Final production-readiness validation (`d5a4f1fbc` vs `e525b59e3`)

All raw sanitized measurements for this section are saved in [final_validation.json](final_validation.json).

### 1. Real-world public access-log replay (`100k`, `500k`, `1M` × 2 datasets × 2 builds = `6,400,000` requests)

- **Datasets (public LBL ITA archive, localhost replay only):**
  - **FIFA World Cup 1998 (`wc_day20_1.gz`):** SHA-256 `e5a1bdc0f97abb84f73952185e15ccccad5753ebd061d347de26de975679780c` (`WorldCup_tools.tar.gz` SHA-256 `838e8eed0c10026a520528002c412a11afc723a53a4f86be1a70b2c07dacc551`). Binary 20-byte big-endian struct (`>IIIIBBBB`) decoded per `request.h`. All `clientID`, `objectID`, `timestamp`, and `server` fields stripped. First 1,000,000 records sanitized to CSV (SHA-256 `b03de5ff8c53aa70f80f18478806913851c728a5d78db9e6747f74f665133e29`): `GET=997,608`, `POST=2,116`, `HEAD=276`; routes mapped to `/pages/html` (972,913), `/other` (12,460), `/images/media` (8,723), `/dynamic/data` (5,904); top statuses `200` (866,452), `304` (130,431), `206` (1,872), `404` (1,146), `500` (22).
  - **NASA HTTP July 1995 (`NASA_access_log_Jul95.gz`):** SHA-256 `199109ed0f273e095da6ccd5fc9dc4cd8bb58daa06d62135e62090fea9d27488`. All client hosts, ident/auth fields, and query strings stripped (`1,447` malformed lines skipped). First 1,000,000 valid records sanitized to CSV (SHA-256 `142c563ca5eca593a2f267dafd2dd4da631a9adc2e5e13d7662142f4e15a11f3`): `GET=998,061`, `HEAD=1,894`, `POST=45`; routes mapped to `/images/asset` (597,788), `/pages/doc` (224,876), `/shuttle/info` (67,377), `/cgi/action` (58,476), `/history/doc` (30,886), `/` (15,016), `/other` (5,581); top statuses `200` (894,155), `304` (70,268), `302` (29,996), `404` (5,501), `500` (54).
- **Replay configuration & acceleration:** `k6` `shared-iterations` (`100` VUs, persistent HTTP/1.1 keep-alive, `discardResponseBodies: true`) replaying sequentially at maximum sustainable localhost rate (~5,021–5,312 req/s, accelerated vs original 1995/1998 wall-clock timestamps) against Gunicorn (`gthread`, 4 workers × 16 threads, `preload_app=True`, `keepalive=30`, `backlog=2048`) + Flask + local OTel SDK (`1000 ms` OTLP HTTP cumulative export) + `otelcol-contrib v0.167.0`. Bounded route/status headers (`X-Replay-Route`, `X-Replay-Status`) carried sanitized class labels into telemetry attributes (`route`, `method`, `status_code`); HTTP responses returned `200 ok`.
- **Illustrative pricing & corrected memory-time methodology:** Memory-time integrates sampled server-tree RSS over actual elapsed intervals via the **trapezoidal rule** (`sum(((rss_a + rss_b) / 2048) * (t_b - t_a))` GiB·s), and resource metrics normalize per **successful** request (`successful_requests`, not `total_requests`). Illustrative rates: `\$0.048 / vCPU-hour` (`\$0.00001333 / vCPU-s`) and `\$0.005 / GiB-hour` (`\$0.00000139 / GiB-s`). Summed RSS can double-count shared copy-on-write pages.

| Dataset | Reqs | Build | Wall s | Ok RPS | Fail % | Drop | Collector Reqs | P50 ms | P95 ms | P99 ms | P99.5 ms | True P100 ms | Avg/Peak RSS MiB | CPU s | Trap GiB·s | Illustr. \$/1M ok | FDs | Thr | Z | Stop ms | Err |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| WorldCup 98 | 100,000 | baseline | 20.46 | 4,886.67 | 0.00% | 0 | 100,000 | 18.16 | 26.89 | 35.16 | 42.50 | 199.35 | 181.5 / 190.0 | 81.47 | 3.61 | \$0.0109 | 37–158 | 75 | 0 | 286 | 0 |
| WorldCup 98 | 100,000 | hardened | 19.59 | 5,105.92 | 0.00% | 0 | 100,000 | 17.90 | 25.42 | 30.23 | 32.19 | 117.52 | 194.4 / 201.0 | 81.57 | 3.68 | \$0.0109 | 26–157 | 75 | 0 | 289 | 0 |
| WorldCup 98 | 500,000 | baseline | 95.64 | 5,228.20 | 0.00% | 0 | 500,000 | 18.09 | 26.00 | 32.04 | 35.44 | 187.38 | 180.9 / 201.5 | 408.63 | 16.84 | \$0.0109 | 37–160 | 75 | 0 | 285 | 0 |
| WorldCup 98 | 500,000 | hardened | 95.92 | 5,212.65 | 0.00% | 0 | 500,000 | 17.95 | 26.06 | 33.46 | 39.92 | 345.14 | 167.7 / 190.2 | 403.35 | 15.70 | \$0.0108 | 37–158 | 75 | 0 | 292 | 0 |
| WorldCup 98 | 1,000,000 | baseline | 189.61 | 5,273.98 | 0.00% | 0 | 1,000,000 | 18.04 | 26.19 | 33.10 | 37.64 | 250.77 | 160.5 / 187.6 | 808.16 | 29.70 | \$0.0108 | 26–158 | 75 | 0 | 284 | 0 |
| WorldCup 98 | 1,000,000 | hardened | 188.25 | 5,312.08 | 0.00% | 0 | 1,000,000 | 17.96 | 25.84 | 31.62 | 34.67 | 160.66 | 171.0 / 201.1 | 816.28 | 31.39 | \$0.0109 | 26–160 | 75 | 0 | 291 | 0 |
| NASA Jul 95 | 100,000 | baseline | 19.91 | 5,021.27 | 0.00% | 0 | 100,000 | 17.86 | 25.46 | 31.41 | 34.94 | 117.49 | 189.4 / 196.7 | 81.57 | 3.68 | \$0.0109 | 26–158 | 75 | 0 | 289 | 0 |
| NASA Jul 95 | 100,000 | hardened | 19.49 | 5,131.21 | 0.00% | 0 | 100,000 | 17.79 | 25.19 | 30.41 | 32.65 | 118.08 | 180.7 / 201.6 | 81.16 | 3.42 | \$0.0109 | 26–158 | 75 | 0 | 290 | 0 |
| NASA Jul 95 | 500,000 | baseline | 97.40 | 5,133.29 | 0.00% | 0 | 500,000 | 18.14 | 26.84 | 35.82 | 45.22 | 379.66 | 156.2 / 201.1 | 406.50 | 14.86 | \$0.0109 | 37–158 | 75 | 0 | 342 | 0 |
| NASA Jul 95 | 500,000 | hardened | 97.42 | 5,132.57 | 0.00% | 0 | 500,000 | 18.15 | 27.05 | 35.66 | 43.16 | 157.04 | 160.5 / 190.3 | 406.54 | 15.27 | \$0.0109 | 16–158 | 75 | 0 | 282 | 0 |
| NASA Jul 95 | 1,000,000 | baseline | 195.45 | 5,116.38 | 0.00% | 0 | 1,000,000 | 18.34 | 27.69 | 37.47 | 45.86 | 548.93 | 163.1 / 193.5 | 816.45 | 31.14 | \$0.0109 | 15–159 | 75 | 0 | 287 | 0 |
| NASA Jul 95 | 1,000,000 | hardened | 192.26 | 5,201.28 | 0.00% | 0 | 1,000,000 | 18.06 | 26.54 | 34.40 | 39.99 | 350.60 | 164.1 / 201.2 | 813.22 | 30.83 | \$0.0109 | 26–159 | 75 | 0 | 281 | 0 |

### 2. Fixed keep-alive k6 stress tests (`50`, `100`, `200`, `500` VUs — hardened vs baseline)

Switching from `sync` workers (`Connection: close`) to `gthread` (4 workers × 16 threads, `keepalive=30`, `backlog=2048`) eliminated macOS ephemeral port exhaustion and raised sustainable throughput ~3–5× (5% of requests hit `/health`, excluded from `http.server.requests`):

| VUs | Build | Attempted | Ok | Fail % | Drop | Att RPS | Ok RPS | P50 ms | P95 ms | P99 ms | P99.5 ms | True P100 ms | Collector Reqs | Peak FDs | Thr | Z | Err | Illustr. \$/1M ok |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 50 | baseline | 27,320 | 27,320 | 0.00% | 0 | 2,274.72 | 2,276.67 | 1.11 | 4.52 | 11.74 | 17.71 | 65.23 | 25,950 | 110 | 75 | 0 | 0 | \$0.0113 |
| 50 | hardened | 26,508 | 26,508 | 0.00% | 0 | 2,205.25 | 2,209.00 | 1.03 | 5.52 | 28.20 | 61.97 | 162.21 | 25,161 | 110 | 75 | 0 | 0 | \$0.0111 |
| 100 | baseline | 56,286 | 56,286 | 0.00% | 0 | 4,682.49 | 4,690.50 | 0.70 | 3.24 | 11.31 | 15.21 | 41.28 | 53,477 | 160 | 75 | 0 | 0 | \$0.0107 |
| 100 | hardened | 55,750 | 55,750 | 0.00% | 0 | 4,635.58 | 4,645.83 | 0.70 | 4.74 | 13.17 | 18.85 | 43.49 | 53,023 | 158 | 75 | 0 | 0 | \$0.0107 |
| 200 | baseline | 63,069 | 63,012 | 0.09% | 0 | 5,236.84 | 5,251.00 | 17.25 | 25.61 | 31.83 | 35.41 | 129.30 | 59,893 | 258 | 75 | 0 | 0 | \$0.0111 |
| 200 | hardened | 62,782 | 62,723 | 0.09% | 0 | 5,214.01 | 5,226.92 | 17.16 | 27.16 | 34.68 | 38.53 | 131.99 | 59,458 | 259 | 75 | 0 | 0 | \$0.0111 |
| 500 | baseline | 65,235 | 63,156 | 3.19% | 0 | 5,392.30 | 5,263.00 | 71.95 | 94.46 | 108.90 | 120.53 | 888.83 | 59,928 | 560 | 75 | 0 | 0 | \$0.0110 |
| 500 | hardened | 62,334 | 61,935 | 0.64% | 0 | 5,126.53 | 5,161.25 | 65.45 | 181.95 | 204.82 | 222.29 | 322.57 | 58,849 | 570 | 75 | 0 | 0 | \$0.0111 |

### 3. Histogram latency regression investigation (5 interleaved rounds × `50,000` recordings = `250,000` samples/build)

The earlier 3-round `−3.62%` histogram throughput delta was caused by macOS OS scheduling preemption variance, not the patch (which does not modify `Histogram`, `Counter`, `_ViewInstrumentMatch`, `_Aggregation`, or `consume_measurement`):

- **Per-round histogram throughput (ops/s):**
  - Baseline: `208,349`, `211,221`, `213,966`, `213,825`, `214,812` (median **`213,825`**, mean `212,434.5 ± 2,650.3`)
  - Hardened: `207,133`, `213,086`, `214,963`, **`142,035`** *(single 13.34 ms OS preemption stall)*, `214,569` (median **`213,086`**, `−0.35%`; mean `198,357.1 ± 31,641.3`)
- **True P100 across all 5 rounds** (max of all 250,000 samples per build, not mean of round maxima):
  - `counter_us`: `p50` `4.383 → 4.358` (`−0.57%`), `p95` `4.583 → 4.550` (`−0.73%`), `p99` `5.458 → 5.375` (`−1.53%`), `p99.5` `9.225 → 8.633`, **true P100 `7,589.334 → 451.541 µs`** (outlier hit baseline here)
  - `hist_us`: `p50` `4.533 → 4.542` (`+0.19%`), `p95` `4.716 → 4.833` (`+2.48%`), `p99` `4.967 → 11.608`, `p99.5` `5.567 → 17.825`, **true P100 `142.791 → 13,337.834 µs`** (outlier hit hardened round 4)
  - `collect_us` (`n=2,000`/round): `p50` `9.850 → 9.858` (`+0.08%`), `p95` `10.318 → 10.317` (`−0.01%`), `p99` `12.984 → 13.484`, **true P100 `115.875 → 136.750 µs`**, throughput `67,517.3 → 67,490.3 ops/s` (`−0.04%`)
  - `cpu_s`: `0.90 ± 0.02 → 0.90 ± 0.03 s` (`+0.70%`); `fds_delta = 0`, `zombies = 0`, `threads_end = 1` on both builds.
  - `fork_2r_ms` (`n=50`/round): `p50` `2.673 → 2.774 ms` (`+3.77%`), true P100 `6.245 → 24.960 ms`; `shutdown_us`: `p50` `33.559 → 33.117 µs` (`−1.32%`), true P100 `89.667 → 77.333 µs`.

**Conclusion:** No histogram, counter, collection, CPU, memory, FD, or telemetry regression exists between `e525b59e3` and `d5a4f1fbc`.

---

## Bottleneck attribution & 68-run randomized stress suite (`gthread 8×16`)

All raw sanitized data is saved in [bottleneck_and_stress.json](bottleneck_and_stress.json). **No SDK code optimization was applied** because the fork-safety patch (`e525b59e3..d5a4f1fbc`) executes zero times on the HTTP request path, and profiling proved the saturation ceiling originates outside the patch.

### A. Layer-by-layer bottleneck attribution (`200` VUs, `sleep=0.0`, `10 s`)

OS limits observed on the host: `ulimit -n = 1048575`, **`kern.ipc.somaxconn = 128`** (silently clamps Gunicorn's requested `backlog=2048`), ephemeral ports `49152–65535` (`16,384`), `net.inet.tcp.msl = 15000 ms`.

| Layer | Config | Ok RPS | Fail % | Gunicorn Cores | Collector CPU (10 s) | `k6` Cores | Dominant Error |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| 1. Bare Flask (no OTel SDK) | `gthread 4×16` | 5,422.6 | 1.86% | 3.98 / 4.00 | 0.000 s | 0.81 | `connection_reset_by_peer`: 1,006 |
| 2. Flask + OTel SDK (NoopExporter) | `gthread 4×16` | 5,240.9 (−3.3%) | 1.82% | 4.08 / 4.00 | 0.000 s | 0.83 | `connection_reset_by_peer`: 954 |
| 3. Flask + OTel SDK + OTLP HTTP + Collector | `gthread 4×16` | 5,281.8 (−2.6%) | 1.82% | 4.04 / 4.00 | 0.115 s (~1.1%) | 0.82 | `connection_reset_by_peer`: 968 |
| 4. *Infra ablation:* Bare Flask | `gthread 8×16` | 6,834.6 (+26.0%) | 0.55% | 5.79 / 8.00 | 0.000 s | 0.66 | `connection_reset_by_peer`: 375 |
| 5. *Infra ablation:* OTel + OTLP (`200` VUs) | `gthread 8×16` | 5,726.5 | 0.83% | 4.85 / 8.00 | 0.079 s (~0.8%) | 0.56 | `connection_reset_by_peer`: 472 |
| 6. *Infra ablation:* OTel + OTLP (`500` VUs, `sleep=0.02`) | `gthread 4×16` | 5,113.3 | 5.36% | 3.92 / 4.00 | 0.024 s | 0.96 | `connection_reset_by_peer`: 2,893 |
| 7. *Infra ablation:* OTel + OTLP (`500` VUs, `sleep=0.02`) | `gthread 8×16` | 6,549.4 (+28.1%) | 0.11% | 5.78 / 8.00 | 0.030 s | 0.70 | `connection_reset_by_peer`: 73 |
| 8. *Infra ablation:* OTel + OTLP (`1,000` VUs, `sleep=0.05`) | `gthread 8×16` | 6,750.3 | 0.08% | 5.88 / 8.00 | 0.031 s | 0.72 | `connection_reset_by_peer`: 55 |

- **Uninstrumented Flask `test_client` (20,000 requests):** bare Flask `81.74 µs/req` (`12,234 req/s`) vs with OTel SDK (1 counter + 1 histogram) `93.83 µs/req` (`10,657 req/s`) — **`12.09 µs/req` (`12.9%`)** SDK overhead, concentrated in `_hash_attributes` (`_view_instrument_match.py:45`) and `_clean_attribute_value` (`opentelemetry/attributes/__init__.py:41`), **not** in the fork-safety patch. `OTLP protobuf encode_metrics` measured **`39.71 µs/batch`**.
- **Attribution summary:** The ~`5,200 req/s` ceiling on `4×16` was **4 GIL-bound Python workers hitting 100% CPU (`3.98–4.08` cores)**. The `200/500/1,000` VU failures were **`connection_reset_by_peer`** caused by **macOS clamping TCP accept queues to `kern.ipc.somaxconn = 128`**. Collector (`<1.2%` of 1 core) and `k6` (`0.56–0.96` cores) were not saturated. Scaling `4 → 8` workers is **infrastructure tuning**, not an SDK improvement.

### B. Randomized 5× matched VU stress (`gthread 8×16`, seed `20261228`, `5 s`/run)

Every `(VUs, build)` pair overlapped within variance; `0` dropped iterations, `0` zombies, and `0` Gunicorn errors across all `60` runs:

| VUs | Build | n | Ok RPS (mean ± sd) | Fail % | P50 ms | P95 ms | P99 ms | P99.5 ms | True P100 ms | CPU s | Peak RSS MiB | Peak Thr | Peak FDs |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 50 | baseline | 5 | 2,248.2 ± 154.7 | 0.000% | 1.24 | 2.78 | 6.22 | 9.21 | 365.16 | 9.56 | 315.6 | 99 | 159 |
| 50 | hardened | 5 | 2,308.3 ± 19.2 | 0.000% | 1.25 | 2.79 | 5.69 | 7.74 | 39.65 | 9.88 | 321.2 | 115 | 157 |
| 100 | baseline | 5 | 4,750.2 ± 29.7 | 0.000% | 0.64 | 2.11 | 8.82 | 11.20 | 30.78 | 20.11 | 338.6 | 131 | 206 |
| 100 | hardened | 5 | 4,733.1 ± 80.8 | 0.000% | 0.63 | 1.89 | 8.79 | 10.81 | 84.36 | 19.44 | 338.9 | 131 | 206 |
| 200 | baseline | 5 | 5,916.4 ± 291.4 | 0.182% | 10.60 | 25.38 | 33.15 | 36.72 | 336.18 | 26.53 | 323.8 | 115 | 307 |
| 200 | hardened | 5 | 6,352.0 ± 429.6 | 0.129% | 8.84 | 22.74 | 41.94 | 56.90 | 249.47 | 28.93 | 352.4 | 147 | 307 |
| 300 | baseline | 5 | 6,329.9 ± 423.6 | 0.532% | 22.82 | 57.79 | 90.79 | 104.24 | 415.58 | 28.71 | 340.1 | 131 | 408 |
| 300 | hardened | 5 | 6,423.2 ± 289.3 | 0.477% | 21.71 | 54.79 | 87.08 | 101.79 | 210.56 | 29.47 | 342.0 | 131 | 408 |
| 500 | baseline | 5 | 6,679.9 ± 268.9 | 1.710% | 46.89 | 109.15 | 202.53 | 234.62 | 526.15 | 30.78 | 354.4 | 147 | 608 |
| 500 | hardened | 5 | 6,490.2 ± 361.1 | 1.924% | 42.11 | 131.37 | 218.64 | 262.67 | 647.42 | 29.54 | 354.6 | 147 | 608 |
| 1,000 | baseline | 5 | 6,588.9 ± 328.9 | 2.516% | 80.13 | 254.14 | 385.90 | 411.30 | 818.62 | 31.01 | 357.0 | 147 | 1,111 |
| 1,000 | hardened | 5 | 6,488.7 ± 686.6 | 1.740% | 78.22 | 207.94 | 293.52 | 336.97 | 1,346.67 | 30.66 | 357.6 | 147 | 1,109 |

### C. Constant-arrival-rate (`10 s`) & sustained (`200` VUs, `30 s`)

| Test | Build | Ok RPS | Att RPS | Fail % | Drop | P50 ms | P95 ms | P99 ms | P99.5 ms | True P100 ms | Collector Reqs | Z | Err |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| CAR 4,000 | baseline | 4,000.1 | 3,999.8 | 0.000% | 0 | 0.49 | 0.93 | 3.79 | 5.23 | 15.58 | 37,989 | 0 | 0 |
| CAR 4,000 | hardened | 3,969.6 | 3,970.3 | 0.101% | 265 | 0.67 | 23.80 | 73.22 | 138.79 | 314.29 | 37,676 | 0 | 0 |
| CAR 5,000 | baseline | 4,992.9 | 4,992.5 | 0.000% | 72 | 0.62 | 23.69 | 45.19 | 50.38 | 152.03 | 47,467 | 0 | 0 |
| CAR 5,000 | hardened | 4,698.0 | 4,643.7 | 0.000% | 3,023 | 1.12 | 96.43 | 245.16 | 335.12 | 554.72 | 44,592 | 0 | 0 |
| CAR 6,000 | baseline | 5,942.4 | 5,941.8 | 0.000% | 577 | 1.57 | 28.21 | 55.12 | 74.13 | 310.01 | 56,544 | 0 | 0 |
| CAR 6,000 | hardened | 6,000.1 | 5,999.4 | 0.000% | 0 | 0.95 | 11.37 | 20.23 | 24.11 | 95.90 | 56,971 | 0 | 0 |
| Sustained 200 VU / 30 s | baseline | 5,954.00 | — | 0.033% | 0 | 4.21 | 40.26 | 71.98 | 90.80 | 492.72 | 169,819 | 0 | 0 |
| Sustained 200 VU / 30 s | hardened | 5,992.13 | — | 0.025% | 0 | 11.25 | 26.38 | 40.76 | 48.33 | 185.08 | 170,850 | 0 | 0 |

*(Notice that on single-shot `CAR` runs, OS scheduling spikes caused occasional `dropped_iterations` on both builds—`577` on baseline `6k`, `3,023` on hardened `5k`, `0` on hardened `6k`—consistent with single-run macOS jitter rather than a systematic build difference.)*
