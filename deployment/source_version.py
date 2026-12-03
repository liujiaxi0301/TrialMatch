"""Fingerprint deployment inputs, including uncommitted edits; never hash credentials."""

import hashlib
from pathlib import Path


def source_version(root=Path(".")):
    digest = hashlib.sha256()
    for folder in ("cloud", "docker", "services", "evaluation"):
        for path in sorted((root / folder).rglob("*")):
            relative = path.relative_to(root).as_posix()
            if not path.is_file() or any(
                part.startswith(".") or part in {"node_modules", "__pycache__", "artifacts"}
                for part in path.relative_to(root).parts
            ):
                continue
            # DVC pointers define these bytes; a restored cache must not change the build tag.
            if relative == "services/rag_workflow/index_snapshots/current.json" or (
                relative.startswith("services/trial_ingestion/data/raw/") and path.suffix == ".json"
            ):
                continue
            digest.update(str(path.relative_to(root)).encode() + b"\0" + path.read_bytes())
    digest.update((root / "prepare_data.py").read_bytes())
    return digest.hexdigest()[:20]


if __name__ == "__main__":
    print(source_version())
