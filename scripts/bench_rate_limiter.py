import argparse
import statistics
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import httpx


def _percentile(sorted_values: list[float], p: float) -> float:
    if not sorted_values:
        return 0.0
    k = (len(sorted_values) - 1) * p
    f = int(k)
    c = min(f + 1, len(sorted_values) - 1)
    if f == c:
        return sorted_values[f]
    return sorted_values[f] + (sorted_values[c] - sorted_values[f]) * (k - f)


def _worker(
    url: str,
    n: int,
    key_mode: str,
    cost: float,
    timeout_s: float,
    base_key: str,
    thread_id: int,
) -> tuple[list[float], int, int, int]:
    latencies_ms: list[float] = []
    ok = 0
    limited = 0
    errors = 0

    with httpx.Client(timeout=timeout_s) as client:
        for i in range(n):
            if key_mode == "same":
                key = base_key
            elif key_mode == "unique":
                key = f"{base_key}-{thread_id}-{i}"
            else:
                key = f"{base_key}-{thread_id}"

            t0 = time.perf_counter()
            try:
                resp = client.post(
                    f"{url}/v1/allow",
                    json={"key": key, "cost": cost},
                    headers={"Connection": "keep-alive"},
                )
                dt = (time.perf_counter() - t0) * 1000.0
                latencies_ms.append(dt)

                if resp.status_code == 200:
                    ok += 1
                elif resp.status_code == 429:
                    limited += 1
                else:
                    errors += 1
            except Exception:
                dt = (time.perf_counter() - t0) * 1000.0
                latencies_ms.append(dt)
                errors += 1

    return latencies_ms, ok, limited, errors


def main() -> None:
    ap = argparse.ArgumentParser(description="Benchmark cpp_rate_limiter /v1/allow")
    ap.add_argument("--url", default="http://127.0.0.1:8081", help="rate limiter base url")
    ap.add_argument("--requests", type=int, default=20000, help="total requests")
    ap.add_argument("--concurrency", type=int, default=32, help="worker threads")
    ap.add_argument("--key-mode", choices=["same", "unique", "per-thread"], default="same")
    ap.add_argument("--key", default="bench", help="base key")
    ap.add_argument("--cost", type=float, default=1.0)
    ap.add_argument("--timeout-s", type=float, default=1.0)
    args = ap.parse_args()

    if args.requests <= 0:
        raise SystemExit("--requests must be > 0")
    if args.concurrency <= 0:
        raise SystemExit("--concurrency must be > 0")

    per_worker = args.requests // args.concurrency
    remainder = args.requests % args.concurrency

    t_start = time.perf_counter()

    futures = []
    with ThreadPoolExecutor(max_workers=args.concurrency) as ex:
        for tid in range(args.concurrency):
            n = per_worker + (1 if tid < remainder else 0)
            futures.append(
                ex.submit(
                    _worker,
                    args.url,
                    n,
                    args.key_mode,
                    args.cost,
                    args.timeout_s,
                    args.key,
                    tid,
                )
            )

        all_lat: list[float] = []
        ok = limited = errors = 0
        for f in as_completed(futures):
            lat, a, b, c = f.result()
            all_lat.extend(lat)
            ok += a
            limited += b
            errors += c

    elapsed_s = time.perf_counter() - t_start

    all_lat.sort()
    p50 = _percentile(all_lat, 0.50)
    p95 = _percentile(all_lat, 0.95)
    p99 = _percentile(all_lat, 0.99)
    avg = statistics.fmean(all_lat) if all_lat else 0.0

    qps = (ok + limited + errors) / elapsed_s if elapsed_s > 0 else 0.0

    print("=== cpp_rate_limiter benchmark ===")
    print(f"url: {args.url}")
    print(f"requests: {args.requests}  concurrency: {args.concurrency}  key_mode: {args.key_mode}")
    print(f"elapsed_s: {elapsed_s:.3f}  qps: {qps:.1f}")
    print(f"ok: {ok}  limited(429): {limited}  errors: {errors}")
    print(f"lat_ms avg: {avg:.3f}  p50: {p50:.3f}  p95: {p95:.3f}  p99: {p99:.3f}")


if __name__ == "__main__":
    main()
