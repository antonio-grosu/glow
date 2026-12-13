"""BE-31: the production compose file, the deploy workflow and the deploy scripts, checked as files and by running the
scripts' refusals (no git, docker or SSH needed). The deploy itself (lock, checkout, build, /health, smoke test, the
way back) was run end to end against a local clone acting as the server: docs/deploy.md §8."""
import os
import re
import subprocess
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PROD = (ROOT / "docker-compose.prod.yml").read_text()
WORKFLOW = (ROOT / ".github" / "workflows" / "deploy.yml").read_text()
DEPLOY = ROOT / "scripts" / "deploy.sh"
DEPLOY_SSH = ROOT / "scripts" / "deploy_ssh.sh"
URL = "https://glow.grosu-development.com"


# git, docker and flock that always fail, first on PATH: whatever a test passes, the scripts can never fetch, check out,
# build or restart anything, even when pytest runs on a laptop that has git and docker.
FAKE_BIN = Path(tempfile.mkdtemp(prefix="glow-deploy-test-"))
for tool in ("git", "docker", "flock"):
    (FAKE_BIN / tool).write_text("#!/bin/sh\nexit 1\n")
    (FAKE_BIN / tool).chmod(0o755)


def run(script: Path, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(script), *args], capture_output=True, text=True, timeout=30,
                          env={"PATH": f"{FAKE_BIN}:{os.environ['PATH']}", **(env or {})})


def lines(text: str) -> list[str]:
    """The text's lines without comments and blank lines."""
    return [line for line in (raw.split("#")[0].rstrip() for raw in text.splitlines()) if line.strip()]


# --- docker-compose.prod.yml ---------------------------------------------------------------------------------------

def test_production_runs_the_image_code_without_reload_and_mounts_only_runs_and_footage():
    body = "\n".join(lines(PROD))
    assert "--reload" not in body
    assert re.search(r"^    volumes: !override$", body, re.M)       # replaces `.:/app`, does not add to it
    mounts = re.findall(r"^      - (\S+)$", body, re.M)
    assert mounts == ["./runs:/app/runs", "./footage:/app/footage:ro"]
    assert re.search(r"^    image: glow-backend-prod$", body, re.M)   # never replaces the laptops' glow-backend
    assert re.search(r"^    restart: unless-stopped$", body, re.M)
    assert '"uvicorn", "glow.api:app"' in body and '"--proxy-headers"' in body


def test_the_image_has_everything_the_api_reads_that_is_not_mounted():
    copied = re.findall(r"^COPY (\S+)/ \1/$", (ROOT / "Dockerfile").read_text(), re.M)
    assert set(copied) >= {"glow", "scripts", "data", "style"}
    # every top-level folder the code opens at run time (ROOT / "<folder>") is in the image or mounted
    opened = set()
    for path in (ROOT / "glow").rglob("*.py"):
        opened |= set(re.findall(r'ROOT / "(\w+)"', path.read_text()))
    cli_only = {"demo", "models"}   # orchestrator --backup writes demo/; the optional YAMNet model (docs/sent-yamnet.md)
    assert opened - cli_only <= {"glow", "scripts", "data", "style", "runs", "footage"}, opened


def test_the_development_setup_is_unchanged():
    dev = (ROOT / "docker-compose.yml").read_text()
    assert "- .:/app" in dev and "--reload --reload-dir glow" in dev and "image: glow-backend\n" in dev


# --- .github/workflows/deploy.yml ----------------------------------------------------------------------------------

def test_the_workflow_is_a_button_with_a_ref_one_deploy_at_a_time_and_read_only():
    assert re.search(r"^on:\n  workflow_dispatch:\n    inputs:\n      ref:\n", WORKFLOW, re.M)
    assert re.search(r"^        default: main$", WORKFLOW, re.M)
    assert "concurrency:\n  group: deploy\n  cancel-in-progress: false\n" in WORKFLOW
    assert "permissions:\n  contents: read\n" in WORKFLOW
    assert re.search(r"^    timeout-minutes: \d+$", WORKFLOW, re.M)
    assert "push:" not in WORKFLOW and "pull_request" not in WORKFLOW   # never automatic (Q22)


def test_the_workflow_pins_the_host_key_and_never_prints_the_key():
    code = "\n".join(lines(WORKFLOW))
    assert "StrictHostKeyChecking=yes" in code and "StrictHostKeyChecking=no" not in code
    assert "UserKnownHostsFile" in code
    for name in ("DEPLOY_SSH_KEY", "DEPLOY_HOST", "DEPLOY_USER", "DEPLOY_KNOWN_HOSTS"):
        assert f"secrets.{name}" in code
    assert "umask 077" in code and "set -x" not in code
    assert not re.search(r"echo[^\n]*\$\{?DEPLOY_SSH_KEY", code)
    assert "rm -f ~/.ssh/deploy_key" in code


def step_body(name: str) -> str:
    """The `run: |` block of the workflow step with this name, dedented: the script GitHub writes to a file and runs."""
    raw = WORKFLOW.splitlines()
    start = next(i for i, line in enumerate(raw) if line.strip() == f"- name: {name}")
    run_at = next(i for i in range(start + 1, len(raw)) if raw[i].strip() == "run: |")
    key_indent = len(raw[run_at]) - len(raw[run_at].lstrip())
    body = []
    for line in raw[run_at + 1:]:
        if line.strip() and len(line) - len(line.lstrip()) <= key_indent:
            break
        body.append(line)
    indent = min(len(line) - len(line.lstrip()) for line in body if line.strip())
    return "\n".join(line[indent:] for line in body) + "\n"


def github_shell() -> list[str]:
    """How GitHub runs the deploy job's steps: `shell: bash` (job defaults) is bash with pipefail; with no shell set,
    GitHub runs `bash -e {0}`, without pipefail (GitHub's workflow syntax, `defaults.run.shell`)."""
    job = WORKFLOW[WORKFLOW.index("\njobs:"):]
    if re.search(r"^    defaults:\n      run:\n        shell: bash$", job, re.M):
        return ["bash", "--noprofile", "--norc", "-eo", "pipefail"]
    return ["bash", "-e"]


DEPLOY_STEP = "Deploy on the server (scripts/deploy.sh)"
SHELLS = {"bash -e": ["bash", "-e"], "shell: bash": ["bash", "--noprofile", "--norc", "-eo", "pipefail"]}


def run_deploy_step(tmp_path: Path, shell: list[str], ssh_exit: int) -> subprocess.CompletedProcess:
    """The deploy step's body exactly as written in the workflow, run the way GitHub runs it (a script file), with a
    fake ssh first on PATH that prints a deploy log and exits with ssh_exit."""
    fake = tmp_path / "bin"
    fake.mkdir(exist_ok=True)
    (fake / "ssh").write_text(f"#!/bin/sh\necho 'DEPLOY FAILED at step smoke test'\nexit {ssh_exit}\n")
    (fake / "ssh").chmod(0o755)
    script = tmp_path / "step.sh"
    script.write_text(step_body(DEPLOY_STEP))
    return subprocess.run([*shell, str(script)], capture_output=True, text=True, timeout=30, env={
        "PATH": f"{fake}:{os.environ['PATH']}", "HOME": str(tmp_path), "RUNNER_TEMP": str(tmp_path),
        "DEPLOY_HOST": "server.test", "DEPLOY_USER": "glow-deploy", "DEPLOY_PORT": "", "REF": "main"})


@pytest.mark.parametrize("ssh_exit", [1, 3, 255])   # deploy failed; refused before any change; ssh could not connect
def test_a_failed_deploy_fails_the_workflow_step(tmp_path, ssh_exit):
    """The step pipes ssh into tee: without pipefail its exit code is tee's, 0, and a failed deploy is a green run."""
    result = run_deploy_step(tmp_path, github_shell(), ssh_exit)     # the shell the job really gets
    assert result.returncode == ssh_exit, (github_shell(), result.stdout, result.stderr)
    assert "DEPLOY FAILED" in (tmp_path / "deploy.log").read_text()  # the log is still kept for the summary
    for shell in SHELLS.values():                                     # and it fails under either shell
        assert run_deploy_step(tmp_path, shell, ssh_exit).returncode == ssh_exit, shell


@pytest.mark.parametrize("shell", SHELLS)
def test_a_good_deploy_is_a_green_step(tmp_path, shell):
    assert run_deploy_step(tmp_path, SHELLS[shell], 0).returncode == 0


def test_the_ref_rule_is_the_same_in_the_workflow_and_both_scripts():
    rule = "^[A-Za-z0-9][A-Za-z0-9._/-]{0,199}$"
    for text in (WORKFLOW, DEPLOY.read_text(), DEPLOY_SSH.read_text()):
        assert rule in text and "*..*" in text


# --- scripts/deploy.sh and scripts/deploy_ssh.sh -------------------------------------------------------------------

@pytest.mark.parametrize("script", [DEPLOY, DEPLOY_SSH])
def test_the_scripts_parse(script):
    assert subprocess.run(["bash", "-n", str(script)], capture_output=True).returncode == 0
    assert os.access(script, os.X_OK)


def test_deploy_reads_itself_whole_before_the_checkout_replaces_it():
    assert DEPLOY.read_text().rstrip().splitlines()[-1] == 'main "$@"; exit $?'


def test_deploy_needs_a_ref_and_an_address():
    for args in ((), ("main",), ("main", URL, "extra")):
        result = run(DEPLOY, *args)
        assert result.returncode == 2 and "usage:" in result.stderr


@pytest.mark.parametrize("ref", ["--upload-pack=touch /tmp/x", "-b", "main..evil", "main;id", "main id", "$(id)",
                                 "", "a" * 201, "main\nid", "../main", "main@{1}"])
def test_deploy_refuses_a_ref_that_is_not_a_plain_name_before_running_git(ref):
    result = run(DEPLOY, ref, URL)
    assert result.returncode == 2 and "is not a branch, tag or commit name" in result.stderr


@pytest.mark.parametrize("url", ["glow.grosu-development.com", "https://glow.grosu-development.com/x?y",
                                 "ftp://host", "https://host;id"])
def test_deploy_refuses_an_address_that_is_not_a_base_url(url):
    result = run(DEPLOY, "main", url)
    assert result.returncode == 2 and "is not a base address" in result.stderr


@pytest.mark.parametrize("ref", ["main", "pica/388268-one-click-deploy", "v1.0", "d068cfda12ecf111bef8ff8964f6143a"])
def test_deploy_takes_branches_tags_and_commits(ref):
    result = run(DEPLOY, ref, URL)          # gets past the argument checks, then stops at the (fake, failing) git
    assert result.returncode == 3 and "REFUSED: " in result.stdout and "Nothing was changed" in result.stdout


def test_the_forced_command_takes_only_a_ref():
    assert run(DEPLOY_SSH).returncode == 2
    for asked in ("", "main; rm -rf /", "bash -i", "scripts/deploy.sh main https://evil.example", "main..x"):
        result = run(DEPLOY_SSH, URL, env={"SSH_ORIGINAL_COMMAND": asked} if asked else {})
        assert result.returncode == 2 and "refused" in result.stderr, asked
    result = run(DEPLOY_SSH, URL, env={"SSH_ORIGINAL_COMMAND": "main"})   # a ref: handed to deploy.sh with the URL
    assert result.returncode == 3 and "GLOW deploy" not in result.stdout and "REFUSED: " in result.stdout
