"""Classroom Redis/worker pattern with bounded, cancellable screening processes."""

import argparse
import multiprocessing
import signal
import socket
import time
from pathlib import Path

from .jobs import JOB_TIMEOUT, JobStore, error


def execute(job, queue_name):
    # Import/load models in the child, never fork a process with a loaded Torch runtime.
    from .config import Settings
    from .observability import REQUEST_ID, configure_logging, emit, log_screening, safe_code
    from .providers import ProviderError
    from .schemas import ScreenRequest
    from .workflow import ScreeningWorkflow

    store = JobStore(name=queue_name)
    configure_logging()
    REQUEST_ID.set(job["request_id"])
    values = job["settings"]
    for name, value in vars(Settings()).items():
        if isinstance(value, Path):
            values[name] = Path(values[name])
    settings = Settings(**values)
    try:
        service = ScreeningWorkflow(settings)
        if service.store.hashes != job["source_sha256"]:
            raise ProviderError("DATA_VERSION_MISMATCH", "Screening data changed")
        result = service.screen(
            ScreenRequest.model_validate(job["request"]), resolved_settings=settings
        )
        log_screening(result, settings)
        failed = result.result_status == "ERROR"
        store.transition(
            job["job_id"],
            {"running"},
            "failed" if failed else "succeeded",
            result=result.model_dump(mode="json"),
            error=error("SCREENING_FAILED", "Screening dependency unavailable.")
            if failed
            else None,
        )
    except Exception as exc:
        code = safe_code(exc.code) if isinstance(exc, ProviderError) else "SCREENING_FAILED"
        emit("screening_job_failed", job_id=job["job_id"], error_type=type(exc).__name__)
        store.transition(
            job["job_id"],
            {"running"},
            "failed",
            error=error(code, "Screening could not complete. No eligibility conclusion was made."),
        )


def process_job(store, job, *, target=execute, timeout=JOB_TIMEOUT):
    context = multiprocessing.get_context("spawn")
    child = context.Process(target=target, args=(job, store.prefix.removeprefix("trialmatch:")))
    child.start()
    started = time.monotonic()
    try:
        while child.is_alive():
            store.heartbeat()
            current = store.get(job["job_id"])
            if current is None or current["status"] != "running":
                break
            if time.monotonic() - started >= timeout:
                store.transition(
                    job["job_id"],
                    {"running"},
                    "failed",
                    error=error(
                        "JOB_TIMEOUT",
                        "Screening timed out. No eligibility conclusion was made.",
                        504,
                    ),
                )
                break
            child.join(0.25)
    finally:
        if child.is_alive():
            child.terminate()
            child.join(3)
            if child.is_alive():
                child.kill()
        child.join()
    current = store.get(job["job_id"])
    if current and current["status"] == "cancelling":
        store.transition(job["job_id"], {"cancelling"}, "cancelled")
    elif current and current["status"] == "running":
        store.transition(
            job["job_id"],
            {"running"},
            "failed",
            error=error("WORKER_EXIT", "Screening worker stopped before returning a result."),
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--health", action="store_true")
    args = parser.parse_args()
    store = JobStore()
    if args.health:
        key = f"{store.prefix}:worker:{socket.gethostname()}"
        raise SystemExit(0 if store.db.exists(key) else 1)
    stopping = False

    def stop(_signum, _frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    while not stopping:
        store.heartbeat()
        job = store.claim()
        if job is not None:
            process_job(store, job)
    store.db.delete(f"{store.prefix}:worker:{socket.gethostname()}")


if __name__ == "__main__":
    main()
