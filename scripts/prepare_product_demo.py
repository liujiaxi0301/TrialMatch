"""Prepare an isolated fictional patient; keep the original trial corpus unchanged."""

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "services/rag_workflow/examples"
QUESTION = "Find studies on biomarkers that predict heart failure in people with type 2 diabetes."


def prepare(output=ROOT / "artifacts/product-demo"):
    patient = json.loads((EXAMPLES / "product_demo/patient.json").read_text())
    manifest = json.loads((EXAMPLES / "demo_manifest.json").read_text())
    output.mkdir(parents=True, exist_ok=True)
    content = (json.dumps(patient) + "\n").encode()
    (output / "patients.jsonl").write_bytes(content)
    manifest.update(
        patient_ids=[patient["patient_id"]],
        demo_patient_ids=[patient["patient_id"]],
        patient_reference_dates=[patient["reference_date"]],
        product_demo={"question": QUESTION, "top_k": 1},
    )
    manifest["source_sha256"]["patients"] = hashlib.sha256(content).hexdigest()
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Prepared {patient['patient_id']} with the original 50-trial search corpus.")


if __name__ == "__main__":
    prepare()
