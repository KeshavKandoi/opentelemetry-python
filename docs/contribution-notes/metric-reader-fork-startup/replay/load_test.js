// Copyright The OpenTelemetry Authors
// SPDX-License-Identifier: Apache-2.0
import http from "k6/http";
import { check, sleep } from "k6";

const BASE_URL = __ENV.BASE_URL || "http://127.0.0.1:8200";
const MODE = __ENV.MODE || "smoke";

const SCENARIOS = {
  smoke: {
    executor: "constant-vus",
    vus: 1,
    duration: "5s",
  },
  normal: {
    executor: "constant-vus",
    vus: 10,
    duration: "10s",
  },
  increasing: {
    executor: "ramping-vus",
    startVUs: 1,
    stages: [
      { duration: "4s", target: 10 },
      { duration: "6s", target: 50 },
      { duration: "4s", target: 50 },
      { duration: "4s", target: 10 },
    ],
    gracefulRampDown: "2s",
  },
  stress: {
    executor: "constant-vus",
    vus: 100,
    duration: "10s",
  },
  sustained: {
    executor: "constant-vus",
    vus: 50,
    duration: "20s",
  },
  restart: {
    executor: "constant-vus",
    vus: 20,
    duration: "14s",
  },
};

export const options = {
  scenarios: {
    workload: SCENARIOS[MODE] || SCENARIOS.smoke,
  },
  summaryTrendStats: ["min", "avg", "med", "p(90)", "p(95)", "p(99)", "p(99.5)", "max", "count"],
  thresholds: {},
};

export default function () {
  const r = Math.random();
  let res;
  if (r < 0.70) {
    res = http.get(`${BASE_URL}/api/items`, { tags: { endpoint: "items" } });
    check(res, { "items 200": (x) => x.status === 200 });
  } else if (r < 0.95) {
    res = http.post(`${BASE_URL}/api/work`, JSON.stringify({ units: 2 }), {
      headers: { "Content-Type": "application/json" },
      tags: { endpoint: "work" },
    });
    check(res, { "work 200": (x) => x.status === 200 });
  } else {
    // Health check endpoint (keeps error rate clean for HTTP failure tracking)
    res = http.get(`${BASE_URL}/health`, { tags: { endpoint: "health" } });
    check(res, { "health 200": (x) => x.status === 200 });
  }
  sleep(0.05);
}
