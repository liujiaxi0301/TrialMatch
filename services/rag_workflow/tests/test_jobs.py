"""Shared tickets, HTTP contracts and real worker-process cancellation."""

import tempfile
import threading
import time
from dataclasses import replace
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

import fakeredis
import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError

from services.frontend.app import create_app
from services.rag_workflow.config import Settings
from services.rag_workflow.jobs import JobStore
from services.rag_workflow.schemas import ScreenJob
from services.rag_workflow.worker import execute, process_job

PAYLOAD = {
    "patient_id": "060e72d3-912e-55cd-0c92-5faa6cb7a6db",
    "question": "Find diabetes trials",
    "top_k": 1,
}


@pytest.fixture
def setup_jobs():
    with tempfile.TemporaryDirectory() as directory:
        settings = replace(Settings(), mode="offline", artifacts=Path(directory), chroma_host="")
        server = fakeredis.FakeServer()
        first = JobStore(fakeredis.FakeRedis(server=server, decode_responses=True))
        second = JobStore(fakeredis.FakeRedis(server=server, decode_responses=True))
        first.heartbeat()
        app = create_app(settings, serve_ui=False)
        app.state.job_store = first
        other = create_app(settings, serve_ui=False)
        other.state.job_store = second
        with TestClient(app) as client, TestClient(other) as peer:
            yield settings, first, second, client, peer


def submit(client):
    response = client.post("/screen/jobs", json=PAYLOAD)
    assert response.status_code == 202
    body = ScreenJob.model_validate(response.json())
    assert body.status == "queued" and body.result is None
    assert response.headers["location"] == f"/screen/jobs/{body.job_id}"
    return body.job_id


def test_submit_never_executes_screen_and_peer_can_read(setup_jobs):
    _, store, _, client, peer = setup_jobs
    with patch(
        "services.rag_workflow.workflow.ScreeningWorkflow.screen",
        side_effect=AssertionError("must not run in API"),
    ):
        job_id = submit(client)
    assert peer.get(f"/screen/jobs/{job_id}").json()["status"] == "queued"
    assert store.db.ttl(store.key(job_id)) > 0
    assert set(peer.get(f"/screen/jobs/{job_id}").json()) == {"job_id", "status", "result", "error"}


def test_peer_cancels_queued_job_without_execution(setup_jobs):
    _, store, _, client, peer = setup_jobs
    job_id = submit(client)
    response = peer.post(f"/screen/jobs/{job_id}/cancel")
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert store.db.llen(store.queue) == 0
    assert client.get(f"/screen/jobs/{job_id}").json()["result"] is None


def test_worker_completes_and_cancel_cannot_overwrite_result(setup_jobs):
    _, store, _, client, peer = setup_jobs
    job_id = submit(client)
    job = store.claim()
    assert job["status"] == "running"
    with patch("services.rag_workflow.worker.JobStore", return_value=store):
        execute(job, "screening")
    response = peer.get(f"/screen/jobs/{job_id}").json()
    assert response["status"] == "succeeded"
    assert response["result"]["patient_id"] == PAYLOAD["patient_id"]
    assert response["result"]["candidate_trials"]
    assert client.post(f"/screen/jobs/{job_id}/cancel").json() == response


def test_completion_cannot_overwrite_accepted_cancel(setup_jobs):
    _, store, _, client, peer = setup_jobs
    job_id = submit(client)
    store.claim()
    response = peer.post(f"/screen/jobs/{job_id}/cancel")
    assert response.status_code == 202
    assert response.json()["status"] == "cancelling"
    assert store.transition(job_id, {"running"}, "succeeded", result={})["status"] == "cancelling"


@pytest.mark.parametrize(
    "payload,code",
    [
        ({}, 422),
        ({**PAYLOAD, "question": " "}, 422),
        ({**PAYLOAD, "patient_id": "missing"}, 404),
        ({**PAYLOAD, "retrieval_model": "finetuned"}, 422),
    ],
)
def test_bad_submission_never_queues(setup_jobs, payload, code):
    _, store, _, client, _ = setup_jobs
    assert client.post("/screen/jobs", json=payload).status_code == code
    assert store.db.llen(store.queue) == 0


def test_missing_expired_and_unavailable_are_safe(setup_jobs):
    _, store, _, client, _ = setup_jobs
    job_id = submit(client)
    store.db.delete(store.key(job_id))
    assert client.get(f"/screen/jobs/{job_id}").status_code == 404
    assert client.post(f"/screen/jobs/{job_id}/cancel").status_code == 404
    assert client.get("/screen/jobs/not-a-uuid").status_code == 422
    with patch.object(store, "healthy", return_value=False):
        assert (
            client.post("/screen/jobs", json=PAYLOAD).json()["detail"]["code"]
            == "WORKER_UNAVAILABLE"
        )
    with patch.object(store, "get", side_effect=ConnectionError("private/internal/path")):
        response = client.get(f"/screen/jobs/{job_id}")
    assert response.status_code == 503
    assert "private" not in response.text


@pytest.mark.parametrize("running", [False, True])
def test_orphaned_or_overdue_jobs_have_terminal_deadline(setup_jobs, running):
    _, store, _, client, _ = setup_jobs
    job_id = submit(client)
    if running:
        store.claim()
    with patch("services.rag_workflow.jobs.time.time", return_value=time.time() + 301):
        report = client.get(f"/screen/jobs/{job_id}").json()
    assert report["status"] == "failed"
    assert report["error"]["status_code"] == 504
    assert store.db.llen(store.queue) == 0


def test_old_model_ticket_can_be_read_and_cancelled_by_new_api(setup_jobs):
    _, store, _, client, _ = setup_jobs
    job_id = submit(client)
    newer = JobStore(store.db, name="next-release")
    assert newer.get(job_id)["status"] == "queued"
    assert newer.cancel(job_id)["status"] == "cancelled"
    assert store.db.llen(store.queue) == 0


def test_worker_rejects_wrong_data_version_without_model_calls(setup_jobs):
    _, store, _, client, _ = setup_jobs
    job_id = submit(client)
    job = store.claim()
    job["source_sha256"] = {}
    with patch("services.rag_workflow.worker.JobStore", return_value=store):
        execute(job, "screening")
    response = client.get(f"/screen/jobs/{job_id}").json()
    assert response["status"] == "failed"
    assert response["error"]["code"] == "DATA_VERSION_MISMATCH"
    assert response["result"] is None


def blocked_child(job, _queue_name):
    Path(job["probe"]).write_text("started")
    time.sleep(30)
    Path(job["probe"] + ".finished").write_text("should not happen")


def test_running_cancel_stops_real_process_before_later_work(setup_jobs, tmp_path):
    _, store, _, client, peer = setup_jobs
    job_id = submit(client)
    job = store.claim()
    job["probe"] = str(tmp_path / "child")

    def cancel_after_start():
        deadline = time.monotonic() + 10
        while not Path(job["probe"]).exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        peer.post(f"/screen/jobs/{job_id}/cancel")

    thread = threading.Thread(target=cancel_after_start)
    thread.start()
    target = import_module("services.rag_workflow.tests.test_jobs").blocked_child
    process_job(store, job, target=target, timeout=12)
    thread.join()
    assert Path(job["probe"]).exists()
    assert not Path(job["probe"] + ".finished").exists()
    assert store.get(job_id)["status"] == "cancelled"


def test_execution_timeout_stops_real_process(setup_jobs, tmp_path):
    _, store, _, client, _ = setup_jobs
    job_id = submit(client)
    job = store.claim()
    job["probe"] = str(tmp_path / "child")
    target = import_module("services.rag_workflow.tests.test_jobs").blocked_child
    process_job(store, job, target=target, timeout=0.5)
    assert store.get(job_id)["status"] == "failed"
    assert store.get(job_id)["error"]["code"] == "JOB_TIMEOUT"
    assert not Path(job["probe"] + ".finished").exists()
