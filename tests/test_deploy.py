"""BE-31: the production compose file, the CD workflow and the deploy scripts, checked as files and by running the
scripts' refusals (no git, docker or SSH needed). The deploy itself (lock, checkout, build, /health, smoke test, the
way back) was run end to end against a local clone acting as the server: docs/deploy.md §8."""
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PROD = (ROOT / "docker-compose.prod.yml").read_text()
WORKFLOW = (ROOT / ".github" / "workflows" / "cd.yml").read_text()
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


# --- .github/workflows/cd.yml --------------------------------------------------------------------------------------

def test_cd_deploys_main_on_every_push_one_at_a_time_and_read_only():
    assert re.search(r"^on:\n  push:\n    branches: \[main\]\n  workflow_dispatch:\n", WORKFLOW, re.M)
    assert "pull_request" not in WORKFLOW                                # never a PR's code
    assert "concurrency:\n  group: deploy\n  cancel-in-progress: false\n" in WORKFLOW
    assert "permissions:\n  contents: read\n" in WORKFLOW
    assert re.search(r"^    timeout-minutes: \d+$", WORKFLOW, re.M)
    assert "    environment: production\n" in WORKFLOW                   # the secrets only main may use
    assert "    if: vars.DEPLOY_PATH != ''\n" in WORKFLOW                # skipped until the server is set up


def test_cd_pins_the_host_key_and_keeps_the_key_in_secrets():
    code = "\n".join(lines(WORKFLOW))
    for name in ("DEPLOY_HOST", "DEPLOY_USER", "DEPLOY_SSH_KEY", "DEPLOY_FINGERPRINT"):
        assert f"secrets.{name}" in code
    assert "fingerprint: ${{ secrets.DEPLOY_FINGERPRINT }}" in code     # appleboy/ssh-action checks the host key
    assert "set -x" not in code and "StrictHostKeyChecking=no" not in code


def cd_script() -> str:
    """The `script: |` block of the CD step, dedented: what the server runs over SSH."""
    raw = WORKFLOW.splitlines()
    at = next(i for i, line in enumerate(raw) if line.strip() == "script: |")
    key_indent = len(raw[at]) - len(raw[at].lstrip())
    body = []
    for line in raw[at + 1:]:
        if line.strip() and len(line) - len(line.lstrip()) <= key_indent:
            break
        body.append(line)
    indent = min(len(line) - len(line.lstrip()) for line in body if line.strip())
    return "\n".join(line[indent:] for line in body) + "\n"


def run_cd_script(tmp_path: Path, fail: str = "", override: bool = False,
                  shell: str = "bash") -> tuple[subprocess.CompletedProcess, list[str]]:
    """The CD script exactly as written, run by bash on a stand-in server: fake git, docker and curl first on PATH
    record their calls; the one named in `fail` exits 1. `override`: the server has a docker-compose.override.yml."""
    fake, calls = tmp_path / "bin", tmp_path / "calls"
    fake.mkdir()
    for tool in ("git", "docker", "curl"):
        code = 1 if tool == fail else 0
        (fake / tool).write_text(f'#!/bin/sh\necho "{tool} $*" >> {calls}\nexit {code}\n')
        (fake / tool).chmod(0o755)
    (fake / "sleep").write_text("#!/bin/sh\nexit 0\n")      # the /health wait without waiting
    (fake / "sleep").chmod(0o755)
    repo = tmp_path / "repo"
    repo.mkdir()
    if override:
        (repo / "docker-compose.override.yml").write_text("services: {}\n")
    script = tmp_path / "cd.sh"
    script.write_text(cd_script())
    result = subprocess.run([shell, str(script)], capture_output=True, text=True, timeout=30,
                            env={"PATH": f"{fake}:{os.environ['PATH']}", "DEPLOY_PATH": str(repo)})
    return result, calls.read_text().splitlines() if calls.exists() else []


def test_cd_pulls_main_then_rebuilds_with_the_production_setup_and_waits_for_health(tmp_path):
    result, calls = run_cd_script(tmp_path)
    assert result.returncode == 0 and "DEPLOYED" in result.stdout, result.stderr
    assert calls[0] == "git checkout main" and calls[1] == "git pull --ff-only origin main"
    assert calls[2] == "docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build"
    assert calls[3] == "curl -fsS -o /dev/null http://127.0.0.1:8000/health"


def test_cd_takes_the_servers_override_file_when_there_is_one(tmp_path):
    result, calls = run_cd_script(tmp_path, override=True)
    assert result.returncode == 0, result.stderr
    assert ("docker compose -f docker-compose.yml -f docker-compose.prod.yml -f docker-compose.override.yml "
            "up -d --build") in calls


@pytest.mark.parametrize("shell", [s for s in ("sh", "zsh") if shutil.which(s)])
def test_the_compose_files_split_the_same_in_other_login_shells(tmp_path, shell):
    """The server runs the script with the user's login shell: zsh did not split an unquoted $files (the first CD run
    asked Compose to open 'docker-compose.yml -f docker-compose.prod.yml' as one file)."""
    result, calls = run_cd_script(tmp_path, override=True, shell=shell)
    assert result.returncode == 0, result.stderr
    assert ("docker compose -f docker-compose.yml -f docker-compose.prod.yml -f docker-compose.override.yml "
            "up -d --build") in calls


def test_a_failed_pull_stops_before_docker_touches_the_running_container(tmp_path):
    result, calls = run_cd_script(tmp_path, fail="git")
    assert result.returncode != 0
    assert calls == ["git checkout main"] and not any(c.startswith("docker") for c in calls)


def test_no_health_answer_fails_the_deploy_and_shows_the_logs(tmp_path):
    result, calls = run_cd_script(tmp_path, fail="curl")
    assert result.returncode == 1 and "DEPLOY FAILED" in result.stdout
    assert sum(c.startswith("curl") for c in calls) == 36                  # 36 tries, 5 s apart: 3 minutes
    assert calls[-1].startswith("docker compose") and " logs " in calls[-1]
    assert "docker image prune" not in "\n".join(calls)                     # the old image stays, to go back to


def test_the_ref_rule_is_the_same_in_both_scripts():
    rule = "^[A-Za-z0-9][A-Za-z0-9._/-]{0,199}$"
    for text in (DEPLOY.read_text(), DEPLOY_SSH.read_text()):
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
