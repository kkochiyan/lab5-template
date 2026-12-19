"""Start one JIT runner for a reviewed, queued deployment of the current master."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import time

REPO = "kkochiyan/lab5-template"
DEPLOY_JOB = "Deploy to Yandex Cloud"
TEMPLATE = Path(__file__).with_name("runner-job.yaml.tpl")


def github(path, body=None):
    cmd = ["gh", "api", "--hostname", "github.com", f"repos/{REPO}/{path}"]
    if body is not None:
        cmd += ["--method", "POST", "--input", "-"]
    data = json.dumps(body).encode() if body is not None else None
    return json.loads(subprocess.check_output(cmd, input=data, timeout=30))


def check_run(run_id):
    path = f"actions/runs/{run_id}"
    run = github(path)
    if not (run["event"] == "push"
            and run["head_branch"] == "master"
            and run["head_repository"]["full_name"] == REPO
            and run["name"] == "GitHub Classroom Workflow"
            and run["path"] == ".github/workflows/classroom.yml"
            and run["head_sha"] == github("commits/master")["sha"]):
        raise SystemExit("Expected the current master push to GitHub Classroom Workflow")

    attempt = int(run["run_attempt"])
    label = f"lab5-{run_id}-{attempt}"
    jobs = github(f"{path}/attempts/{attempt}/jobs")["jobs"]
    if not any(job["name"] == DEPLOY_JOB and job["status"] == "queued"
               and job["labels"] == [label] for job in jobs):
        raise SystemExit(f"{DEPLOY_JOB} must be queued for {label}")
    return label


def wait_for_runner(kube, uid):
    # Match the Job we created, even if a previous attempt left a Pod behind.
    cmd = kube + ["get", "pods", "-l", f"batch.kubernetes.io/controller-uid={uid}", "-o", "json"]
    for _ in range(60):
        for pod in json.loads(subprocess.check_output(cmd))["items"]:
            status = pod["status"]
            if status["phase"] in ("Succeeded", "Failed"):
                raise SystemExit("Runner exited before registration")
            if any(c["type"] == "Ready" and c["status"] == "True"
                   for c in status.get("conditions", [])):
                return pod["metadata"]["name"]
        time.sleep(2)
    raise SystemExit("Runner pod did not become ready")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id", type=int)
    parser.add_argument("--context", default="yc-rsoi-lab5", help="kubectl context for the lab cluster")
    args = parser.parse_args()
    config = os.environ.get("LAB5_KUBECONFIG", str(Path.home() / ".kube/rsoi-lab5.yaml"))
    kube = ["kubectl", "--kubeconfig", config, "--context", args.context, "-n", "rsoi-lab5"]
    name = check_run(args.run_id)
    manifest = TEMPLATE.read_text(encoding="utf-8").replace("RUNNER_NAME", name)
    uid = subprocess.check_output(
        kube + ["create", "-f", "-", "-o", "jsonpath={.metadata.uid}"],
        input=manifest, text=True,
    )
    try:
        pod = wait_for_runner(kube, uid)
        if check_run(args.run_id) != name:
            raise SystemExit("Workflow attempt changed during startup")
        jit = github("actions/runners/generate-jitconfig", {
            "name": name, "runner_group_id": 1, "labels": [name], "work_folder": "_work",
        })
        # Send registration over stdin to the FIFO. Keep it out of the Job and logs.
        subprocess.run(
            kube + ["exec", "-i", pod, "--", "sh", "-c", "test -p /tmp/jit && cat > /tmp/jit"],
            input=jit["encoded_jit_config"] + "\n", text=True, check=True, timeout=30,
        )
    except BaseException:
        subprocess.run(kube + ["delete", "job", name, "--wait=false"], check=False)
        raise
    print(f"One-shot runner started for {name}")


if __name__ == "__main__":
    main()
