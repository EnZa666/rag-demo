"""scripts/deploy.ps1 (PER-44): stops on failure, deploys only this build's digest.

Runs the real script with PowerShell (powershell.exe on Windows, pwsh elsewhere)
against a throwaway git origin and a FAKE gcloud on the PATH that logs every
call. Nothing here talks to Google Cloud: the "deploy" is the fake answering 0.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

REPO = Path(__file__).parent.parent
SCRIPT = REPO / "scripts" / "deploy.ps1"

POWERSHELL = shutil.which("pwsh") or shutil.which("powershell")
GIT = shutil.which("git")
pytestmark = pytest.mark.skipif(
    POWERSHELL is None or GIT is None, reason="needs PowerShell and git"
)

PROJECT = "demo-project-123"
IMAGE = f"us-central1-docker.pkg.dev/{PROJECT}/rag-demo/app"
BUILD_ID = "0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a5b"
NEW_DIGEST = "sha256:" + "a" * 64
OLD_DIGEST = "sha256:" + "b" * 64  # what `builds list --limit=1` would wrongly give
OLD_REV, NEW_REV = "rag-demo-00013-gm2", "rag-demo-00014-new"
# Older images left in the registry by earlier deploys (PER-58 cleanup).
STALE_DIGESTS = ["sha256:" + "c" * 64, "sha256:" + "d" * 64]
SOURCE_BUCKET = f"{PROJECT}_cloudbuild"
SOURCE_OBJECT = "source/1796030148.144197-80ba8fb15e174157898e529c133bbe2e.tgz"
SECRET = "ENV-VALUE-THAT-MUST-NEVER-BE-PRINTED"

# The fake gcloud. Scenario and call log are files named by env vars; the
# answers depend on whether `run deploy` has been called yet.
FAKE_GCLOUD = r'''
import json, os, sys
args = sys.argv[1:]
scenario = json.load(open(os.environ["FAKE_GCLOUD_SCENARIO"], encoding="utf-8"))
log_path = os.environ["FAKE_GCLOUD_LOG"]
calls = []
if os.path.exists(log_path):
    calls = [json.loads(l) for l in open(log_path, encoding="utf-8") if l.strip()]
with open(log_path, "a", encoding="utf-8") as f:
    f.write(json.dumps(args) + "\n")
deployed = any(c[:2] == ["run", "deploy"] for c in calls)
fmt = next((a.split("=", 1)[1] for a in args if a.startswith("--format=")), None)

def out(text):
    sys.stdout.write(text + "\n")
    sys.exit(0)

if args[:2] == ["auth", "list"]:
    out("owner@example.com")
if args[:3] == ["config", "get-value", "project"]:
    out(scenario["project"])
if args[:3] in (["run", "services", "describe"], ["run", "revisions", "describe"]) and fmt is None:
    out("env: " + scenario["secret"])  # what a bare describe would leak
if args[:3] == ["run", "services", "describe"]:
    after = deployed and scenario["new_revision"]
    if fmt == "value(status.latestReadyRevisionName)":
        out(scenario["new_rev"] if after else scenario["old_rev"])
    if fmt == "value(status.url)":
        out(scenario["url"])
    if fmt == "json(status.traffic)":
        rev = scenario["traffic_rev"] or (scenario["new_rev"] if after else scenario["old_rev"])
        out(json.dumps({"status": {"traffic": [{"revisionName": rev, "percent": 100}]}}))
if args[:3] == ["run", "revisions", "describe"]:
    out(scenario["image"] + "@" + scenario["digest"])
if args[:2] == ["builds", "submit"]:
    if scenario["submit_exit"]:
        sys.stderr.write("ERROR: (gcloud.builds.submit) upload failed\n")
        sys.exit(scenario["submit_exit"])
    sys.stderr.write("Created [https://cloudbuild.googleapis.com/v1/x].\n")
    out(scenario["build_id"])
if args[:2] == ["builds", "describe"]:
    if args[2] != scenario["build_id"]:
        sys.exit(9)
    if fmt == "value(logUrl)":
        out("https://console.cloud.google.com/cloud-build/builds/" + scenario["build_id"])
    if fmt == "value(status)":
        n = sum(1 for c in calls if c[:2] == ["builds", "describe"] and "--format=value(status)" in c)
        statuses = scenario["statuses"]
        out(statuses[min(n, len(statuses) - 1)])
    if fmt == "json(results.images,substitutions)":
        out(json.dumps({
            "results": {"images": [{"name": scenario["image"] + ":latest", "digest": scenario["digest"]}]},
            "substitutions": {"_BUILD_COMMIT": scenario["built_commit"] or scenario["head"]},
        }))
    if fmt == "json(source.storageSource)":
        out(json.dumps({"source": {"storageSource": {
            "bucket": scenario["source_bucket"], "object": scenario["source_object"]}}}))
if args[:2] == ["builds", "list"]:
    out(scenario["old_digest"])  # the trap the script must never use
if args[:2] == ["run", "deploy"]:
    sys.exit(scenario["deploy_exit"])
if args[:2] == ["storage", "rm"]:
    sys.exit(scenario["storage_rm_exit"])
if args[:3] == ["artifacts", "versions", "list"]:
    out("\n".join(scenario["registry"]))
if args[:3] == ["artifacts", "versions", "delete"]:
    if args[3] in scenario["already_deleted"]:
        sys.stderr.write('ERROR: (gcloud.artifacts.versions.delete) {"code": 5, '
                         '"message": "Version x was not found."}\n')
        sys.exit(1)
    if scenario["repo_missing"]:
        sys.stderr.write("ERROR: (gcloud.artifacts.versions.delete) Repository rag-demo was not found.\n")
        sys.exit(1)
    if scenario["image_delete_exit"]:
        sys.stderr.write("ERROR: (gcloud.artifacts.versions.delete) boom\n")
    else:
        sys.stderr.write("Deleted version [%s].\n" % args[3])
    sys.exit(scenario["image_delete_exit"])
sys.stderr.write("fake gcloud: unexpected call %r\n" % (args,))
sys.exit(3)
'''


def _git(cwd: Path, *args: str) -> str:
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
    return subprocess.run([GIT, *args], cwd=cwd, env=env, check=True, capture_output=True,
                          text=True).stdout.strip()


def _has_gcloud(folder: Path) -> bool:
    names = ("gcloud", "gcloud.cmd", "gcloud.exe", "gcloud.ps1", "gcloud.bat")
    try:
        return any((folder / n).exists() for n in names)
    except OSError:
        return False


class HealthServer:
    """Local stand-in for the service's GET /health."""

    def __init__(self) -> None:
        self.commit = "unknown"
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                body = json.dumps({"status": "ok", "db": "ok", "commit": owner.commit,
                                   "retrieval": {"top_k": 12}}).encode()
                self.send_response(200 if self.path == "/health" else 404)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


class Env:
    def __init__(self, tmp: Path, health: HealthServer) -> None:
        self.tmp = tmp
        self.health = health
        self.origin = tmp / "origin.git"
        self.clone = tmp / "clone"
        self.bin = tmp / "bin"
        self.log = tmp / "gcloud-calls.jsonl"
        self.scenario_path = tmp / "scenario.json"
        _git(tmp, "init", "--quiet", "--bare", "-b", "master", str(self.origin))
        _git(tmp, "clone", "--quiet", str(self.origin), str(self.clone))
        _git(self.clone, "checkout", "--quiet", "-B", "master")
        (self.clone / "scripts").mkdir()
        shutil.copy(SCRIPT, self.clone / "scripts" / "deploy.ps1")
        shutil.copy(REPO / "cloudbuild.yaml", self.clone / "cloudbuild.yaml")
        _git(self.clone, "add", ".")
        _git(self.clone, "commit", "--quiet", "-m", "init")
        _git(self.clone, "push", "--quiet", "origin", "master")
        self.head = _git(self.clone, "rev-parse", "HEAD")
        self.scenario = {
            "project": PROJECT, "image": IMAGE, "build_id": BUILD_ID, "digest": NEW_DIGEST,
            "old_digest": OLD_DIGEST, "old_rev": OLD_REV, "new_rev": NEW_REV,
            "new_revision": True, "traffic_rev": None, "url": health.url, "secret": SECRET,
            "statuses": ["QUEUED", "WORKING", "SUCCESS"], "submit_exit": 0, "deploy_exit": 0,
            "head": self.head, "built_commit": None,
            "source_bucket": SOURCE_BUCKET, "source_object": SOURCE_OBJECT, "storage_rm_exit": 0,
            "registry": [STALE_DIGESTS[0], NEW_DIGEST, STALE_DIGESTS[1]], "image_delete_exit": 0,
            "already_deleted": [], "repo_missing": False,
        }

    def install_fake_gcloud(self) -> None:
        self.bin.mkdir(exist_ok=True)
        fake = self.tmp / "fake_gcloud.py"
        fake.write_text(FAKE_GCLOUD, encoding="utf-8")
        if os.name == "nt":
            (self.bin / "gcloud.cmd").write_text(
                f'@"{sys.executable}" "{fake}" %*\r\n@exit /b %ERRORLEVEL%\r\n', encoding="utf-8"
            )
        else:
            wrapper = self.bin / "gcloud"
            wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n', encoding="utf-8")
            wrapper.chmod(0o755)

    def run(self, *args: str, with_gcloud: bool = True):
        self.bin.mkdir(exist_ok=True)
        if with_gcloud:
            # The fake first, then this machine's PATH minus the folders that hold
            # a real gcloud (git's own folder stays: on Linux runners it is
            # /usr/bin, next to gcloud; the fake still comes first).
            self.install_fake_gcloud()
            git_dir = Path(GIT).parent
            dirs = [str(self.bin)] + [
                d for d in os.environ.get("PATH", "").split(os.pathsep)
                if d and (Path(d) == git_dir or not _has_gcloud(Path(d)))
            ]
        else:
            # No gcloud and no git at all: only the OS folders PowerShell needs.
            dirs = [str(self.bin)]
            if os.name == "nt":
                root = os.environ.get("SystemRoot", r"C:\Windows")
                dirs += [os.path.join(root, "System32"), root]
        self.scenario_path.write_text(json.dumps(self.scenario), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("CLOUDSDK")}
        # Even a real gcloud reached by mistake has no account or project here.
        (self.tmp / "gcloud-config").mkdir(exist_ok=True)
        env.update(PATH=os.pathsep.join(dirs), FAKE_GCLOUD_LOG=str(self.log),
                   FAKE_GCLOUD_SCENARIO=str(self.scenario_path),
                   CLOUDSDK_CONFIG=str(self.tmp / "gcloud-config"))
        cmd = [POWERSHELL, "-NoProfile", "-NonInteractive"]
        if os.name == "nt":
            cmd += ["-ExecutionPolicy", "Bypass"]
        cmd += ["-File", str(self.clone / "scripts" / "deploy.ps1"), "-PollSeconds", "0",
                "-HealthTimeoutSeconds", "3", *args]
        proc = subprocess.run(cmd, cwd=self.tmp, env=env, capture_output=True, text=True,
                              timeout=180)
        return proc

    def calls(self) -> list[list[str]]:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()
                if line.strip()]

    def called(self, *prefix: str) -> bool:
        return any(c[: len(prefix)] == list(prefix) for c in self.calls())


@pytest.fixture
def env(tmp_path):
    health = HealthServer()
    try:
        yield Env(tmp_path, health)
    finally:
        health.close()


def _output(proc) -> str:
    return proc.stdout + proc.stderr


def _assert_nothing_built(env: Env) -> None:
    assert not env.called("builds", "submit")
    assert not env.called("run", "deploy")
    _assert_nothing_deleted(env)


def _assert_nothing_deleted(env: Env) -> None:
    assert not env.called("storage", "rm")
    assert not env.called("artifacts", "versions", "delete")


REPO_ARGS = ["--package=app", "--repository=rag-demo", "--location=us-central1"]


def _image_deletes(env: Env) -> list[list[str]]:
    return [c for c in env.calls() if c[:3] == ["artifacts", "versions", "delete"]]


def _assert_never_unsafe(env: Env, proc) -> None:
    """Never builds list, never a describe that prints env values, never a secret."""
    assert not env.called("builds", "list")
    for call in env.calls():
        if call[:3] in (["run", "services", "describe"], ["run", "revisions", "describe"]):
            assert any(a.startswith("--format=") for a in call), call
        if call[:2] == ["run", "deploy"]:
            assert not any("env" in a for a in call), call
    assert SECRET not in _output(proc)


# ── Failure paths: nothing is built or deployed ──────────────────────────────


def test_gcloud_missing_stops_before_anything(env):
    proc = env.run(with_gcloud=False)
    assert proc.returncode != 0
    assert "gcloud is not on the PATH, so nothing was built or deployed" in _output(proc)
    assert "Checking" in proc.stdout and "is clean" not in proc.stdout  # no git step ran
    assert env.calls() == []


def test_gcloud_missing_also_stops_a_dry_run(env):
    proc = env.run("-DryRun", with_gcloud=False)
    assert proc.returncode != 0
    assert "gcloud is not on the PATH" in _output(proc)


def test_dirty_tree_refuses(env):
    (env.clone / "cloudbuild.yaml").write_text("changed\n", encoding="utf-8")
    proc = env.run()
    assert proc.returncode != 0
    assert "the working tree is not clean" in _output(proc)
    assert "cloudbuild.yaml" in _output(proc)
    assert env.calls() == []  # refused before any gcloud call


def test_untracked_file_refuses(env):
    (env.clone / "notes.txt").write_text("wip\n", encoding="utf-8")
    proc = env.run()
    assert proc.returncode != 0
    assert "not clean" in _output(proc) and "notes.txt" in _output(proc)
    assert env.calls() == []


def test_unpushed_commit_refuses(env):
    (env.clone / "extra.txt").write_text("local only\n", encoding="utf-8")
    _git(env.clone, "add", ".")
    _git(env.clone, "commit", "--quiet", "-m", "local")
    proc = env.run()
    assert proc.returncode != 0
    assert "but the latest origin/master is" in _output(proc)
    assert env.calls() == []


def test_stale_head_refuses(env, tmp_path):
    other = tmp_path / "other"
    _git(tmp_path, "clone", "--quiet", str(env.origin), str(other))
    (other / "new.txt").write_text("newer\n", encoding="utf-8")
    _git(other, "add", ".")
    _git(other, "commit", "--quiet", "-m", "newer")
    _git(other, "push", "--quiet", "origin", "master")
    proc = env.run()  # the clone is clean but one commit behind origin/master
    assert proc.returncode != 0
    assert f"HEAD is {env.head} but the latest origin/master is" in _output(proc)
    assert env.calls() == []


def test_other_branch_refuses(env):
    _git(env.clone, "checkout", "--quiet", "-b", "feature")
    (env.clone / "f.txt").write_text("feature\n", encoding="utf-8")
    _git(env.clone, "add", ".")
    _git(env.clone, "commit", "--quiet", "-m", "feature")
    proc = env.run()
    assert proc.returncode != 0
    assert "but the latest origin/master is" in _output(proc)
    assert env.calls() == []


def test_dry_run_checks_everything_and_builds_nothing(env):
    proc = env.run("-DryRun")
    assert proc.returncode == 0, _output(proc)
    assert "Dry run: every check passed. Nothing was built or deployed." in proc.stdout
    assert f"--substitutions=_BUILD_COMMIT={env.head}" in proc.stdout
    _assert_nothing_built(env)
    _assert_never_unsafe(env, proc)


def test_failed_build_submit_stops(env):
    env.scenario["submit_exit"] = 1
    proc = env.run()
    assert proc.returncode != 0
    assert "failed with exit code 1" in _output(proc)
    assert not env.called("builds", "describe")
    assert not env.called("run", "deploy")


@pytest.mark.parametrize("status", ["FAILURE", "TIMEOUT", "CANCELLED"])
def test_build_not_success_stops_before_deploy(env, status):
    env.scenario["statuses"] = ["WORKING", status]
    proc = env.run()
    assert proc.returncode != 0
    assert f"ended with status {status}. Nothing was deployed." in _output(proc)
    assert not env.called("run", "deploy")
    _assert_never_unsafe(env, proc)


def test_build_of_another_commit_stops_before_deploy(env):
    env.scenario["built_commit"] = "0" * 40
    proc = env.run()
    assert proc.returncode != 0
    assert "_BUILD_COMMIT='" + "0" * 40 in _output(proc)
    assert not env.called("run", "deploy")


def test_failed_deploy_stops(env):
    env.scenario["deploy_exit"] = 1
    proc = env.run()
    assert proc.returncode != 0
    out = _output(proc)
    assert "run deploy rag-demo' failed with exit code 1" in out
    assert "Checking the new revision" not in out


def test_no_new_revision_fails_after_deploy(env):
    env.scenario["new_revision"] = False
    proc = env.run()
    assert proc.returncode != 0
    assert f"no new Ready revision: the latest is still '{OLD_REV}'" in _output(proc)
    assert f"--to-revisions={OLD_REV}=100" in _output(proc)  # how to roll back


def test_new_revision_without_traffic_fails(env):
    env.scenario["traffic_rev"] = OLD_REV  # traffic pinned to the old revision
    proc = env.run()
    assert proc.returncode != 0
    assert f"new revision {NEW_REV} serves 0% of traffic, not 100%" in _output(proc)


def test_health_with_another_commit_fails(env):
    env.health.commit = "1" * 40
    proc = env.run()
    assert proc.returncode != 0
    assert f"/health reports commit '{'1' * 40}', expected {env.head}" in _output(proc)


# ── The whole flow, against the fake ───────────────────────────────────────


def test_full_run_deploys_this_builds_digest(env):
    env.health.commit = env.head
    proc = env.run()
    assert proc.returncode == 0, _output(proc)
    deploys = [c for c in env.calls() if c[:2] == ["run", "deploy"]]
    assert deploys == [["run", "deploy", "rag-demo", "--region", "us-central1",
                        "--image", f"{IMAGE}@{NEW_DIGEST}", "--quiet"]]
    submits = [c for c in env.calls() if c[:2] == ["builds", "submit"]]
    assert len(submits) == 1
    assert f"--substitutions=_BUILD_COMMIT={env.head}" in submits[0]
    assert "--async" in submits[0]
    # Every build lookup is by THIS build's ID.
    assert all(c[2] == BUILD_ID for c in env.calls() if c[:2] == ["builds", "describe"])
    _assert_never_unsafe(env, proc)
    assert OLD_DIGEST not in _output(proc)
    assert f"{OLD_REV} -> {NEW_REV} (100% of traffic)" in proc.stdout
    assert "retrieval.top_k 12" in proc.stdout


def test_other_region_still_finds_this_builds_image(env):
    """The registry host comes from cloudbuild.yaml (us-central1), not -Region."""
    env.health.commit = env.head
    proc = env.run("-Region", "europe-west1")
    assert proc.returncode == 0, _output(proc)
    deploys = [c for c in env.calls() if c[:2] == ["run", "deploy"]]
    assert deploys == [["run", "deploy", "rag-demo", "--region", "europe-west1",
                        "--image", f"{IMAGE}@{NEW_DIGEST}", "--quiet"]]


# ── Free-tier cleanup (PER-58) ───────────────────────────────────────────────


def test_full_run_keeps_only_the_deployed_image(env):
    env.health.commit = env.head
    proc = env.run()
    assert proc.returncode == 0, _output(proc)
    deletes = _image_deletes(env)
    assert sorted(c[3] for c in deletes) == sorted(STALE_DIGESTS)
    assert all(c[4:] == REPO_ARGS + ["--delete-tags", "--quiet", "--async"] for c in deletes)
    assert "requested deletion of 2 older image(s)" in proc.stdout
    assert not any(NEW_DIGEST in a for c in deletes for a in c)  # never the live image
    # Old images go only after the deploy and every check on it.
    calls = env.calls()
    first_delete = calls.index(deletes[0])
    assert first_delete > max(i for i, c in enumerate(calls) if c[:2] == ["run", "deploy"])
    assert "WARNING" not in _output(proc)
    assert "previous image was deleted to stay in the free tier" in proc.stdout
    assert "update-traffic" not in proc.stdout  # that rollback can no longer work


def test_build_source_upload_is_deleted(env):
    env.health.commit = env.head
    proc = env.run()
    assert proc.returncode == 0, _output(proc)
    rms = [c for c in env.calls() if c[:2] == ["storage", "rm"]]
    assert rms == [["storage", "rm", f"gs://{SOURCE_BUCKET}/{SOURCE_OBJECT}", "--quiet"]]


def test_failed_build_deletes_its_upload_but_no_image(env):
    env.scenario["statuses"] = ["WORKING", "FAILURE"]
    proc = env.run()
    assert proc.returncode != 0
    assert env.called("storage", "rm")
    assert _image_deletes(env) == []


def test_build_timeout_still_deletes_its_upload(env):
    env.scenario["statuses"] = ["WORKING"]  # never ends
    proc = env.run("-BuildTimeoutMinutes", "0")
    assert proc.returncode != 0
    assert "still 'WORKING'" in _output(proc)
    assert [c for c in env.calls() if c[:2] == ["storage", "rm"]] == [
        ["storage", "rm", f"gs://{SOURCE_BUCKET}/{SOURCE_OBJECT}", "--quiet"]]
    assert not env.called("run", "deploy")
    assert _image_deletes(env) == []


def test_missing_repository_is_a_warning_not_a_delete(env):
    env.health.commit = env.head
    env.scenario["repo_missing"] = True
    proc = env.run()
    assert proc.returncode == 0, _output(proc)
    assert f"could not delete {IMAGE}@{STALE_DIGESTS[0]}" in proc.stdout
    assert "requested deletion of 0 older image(s)" in proc.stdout


def test_failed_checks_delete_no_image(env):
    env.health.commit = "1" * 40  # /health reports another commit
    proc = env.run()
    assert proc.returncode != 0
    assert _image_deletes(env) == []
    assert f"--to-revisions={OLD_REV}=100" in _output(proc)  # rollback still possible


def test_failed_cleanup_warns_but_the_deploy_succeeds(env):
    env.health.commit = env.head
    env.scenario["image_delete_exit"] = 1
    env.scenario["storage_rm_exit"] = 1
    proc = env.run()
    assert proc.returncode == 0, _output(proc)
    out = _output(proc)
    assert "==> Deployed" in proc.stdout
    assert "could not delete the source upload" in out
    assert f"could not delete {IMAGE}@{STALE_DIGESTS[0]}" in out
    assert "cleanup step(s) failed" in proc.stdout


def test_listed_but_already_deleted_image_counts_as_deleted(env):
    """The registry's listings lag behind deletes; "not found" is not a failure."""
    env.health.commit = env.head
    env.scenario["already_deleted"] = [STALE_DIGESTS[0]]
    proc = env.run()
    assert proc.returncode == 0, _output(proc)
    assert "WARNING" not in proc.stdout
    assert "requested deletion of 2 older image(s)" in proc.stdout


def test_registry_without_the_live_digest_deletes_nothing(env):
    env.health.commit = env.head
    env.scenario["registry"] = list(STALE_DIGESTS)  # not the repo we think it is
    proc = env.run()
    assert proc.returncode == 0, _output(proc)
    assert _image_deletes(env) == []
    assert f"{NEW_DIGEST} is not listed" in proc.stdout


def test_dry_run_prints_the_cleanup_and_deletes_nothing(env):
    proc = env.run("-DryRun")
    assert proc.returncode == 0, _output(proc)
    assert "gcloud storage rm" in proc.stdout
    assert "artifacts versions delete" in proc.stdout
    _assert_nothing_deleted(env)
    assert not env.called("artifacts", "versions", "list")


def test_script_and_cloudbuild_name_the_same_image():
    pushed = "us-central1-docker.pkg.dev/$PROJECT_ID/rag-demo/app:latest"
    assert pushed in (REPO / "cloudbuild.yaml").read_text(encoding="utf-8")
    assert '"us-central1-docker.pkg.dev/$Project/rag-demo/app"' in SCRIPT.read_text(encoding="utf-8")
