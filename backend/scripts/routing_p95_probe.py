#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import time
import urllib.error
import urllib.request


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    if len(values) == 1:
        return values[0]

    sorted_values = sorted(values)
    rank = (len(sorted_values) - 1) * percentile
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return sorted_values[int(rank)]

    lower_value = sorted_values[lower]
    upper_value = sorted_values[upper]
    return lower_value + (upper_value - lower_value) * (rank - lower)


def _request_once(url: str, payload: dict, token: str | None, timeout: float) -> tuple[float, str | None]:
    body = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    request = urllib.request.Request(url=url, data=body, headers=headers, method="POST")
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
            elapsed_ms = (time.perf_counter() - start) * 1000
    except urllib.error.HTTPError as exc:
        details = exc.read().decode("utf-8", errors="replace")
        return 0.0, f"http {exc.code}: {details}"
    except urllib.error.URLError as exc:
        return 0.0, f"network error: {exc.reason}"

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return 0.0, "invalid json response"

    data = parsed.get("data") if isinstance(parsed, dict) else None
    if not isinstance(data, dict):
        return 0.0, "response missing data object"
    alternatives = data.get("alternatives")
    cached = data.get("cached")
    if not isinstance(alternatives, list) or not isinstance(cached, bool):
        return 0.0, "routing contract mismatch (alternatives/cached)"

    return elapsed_ms, None


def main() -> int:
    parser = argparse.ArgumentParser(description="Probe local routing endpoint p95 latency")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="Backend base URL")
    parser.add_argument("--samples", type=int, default=30, help="Measured requests count")
    parser.add_argument("--warmup", type=int, default=5, help="Warmup requests count")
    parser.add_argument("--timeout", type=float, default=4.0, help="Per-request timeout in seconds")
    parser.add_argument("--target-ms", type=float, default=800.0, help="Target p95 in milliseconds")
    parser.add_argument(
        "--max-fail-rate",
        type=float,
        default=0.2,
        help="Maximum allowed failure rate in measured requests (0.0-1.0)",
    )
    parser.add_argument(
        "--min-success",
        type=int,
        default=15,
        help="Minimum successful measured requests required",
    )
    parser.add_argument(
        "--json-out",
        default="",
        help="Optional path to write JSON metrics summary",
    )
    parser.add_argument("--token", default="", help="JWT access token for authenticated endpoint")
    args = parser.parse_args()

    if args.samples < 1:
        print("[error] --samples must be >= 1")
        return 2
    if args.warmup < 0:
        print("[error] --warmup must be >= 0")
        return 2
    if args.min_success < 1:
        print("[error] --min-success must be >= 1")
        return 2
    if args.max_fail_rate < 0 or args.max_fail_rate > 1:
        print("[error] --max-fail-rate must be between 0 and 1")
        return 2

    endpoint = f"{args.base_url.rstrip('/')}/v1/routing/compute"
    payload = {
        "origin": {"lat": 6.37, "lng": 2.43},
        "destination": {"lat": 6.45, "lng": 2.50},
        "mode": "voiture",
        "options": {
            "alternatives": 3,
            "avoid_categories": ["incident"],
            "prefer_fastest": True,
        },
    }

    token = args.token.strip() or None

    print(f"[info] Probing endpoint: {endpoint}")
    print(f"[info] Warmup requests: {args.warmup}")
    for _ in range(args.warmup):
        _, error = _request_once(endpoint, payload, token, args.timeout)
        if error:
            print(f"[warn] Warmup request failed: {error}")

    durations: list[float] = []
    failures: list[str] = []
    print(f"[info] Measuring requests: {args.samples}")
    for _ in range(args.samples):
        elapsed_ms, error = _request_once(endpoint, payload, token, args.timeout)
        if error:
            failures.append(error)
        else:
            durations.append(elapsed_ms)

    if not durations:
        print("[error] No successful routing requests collected.")
        if failures:
            print(f"[error] Last failure: {failures[-1]}")
        return 2

    p50 = _percentile(durations, 0.5)
    p95 = _percentile(durations, 0.95)
    p99 = _percentile(durations, 0.99)
    fail_rate = len(failures) / args.samples
    print(
        "[result] "
        f"ok={len(durations)} fail={len(failures)} "
        f"fail_rate={fail_rate:.3f} "
        f"p50={p50:.2f}ms p95={p95:.2f}ms p99={p99:.2f}ms"
    )

    if failures:
        print(f"[warn] Example failure: {failures[0]}")

    reliability_ok = True
    if len(durations) < args.min_success:
        print(f"[warn] reliability gate failed: success count {len(durations)} < {args.min_success}")
        reliability_ok = False
    if fail_rate > args.max_fail_rate:
        print(f"[warn] reliability gate failed: fail rate {fail_rate:.3f} > {args.max_fail_rate:.3f}")
        reliability_ok = False

    summary = {
        "base_url": args.base_url,
        "endpoint": endpoint,
        "samples": args.samples,
        "warmup": args.warmup,
        "ok": len(durations),
        "fail": len(failures),
        "fail_rate": fail_rate,
        "p50_ms": p50,
        "p95_ms": p95,
        "p99_ms": p99,
        "target_ms": args.target_ms,
        "max_fail_rate": args.max_fail_rate,
        "min_success": args.min_success,
        "latency_gate_pass": p95 <= args.target_ms,
        "reliability_gate_pass": reliability_ok,
        "example_failure": failures[0] if failures else None,
    }

    if args.json_out:
        json_path = Path(args.json_out)
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"[info] Wrote JSON summary: {json_path}")

    if not reliability_ok:
        print("[error] Reliability gate failed.")
        return 4

    if p95 > args.target_ms:
        print(f"[warn] p95 above target: {p95:.2f}ms > {args.target_ms:.2f}ms")
        return 3

    print(f"[ok] p95 target met: {p95:.2f}ms <= {args.target_ms:.2f}ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
