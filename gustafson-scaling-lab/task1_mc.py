import concurrent.futures
import hashlib
import json
import math
import os
import random
import resource
import time
from pathlib import Path

TARGET_SECONDS = 195.0
WORKERS = (1, 2, 4, 8)
TRIALS = 3
LOG = Path(__file__).parent / "logs" / "task1.jsonl"


def seed_for(worker_id):
    try:
        username = os.getlogin()
    except OSError:
        import getpass
        username = getpass.getuser()

    identity = (
        f"{os.uname().nodename}:{username}:{worker_id}"
    )
    return int(hashlib.sha256(identity.encode()).hexdigest(), 16)


def monte_carlo(samples, worker_id):
    rng = random.Random(seed_for(worker_id))
    cpu_start = time.process_time()
    wall_start = time.perf_counter_ns()

    total = 0.0
    total_sq = 0.0

    for _ in range(samples):
        x = rng.random()
        value = math.exp(-x * x) * math.cos(x * 3.141592653589793)
        total += value
        total_sq += value * value

    wall_ns = time.perf_counter_ns() - wall_start
    usage = resource.getrusage(resource.RUSAGE_SELF)

    return {
        "worker_id": worker_id,
        "pid": os.getpid(),
        "samples": samples,
        "sum": total,
        "sum_sq": total_sq,
        "wall_ns": wall_ns,
        "cpu_seconds": time.process_time() - cpu_start,
        "cpu_user": usage.ru_utime,
        "cpu_system": usage.ru_stime,
        "peak_rss": usage.ru_maxrss,
        "voluntary_context_switches": usage.ru_nvcsw,
        "involuntary_context_switches": usage.ru_nivcsw,
    }


def run_calibration(samples):
    start = time.perf_counter()
    result = monte_carlo(samples, 0)
    elapsed = time.perf_counter() - start
    return elapsed, result


def calibrate():
    print("\n===== CALIBRATION =====")
    print("Target single-worker time:", TARGET_SECONDS, "seconds")

    pilot_samples = 10000
    elapsed, _ = run_calibration(pilot_samples)

    n1 = max(1, int(pilot_samples * TARGET_SECONDS / max(elapsed, 0.001)))

    for attempt in range(5):
        print(f"\nCalibration attempt {attempt + 1}")
        print("Samples:", n1)

        elapsed, _ = run_calibration(n1)
        print(f"Measured: {elapsed:.2f} seconds")

        if 180 <= elapsed <= 210:
            print("Calibration successful.")
            return n1

        n1 = max(1, int(n1 * TARGET_SECONDS / max(elapsed, 0.001)))

    raise RuntimeError(
        "Calibration did not reach 180-210 seconds. "
        "Do not continue with uncalibrated results."
    )


def run_trial(n1, workers, trial, baseline):
    setup_start = time.perf_counter_ns()

    jobs = [(n1, worker_id) for worker_id in range(workers)]

    setup_ns = time.perf_counter_ns() - setup_start

    parallel_start = time.perf_counter_ns()

    with concurrent.futures.ProcessPoolExecutor(
        max_workers=workers
    ) as executor:
        results = list(executor.map(
            lambda_job,
            jobs
        ))

    parallel_ns = time.perf_counter_ns() - parallel_start

    reduce_start = time.perf_counter_ns()

    total_sum = sum(item["sum"] for item in results)
    total_sq = sum(item["sum_sq"] for item in results)

    digest_data = json.dumps(
        [total_sum, total_sq],
        separators=(",", ":")
    ).encode()

    digest = hashlib.sha256(digest_data).hexdigest()

    reduce_ns = time.perf_counter_ns() - reduce_start

    total_ns = setup_ns + parallel_ns + reduce_ns
    total_seconds = total_ns / 1e9

    alpha = (setup_ns + reduce_ns) / total_ns if total_ns else 0
    efficiency = baseline / total_seconds if total_seconds else 0
    scaled_speedup = workers - alpha * (workers - 1)

    parent_usage = resource.getrusage(resource.RUSAGE_SELF)

    record = {
        "task": 1,
        "kernel": "Monte Carlo",
        "trial": trial,
        "workers": workers,
        "N1": n1,
        "total_samples": workers * n1,
        "parent_pid": os.getpid(),
        "worker_pids": [r["pid"] for r in results],
        "Tsetup": setup_ns / 1e9,
        "Tparallel": parallel_ns / 1e9,
        "Treduce": reduce_ns / 1e9,
        "Tp": total_seconds,
        "alpha": alpha,
        "Eweak": efficiency,
        "Sscaled": scaled_speedup,
        "result_sum": total_sum,
        "sha256": digest,
        "workers_telemetry": results,
        "parent_cpu_user": parent_usage.ru_utime,
        "parent_cpu_system": parent_usage.ru_stime,
        "parent_peak_rss": parent_usage.ru_maxrss,
        "parent_nvcsw": parent_usage.ru_nvcsw,
        "parent_nivcsw": parent_usage.ru_nivcsw,
        "timestamp": time.time(),
    }

    LOG.parent.mkdir(parents=True, exist_ok=True)

    with LOG.open("a", encoding="utf-8") as file:
        file.write(json.dumps(record) + "\n")

    print(
        f"p={workers} trial={trial} "
        f"Tp={total_seconds:.2f}s "
        f"alpha={alpha:.5f} "
        f"Eweak={efficiency:.5f} "
        f"Sscaled={scaled_speedup:.5f}"
    )

    return total_seconds


def lambda_job(job):
    samples, worker_id = job
    return monte_carlo(samples, worker_id)


def main():
    LOG.parent.mkdir(parents=True, exist_ok=True)

    if LOG.exists() and LOG.stat().st_size > 0:
        raise RuntimeError(
            "task1.jsonl already contains data. "
            "Move or back up the old log before starting again."
        )

    n1 = calibrate()

    print("\n===== TASK 1: WEAK SCALING =====")
    print("N1 =", n1)

    baseline = None

    for workers in WORKERS:
        for trial in range(1, TRIALS + 1):
            elapsed = run_trial(
                n1, workers, trial,
                baseline if baseline is not None else TARGET_SECONDS
            )

            if workers == 1:
                baseline = elapsed

    print("\n===== TASK 1 COMPLETE =====")
    print("Log:", LOG)
    print("N1:", n1)


if __name__ == "__main__":
    main()
