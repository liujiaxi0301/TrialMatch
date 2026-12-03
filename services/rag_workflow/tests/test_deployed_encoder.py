"""A shared deployment configuration overrides only fine-tuned model selection."""

import json
from dataclasses import asdict

import pytest

from services.rag_workflow.config import Settings
from services.rag_workflow.data import DataStore
from services.rag_workflow.encoders import (
    active_encoder,
    ENCODERS,
    DEFAULT_FINETUNED,
    selection_path,
)
from services.rag_workflow.index import VectorIndex
from services.rag_workflow.index_switching import selection_status
from services.rag_workflow.providers import ProviderError


def test_configured_encoder_is_shared_and_gemini_is_unchanged(tmp_path, monkeypatch):
    release = {"encoder": asdict(ENCODERS[DEFAULT_FINETUNED])}
    entry = release["encoder"]
    entry["name"] = "approved-new-model"
    path = tmp_path / "encoder.json"
    path.write_text(json.dumps(entry))
    monkeypatch.setenv("FINETUNED_ENCODER_FILE", str(path))
    first, second = Settings(artifacts=tmp_path / "pod1"), Settings(artifacts=tmp_path / "pod2")
    assert active_encoder(first) == active_encoder(second)
    assert (
        first.for_retrieval("finetuned").embedding_checkpoint_sha256 == entry["checkpoint_sha256"]
    )
    assert first.for_retrieval("gemini").embedding_provider == "gemini"


@pytest.mark.parametrize(
    "key,value",
    [
        ("evaluated", False),
        ("dimension", 256),
        ("checkpoint_sha256", "bad"),
        ("revision", "latest"),
    ],
)
def test_invalid_deployed_encoder_fails_instead_of_falling_back(tmp_path, monkeypatch, key, value):
    entry = {"encoder": asdict(ENCODERS[DEFAULT_FINETUNED])}["encoder"]
    entry[key] = value
    path = tmp_path / "encoder.json"
    path.write_text(json.dumps(entry))
    monkeypatch.setenv("FINETUNED_ENCODER_FILE", str(path))
    with pytest.raises(ProviderError, match="Invalid deployed encoder"):
        active_encoder(Settings(artifacts=tmp_path))


def test_status_reports_deployed_checkpoint_instead_of_local_selection(tmp_path, monkeypatch):
    entry = asdict(ENCODERS[DEFAULT_FINETUNED])
    entry.update(
        name="approved-ms5-checkpoint",
        checkpoint="gs://test-bucket/approved/model",
        checkpoint_sha256="a" * 64,
    )
    path = tmp_path / "encoder.json"
    path.write_text(json.dumps(entry))
    monkeypatch.setenv("FINETUNED_ENCODER_FILE", str(path))
    settings = Settings(artifacts=tmp_path / "artifacts", chroma_host="", mode="offline")
    # A local record has no authority over an immutable deployment manifest.
    local = selection_path(settings)
    local.parent.mkdir(parents=True)
    local.write_text("stale local selection")
    store = DataStore(settings)
    manifest = store.manifest()
    expected = VectorIndex(settings.for_retrieval("finetuned"), store, manifest).version

    status = selection_status(settings, store, manifest)

    assert status["source"] == "manifest"
    assert status["active"] == {
        "name": entry["name"],
        "evaluated": True,
        "checkpoint_sha256": entry["checkpoint_sha256"],
        "index_version": expected,
        "index_status": "INDEX_NOT_READY",
    }
    assert status["selection_record"] is None
    assert status["previous"] is None
    assert local.read_text() == "stale local selection"
