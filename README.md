# TrialMatch

**Team Orange Chicken | Harvard AC215 · Fall 2026**

TrialMatch is an explainable clinical-trial discovery and preliminary eligibility-screening application. Given a synthetic patient and a question, it retrieves candidate trials, assesses individual eligibility criteria against documented patient facts, and shows the evidence behind each judgment. Reviewers can add their own assessments and export a review without altering the system's original output.

**Important:** This is a course project using synthetic patient data. It is **not clinically validated** and must not be used to make enrollment or treatment decisions.

[Hosted demonstration (HTTP; synthetic data only)](http://8.233.3.109) · [API documentation](http://8.233.3.109/docs) · [Deployment validation](docs/ms5/VALIDATION.md)

## How It Works

1. **Find trials:** Combine keyword (BM25) and meaning-based retrieval. Live mode offers Gemini embeddings or a fine-tuned biomedical encoder.
2. **Check criteria:** Apply numerical/date rules and Gemini-based interpretation where appropriate; validate that cited patient evidence supports each definite judgment.
3. **Review evidence:** Show MET, NOT_MET, or UNKNOWN at the criterion level, with traceable supporting facts. A reviewer can inspect sources, annotate decisions, and export results.

Offline mode uses the included dataset, BM25 retrieval, and rule-based screening without Google Cloud access. Live mode enables model-backed retrieval and assessment.

## Repository Structure

| Directory | Responsibility |
| --- | --- |
| `services/trial_ingestion/` | ClinicalTrials.gov ingestion, normalization, and criteria parsing |
| `services/patient_processing/` | Conversion of synthetic Synthea FHIR records into patient facts |
| `services/rag_workflow/` | Retrieval, criterion assessment, evidence checks, and job processing |
| `services/frontend/` | Web interface, review interactions, and frontend tests |
| `docker/`, `deployment/` | Service containers, local Compose, GKE, Kubernetes, Pulumi, and release tooling |
| `cloud/` | Data, training, and evaluation workflows on Google Cloud / Vertex AI |
| `evaluation/`, `docs/` | Reproducible benchmarks, design documents, testing, and operational guides |

## Prerequisites

- **Local offline use:** Docker with Compose v2, `make`, and internet access for the first container build. No Google credentials, local Python, or Node.js installation is required.
- **Live model-backed screening:** The above, plus Google Cloud CLI (`gcloud`), Vertex AI access, and permission to read the project's DVC/model storage.
- **GKE deployment:** Docker, Git, an authorized Google Cloud identity, and access to the project's deployment resources. The [deployment guide](docs/ms5/DEPLOYMENT.md) specifies the required setup and permissions.

Never commit credentials, `.env` files, or patient information from real individuals.

## Local Setup

```bash
git clone https://github.com/liujiaxi0301/TrialMatch.git
cd TrialMatch
make up
```

Open **http://localhost:8080**. Docker Compose starts the frontend, API, screening worker, Redis, Chroma, and data-validation service. The first run may take longer while images are built.

```bash
make down       # Stop containers; preserve local database volumes
make check      # Lint, formatting, backend coverage, and frontend unit checks
make ci         # Run the fuller local CI/integration workflow
```

See [local setup and troubleshooting](docs/ms4/INFRASTRUCTURE.md) for ports, dependencies, persistence, and developer tooling.

## Usage and Example

1. In the browser, **select a synthetic patient** and enter a question such as: *Which type 2 diabetes trials may suit this patient?*
2. Select the number of candidate trials and click **Run screening**. The asynchronous job displays its status and can be cancelled.
3. Open a candidate trial to examine each inclusion or exclusion criterion, its judgment, and linked patient evidence. **UNKNOWN** means the available facts do not justify a definite decision.
4. Add a separate human review with a reason, inspect original records, and export the review. The system's judgments remain visible.

**API example** (after `make up`):

```bash
curl -X POST http://localhost:8080/screen/jobs \
  -H 'Content-Type: application/json' \
  -d '{"patient_id":"060e72d3-912e-55cd-0c92-5faa6cb7a6db","question":"Which type 2 diabetes trials may suit this patient?","top_k":3}'
```

The API returns **HTTP 202** with a job ID. Check `GET /screen/jobs/{job_id}` for progress and results; `POST /screen/jobs/{job_id}/cancel` requests cancellation. See the [complete API contract](docs/ms4/API_CONTRACT.md).

### Live Screening

For Gemini or fine-tuned biomedical retrieval, authenticate with `gcloud auth application-default login`, place the generated application-default credentials in `secrets/google-credentials.json`, copy `.env.example` to `.env`, set `GCP_PROJECT=trialmatch-ac215-yixiao`, then run:

```bash
make live
```

Choose **Gemini** or **Fine-tuned BioClinical** under Retrieval. Both use hybrid search; Gemini remains responsible for language-model criterion assessment. The first run may download a model and initialize its index. The account must have the project-specific access described above. See [index versions and rollback](services/rag_workflow/INDEX_VERSIONING.md).

## Deployment

The MS5 application uses **Google Kubernetes Engine (GKE)** with separate frontend, API, worker, Redis, and Chroma components. Pulumi manages infrastructure; GitHub Actions runs checks before a configured `main`-branch release and uses performance gates for model updates.

After configuring authorized Google Cloud credentials, the documented deployment flow is:

```bash
bash deployment/docker-shell.sh bash deployment/scripts/check.sh
bash deployment/docker-shell.sh bash deployment/scripts/infra.sh preview
bash deployment/docker-shell.sh bash deployment/scripts/infra.sh up --yes
bash deployment/docker-shell.sh bash deployment/scripts/release.sh bootstrap
```

**Cloud provisioning can incur costs.** Read the [full GKE deployment, verification, and rollback guide](docs/ms5/DEPLOYMENT.md) before running these commands. See [MS5 validation evidence](docs/ms5/VALIDATION.md) for what has actually been tested; the presence of an automated release workflow does not itself prove a successful deployment from `main`.

## Testing and Evaluation

```bash
make coverage    # Backend/API tests and the 70% line-coverage gate
make frontend-unit
make e2e         # Browser tests; start the local app first with make up
```

The repository includes Python and JavaScript tests, browser end-to-end checks, data/provenance validation, and model evaluation. Benchmarks use fixed development datasets and **do not establish clinical accuracy**. See [test documentation](docs/ms4/TEST_DOCUMENTATION.md), [screening quality comparison](evaluation/ms4/README.md), and [MS5 technical validation](docs/ms5/VALIDATION.md).

## Known Issues and Limitations

- **No clinical validation:** Results require qualified human review; they cannot confirm eligibility or predict enrollment.
- **Limited, historical data:** The standard example uses **25 synthetic patients** and **50 trials** from a historical ClinicalTrials.gov snapshot, not an up-to-date registry-wide search.
- **Missing or ambiguous records:** Criteria may remain **UNKNOWN**; absence of documentation must not be interpreted as evidence that a condition is absent.
- **Model and infrastructure dependencies:** Live screening requires authorized cloud/model access and can take minutes. Queue wait and execution have separate five-minute limits; cancelling a job cannot recall a Gemini request already submitted.
- **Nonproduction deployment:** The documented public demonstration uses **HTTP** and must never receive private patient information. A single GKE node and single Chroma replica do not provide production-level high availability.

## Further Documentation

| Topic | Reference |
| --- | --- |
| System architecture and reviewer workflow | [Application design](docs/ms4/APPLICATION_DESIGN.md) |
| Local environment, CI, and troubleshooting | [Infrastructure guide](docs/ms4/INFRASTRUCTURE.md) |
| API endpoints, job states, and errors | [API contract](docs/ms4/API_CONTRACT.md) |
| Trial and patient data | [Trial ingestion](services/trial_ingestion/README.md) · [Patient processing](services/patient_processing/README.md) |
| Cloud training and model configuration | [Cloud workflow](cloud/README.md) · [Training guide](docs/training/README.md) |
| MS5 deployment and verification | [Deployment](docs/ms5/DEPLOYMENT.md) · [Validation](docs/ms5/VALIDATION.md) |
| Historical deployment | [Earlier Cloud Run / VM runbook](docs/legacy/CLOUD_RUN.md) |

Earlier milestone snapshots remain available on the [`milestone3`](https://github.com/liujiaxi0301/TrialMatch/tree/milestone3) and [`milestone4`](https://github.com/liujiaxi0301/TrialMatch/tree/milestone4) branches.
