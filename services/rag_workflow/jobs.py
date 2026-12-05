"""Redis tickets and queue shared by API replicas and screening workers."""

import json
import os
import socket
import time
from dataclasses import asdict
from uuid import uuid4

from redis import Redis, WatchError

QUEUE_TIMEOUT = 300
JOB_TIMEOUT = 300
RESULT_TTL = 3600
TERMINAL = {"succeeded", "failed", "cancelled"}


def error(code, message, status_code=503):
    return {"code": code, "message": message, "status_code": status_code}


class JobStore:
    def __init__(self, connection=None, *, name=None):
        self.db = (
            connection
            if connection is not None
            else Redis.from_url(
                os.environ.get("REDIS_URL", "redis://localhost:6379/0"),
                decode_responses=True,
                socket_connect_timeout=3,
                socket_timeout=5,
            )
        )
        self.prefix = "trialmatch:" + (name or os.environ.get("TRIALMATCH_QUEUE_NAME", "screening"))
        self.queue = self.prefix + ":queue"

    def key(self, job_id):
        # Status remains readable when a deployment switches to a new model queue.
        return f"trialmatch:job:{job_id}"

    def heartbeat(self):
        self.db.set(f"{self.prefix}:worker:{socket.gethostname()}", "alive", ex=10)

    def healthy(self):
        self.db.ping()
        return next(self.db.scan_iter(match=f"{self.prefix}:worker:*", count=20), None) is not None

    def submit(self, request, settings, hashes, request_id):
        job = {
            "job_id": uuid4().hex,
            "status": "queued",
            "created_at": time.time(),
            "started_at": None,
            "result": None,
            "error": None,
            "request": request.model_dump(mode="json"),
            "settings": json.loads(json.dumps(asdict(settings), default=str)),
            "source_sha256": hashes,
            "request_id": request_id,
            "queue": self.queue,
        }
        with self.db.pipeline() as pipe:
            pipe.set(self.key(job["job_id"]), json.dumps(job), ex=RESULT_TTL)
            pipe.rpush(self.queue, job["job_id"])
            pipe.execute()
        return self.public(job)

    @staticmethod
    def public(job):
        return {key: job[key] for key in ("job_id", "status", "result", "error")}

    def transition(self, job_id, allowed, status, **fields):
        """Compare and set: completion must never overwrite a cancellation."""
        with self.db.pipeline() as pipe:
            while True:
                try:
                    pipe.watch(self.key(job_id))
                    raw = pipe.get(self.key(job_id))
                    if raw is None:
                        return None
                    job = json.loads(raw)
                    if job["status"] not in allowed:
                        return job
                    job.update(status=status, **fields)
                    pipe.multi()
                    pipe.set(self.key(job_id), json.dumps(job), ex=RESULT_TTL)
                    if status in TERMINAL:
                        pipe.lrem(job["queue"], 0, job_id)
                    pipe.execute()
                    return job
                except WatchError:
                    continue

    def get(self, job_id):
        raw = self.db.get(self.key(job_id))
        if raw is None:
            return None
        job = json.loads(raw)
        queued = job["status"] == "queued"
        active = job["status"] in {"running", "cancelling"}
        deadline = (
            job["created_at"] + QUEUE_TIMEOUT if queued else (job["started_at"] or 0) + JOB_TIMEOUT
        )
        if (queued or active) and time.time() > deadline:
            job = self.transition(
                job_id,
                {job["status"]},
                "failed",
                error=error(
                    "JOB_TIMEOUT", "Screening timed out. No eligibility conclusion was made.", 504
                ),
            )
        return job

    def cancel(self, job_id):
        job = self.get(job_id)
        if job is None:
            return None
        if job["status"] == "queued":
            job = self.transition(job_id, {"queued"}, "cancelled")
        # A worker may have claimed the ticket between reading it and cancelling it.
        if job is not None and job["status"] == "running":
            job = self.transition(job_id, {"running"}, "cancelling")
        return job

    def claim(self):
        item = self.db.blpop(self.queue, timeout=1)
        if item is None:
            return None
        job = self.get(item[1])
        if job is None or job["status"] != "queued":
            return None
        job = self.transition(job["job_id"], {"queued"}, "running", started_at=time.time())
        return job if job is not None and job["status"] == "running" else None
