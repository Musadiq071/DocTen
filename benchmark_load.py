
import io
import json
import time
import zipfile
import requests
import os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

BASE_URL = os.getenv("BENCHMARK_BASE_URL", "http://localhost:5000")
CSV_FILE = Path("benchmark_500.csv")
POLL_INTERVAL = 15
SUBMISSION_INTERVAL = 22
TIMEOUT = 3600

clients = json.loads(Path("benchmark_keys.json").read_text())
file_bytes = CSV_FILE.read_bytes()

assert len(clients) == 10
assert len({c["client_id"] for c in clients}) == 10


def run_client(client, index):
    name = client["name"]

    with requests.Session() as session:
        session.headers.update({
            "Authorization": f"Bearer {client['api_key']}"
        })

        time.sleep(index * SUBMISSION_INTERVAL)
        started = time.monotonic()

        response = session.post(
            f"{BASE_URL}/api/v1/generate-from-file",
            files={
                "file": (
                    CSV_FILE.name,
                    file_bytes,
                    "text/csv"
                )
            },
            timeout=120
        )

        submission_time = time.monotonic() - started

        if response.status_code != 202:
            raise RuntimeError(
                f"{name}: submission failed: "
                f"{response.status_code}"
            )

        job_id = response.json()["job_id"]

        print(
            f"{name}: accepted in {submission_time:.2f}s",
            flush=True
        )

        last_progress = -1
        poll_times = []

        while time.monotonic() - started < TIMEOUT:
            poll_start = time.monotonic()

            response = session.get(
                f"{BASE_URL}/api/v1/invoices/status/{job_id}",
                timeout=30
            )

            poll_times.append(time.monotonic() - poll_start)

            response.raise_for_status()
            status = response.json()

            progress = status.get("progress", 0)

            if progress != last_progress:
                print(f"{name}: {progress}%", flush=True)
                last_progress = progress

            if status["state"] == "FAILURE":
                raise RuntimeError(f"{name}: job failed")

            if status["state"] == "SUCCESS":
                completion_time = time.monotonic() - started
                break

            time.sleep(POLL_INTERVAL)

        else:
            raise TimeoutError(f"{name}: benchmark timed out")

        response = session.get(
            f"{BASE_URL}/api/v1/invoices/download/{job_id}",
            allow_redirects=False,
            timeout=30
        )

        if response.status_code != 302:
            raise RuntimeError(
                f"{name}: download failed: "
                f"{response.status_code}"
            )

        # Download from S3 without forwarding the API key.
        download = requests.get(
            response.headers["Location"],
            timeout=120
        )
        download.raise_for_status()

        with zipfile.ZipFile(io.BytesIO(download.content)) as archive:
            names = archive.namelist()

            if (
                len(names) != 500
                or len(set(names)) != 500
                or not all(n.endswith(".pdf") for n in names)
                or archive.testzip() is not None
            ):
                raise RuntimeError(f"{name}: invalid ZIP")

        return {
            "client": name,
            "job_id": job_id,
            "invoices": len(names),
            "submission_seconds": round(submission_time, 3),
            "completion_seconds": round(completion_time, 2),
            "average_poll_ms": round(
                sum(poll_times) / len(poll_times) * 1000, 2
            ),
            "max_poll_ms": round(max(poll_times) * 1000, 2),
            "poll_count": len(poll_times),
            "zip_bytes": len(download.content)
        }


results = []
failures = []
started = time.monotonic()

with ThreadPoolExecutor(max_workers=10) as executor:
    futures = {
        executor.submit(run_client, client, index): client["name"]
        for index, client in enumerate(clients)
    }

    for future in as_completed(futures):
        try:
            result = future.result()
            results.append(result)
            print(f"COMPLETED: {result}", flush=True)

        except Exception as error:
            failures.append(futures[future])

            detail = (
                str(error)
                if isinstance(error, (RuntimeError, TimeoutError))
                else type(error).__name__
            )

            print(
                f"FAILED: {futures[future]} ({detail})",
                flush=True
            )

elapsed = time.monotonic() - started
total_invoices = sum(r["invoices"] for r in results)

report = {
    "environment": BASE_URL,
    "successful_jobs": len(results),
    "failed_jobs": len(failures),
    "total_invoices": total_invoices,
    "elapsed_seconds": round(elapsed, 2),
    "elapsed_minutes": round(elapsed / 60, 2),
    "invoices_per_second": round(total_invoices / elapsed, 2),
    "results": results,
    "failures": failures
}

Path("benchmark_results.json").write_text(
    json.dumps(report, indent=2)
)

print("\n===== BENCHMARK RESULTS =====")
print(json.dumps(report, indent=2))
