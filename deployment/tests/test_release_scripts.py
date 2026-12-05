"""Exercise deployment failure handling without a cluster or cloud credentials."""

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def write(path, content, executable=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    if executable:
        path.chmod(0o755)


def script_copy(root, name):
    path = root / "deployment/scripts" / name
    write(
        path,
        (ROOT / "deployment/scripts" / name)
        .read_text()
        .replace("cd /workspace", f"cd {shlex.quote(str(root))}"),
    )
    return path


def execute(root, script, *args, **env):
    return subprocess.run(
        ["bash", str(script), *args],
        env={**os.environ, "PATH": f"{root / 'bin'}:{os.environ['PATH']}", **env},
        capture_output=True,
        text=True,
        timeout=15,
    )


@pytest.mark.parametrize(
    "previous_release,previous_worker,retiring_pod",
    [(True, True, True), (True, False, False), (False, False, False)],
)
def test_failed_rollout_restores_previous_app_or_removes_first_candidate(
    tmp_path, previous_release, previous_worker, retiring_pod
):
    script = script_copy(tmp_path, "deploy.sh")
    (tmp_path / "artifacts/deployment").mkdir(parents=True)
    write(tmp_path / "deployment/render.py", "")
    write(tmp_path / "bin/gcloud", "#!/bin/sh\nexit 0\n", executable=True)
    previous = [
        {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": {"name": "rag-api", "resourceVersion": "old-version"},
            "spec": {"template": {"spec": {"containers": [{"image": "approved"}]}}},
        }
    ]
    if previous_worker:
        previous.append({**previous[0], "metadata": {"name": "rag-worker"}})
    write(tmp_path / "previous-input.json", json.dumps(previous if previous_release else []))
    # Use the real deployment shapes, including frontend and the shared worker image.
    manifests = []
    for name in ("api.yaml", "worker.yaml", "frontend.yaml"):
        manifests.extend(yaml.safe_load_all((ROOT / "deployment/k8s/base" / name).read_text()))
    write(tmp_path / "rendered-input.yaml", yaml.safe_dump_all(manifests))
    pods = [{"metadata": {"name": "rag-api-current"}}]
    if retiring_pod:
        pods.append({"metadata": {"name": "rag-api-old", "deletionTimestamp": "now"}})
    write(tmp_path / "pods-input.json", json.dumps(pods if previous_release else []))
    write(
        tmp_path / "bin/kubectl",
        f"#!{sys.executable}\n"
        + """
import json, sys
from pathlib import Path
args=sys.argv[1:]
with open('calls.log', 'a') as log:
    log.write(' '.join(args)+'\\n')
if 'kustomize' in args:
    print(Path('rendered-input.yaml').read_text())
elif '-o' in args and 'json' in args:
    print(json.dumps({'apiVersion':'v1','kind':'List',
        'items':json.loads(Path('pods-input.json' if 'pods' in args else 'previous-input.json').read_text())}))
elif args[:2] == ['apply','-f'] and args[2].endswith('previous.json'):
    Path('restored.json').write_text(Path(args[2]).read_text())
elif 'create' in args:
    print('job.batch/prepare-test')
elif 'gateway/public' in args:
    sys.exit(7)
""",
        executable=True,
    )
    result = execute(tmp_path, script)
    assert result.returncode == 7, result.stdout + result.stderr
    calls = (tmp_path / "calls.log").read_text()
    backend_apply = calls.index("apply -f artifacts/deployment/backend.yaml")
    api_ready = calls.index("rollout status deployment/rag-api --timeout=900s")
    worker_ready = calls.index("rollout status deployment/rag-worker --timeout=900s")
    frontend_apply = calls.index("apply -f artifacts/deployment/app.yaml")
    assert backend_apply < api_ready < worker_ready < frontend_apply
    if retiring_pod:
        retired = calls.index("wait --for=delete pod/rag-api-old --timeout=360s")
        assert worker_ready < retired < frontend_apply
    else:
        assert "wait --for=delete" not in calls
    assert "wait --for=delete pod/rag-api-current" not in calls
    backend = list(yaml.safe_load_all((tmp_path / "artifacts/deployment/backend.yaml").read_text()))
    assert not any(
        item["kind"] == "Deployment" and item["metadata"]["name"] == "frontend" for item in backend
    )
    api = next(
        item
        for item in backend
        if item["kind"] == "Deployment" and item["metadata"]["name"] == "rag-api"
    )
    assert api["spec"]["template"]["spec"]["containers"][0]["command"] == [
        "python",
        "-m",
        "cloud.tasks",
        "serve",
    ]
    if previous_release:
        restored = json.loads((tmp_path / "restored.json").read_text())["items"]
        assert restored[0]["spec"] == previous[0]["spec"]
        assert "resourceVersion" not in restored[0]["metadata"]
        assert "delete deployment rag-api" not in calls
        if previous_worker:
            assert "rollout status deployment/rag-worker --timeout=900s" in calls
            assert "delete deployment rag-worker" not in calls
        else:
            assert "delete deployment rag-worker --ignore-not-found" in calls
    else:
        assert "delete deployment rag-api frontend rag-worker --ignore-not-found" in calls
        assert not (tmp_path / "restored.json").exists()


@pytest.mark.parametrize("deploy_exit", [0, 9])
def test_bootstrap_publishes_active_pointer_only_after_verified_deployment(tmp_path, deploy_exit):
    script = script_copy(tmp_path, "release.sh")
    write(tmp_path / "deployment/scripts/build-images.sh", "echo build >> calls.log\n")
    write(
        tmp_path / "deployment/scripts/deploy.sh", 'echo deploy >> calls.log\nexit "$DEPLOY_EXIT"\n'
    )
    write(tmp_path / "bin/gcloud", '#!/bin/sh\nprintf "%s\\n" "$*" >> calls.log\n', executable=True)
    result = execute(tmp_path, script, "bootstrap", DEPLOY_EXIT=str(deploy_exit))
    assert result.returncode == deploy_exit, result.stdout + result.stderr
    calls = (tmp_path / "calls.log").read_text().splitlines()
    assert calls[:2] == ["build", "deploy"]
    if deploy_exit:
        assert calls == ["build", "deploy"]
    else:
        assert calls[2] == (
            "storage cp deployment/release.json "
            "gs://trialmatch-ac215-yixiao-ms3/ms5/active-release.json"
        )
