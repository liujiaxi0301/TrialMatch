# Earlier Cloud Run / VM Deployment (Historical)

> **Archived instructions.** This describes the earlier Cloud Run and Chroma VM configuration. The current MS5 application uses a Redis-backed asynchronous worker and should be deployed with the [GKE guide](../ms5/DEPLOYMENT.md). The old single-service Cloud Run deployment does **not** provide the complete current browser workflow.

Project: `trialmatch-ac215-yixiao`. Region: `us-east1`. Configuration: `cloud/config.env`.

The historical application used a public Cloud Run API/page and a private Chroma VM with a persistent data disk. Cloud Run was configured with 2 vCPUs, 4 GiB memory, zero minimum instances, and one maximum instance. Chroma was reachable only from the TrialMatch subnet. Storage buckets and cloud administration were private; cloud services used attached service accounts.

The historical [Cloud Run application](https://trialmatch-15733748057.us-east1.run.app) may no longer support current screening flows or remain available.

## Historical Setup and Deployment

These are retained for reference, **not** recommended for deploying the final MS5 application. The original workflow required Docker, the Google Cloud CLI, Python 3, authorized Google Cloud access, and locally configured application-default credentials.

```bash
gcloud auth login
bash cloud/setup.sh
make live
bash cloud/deploy.sh build
bash cloud/deploy.sh publish
bash cloud/deploy.sh database
bash cloud/deploy.sh pipeline
bash cloud/deploy.sh app
```

`cloud/setup.sh` created project resources. The old release workflow tracked image digests and input hashes; full deployment required a successful matching pipeline. The data pipeline restored raw data with DVC, processed and validated it, and produced BM25/Gemini rankings. Refer to the [cloud workflow guide](../../cloud/README.md) for the pipeline details and compilation mode.

For an application-only change, the historical runbook used the release target's API image:

```bash
API_IMAGE=$(python3 -c 'import json; print(json.load(open("artifacts/cloud/release_target.json"))["api_image"])')
gcloud run services update trialmatch --project=trialmatch-ac215-yixiao \
  --region=us-east1 --image="$API_IMAGE" --cpu=2 --memory=4Gi
```

The legacy Chroma VM incurred costs while running. It could be stopped with:

```bash
gcloud compute instances stop trialmatch-chroma --zone=us-east1-b \
  --project=trialmatch-ac215-yixiao
```

The VM would need to be restarted before using that historical service again. **Do not follow this archived workflow without checking current cloud state, permissions, costs, and compatibility.**
