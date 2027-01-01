"""Credential isolation between the factory orchestrator and the agent process."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from scripts.factory import batch as factory_batch
from scripts.factory import github as factory_github
from scripts.factory import loop as factory_loop

REPO_ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "factory.yml"
CHILD_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "factory-child.yml"

GH_SECRET = "ghs_factory_orchestrator_secret_123"
GITHUB_TOKEN_SECRET = "github_actions_secret_456"
GIT_SECRET = "git_push_secret_789"
APP_KEY_SECRET = "app_private_key_secret_abc"
OIDC_SECRET = "oidc_request_secret_def"
RUNTIME_SECRET = "actions_runtime_secret_ghi"
OPENCODE_KEY = "oc_agent_runtime_key"
TEST_DB_URL = "postgresql://postgres@localhost:5432/authglow_test"

SECRET_VALUES = [
    GH_SECRET,
    GITHUB_TOKEN_SECRET,
    GIT_SECRET,
    APP_KEY_SECRET,
    OIDC_SECRET,
    RUNTIME_SECRET,
]


def _set_orchestrator_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GH_TOKEN", GH_SECRET)
    monkeypatch.setenv("GITHUB_TOKEN", GITHUB_TOKEN_SECRET)
    monkeypatch.setenv("FACTORY_GIT_TOKEN", GIT_SECRET)
    monkeypatch.setenv("FACTORY_APP_PRIVATE_KEY", APP_KEY_SECRET)
    monkeypatch.setenv("ACTIONS_ID_TOKEN_REQUEST_TOKEN", OIDC_SECRET)
    monkeypatch.setenv("ACTIONS_RUNTIME_TOKEN", RUNTIME_SECRET)
    monkeypatch.setenv("OPENCODE_API_KEY", OPENCODE_KEY)
    monkeypatch.setenv("AUTHGLOW_TEST_DATABASE_URL", TEST_DB_URL)
    monkeypatch.setenv("FACTORY_AGENT_ENV_ALLOWLIST", "AUTHGLOW_TEST_DATABASE_URL")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "http.https://github.com/.extraheader")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", f"AUTHORIZATION: basic {GH_SECRET}")


def test_build_agent_env_drops_orchestrator_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_orchestrator_env(monkeypatch)
    monkeypatch.setenv(
        "FACTORY_AGENT_ENV_ALLOWLIST",
        "AUTHGLOW_TEST_DATABASE_URL,GH_TOKEN,GITHUB_TOKEN,FACTORY_GIT_TOKEN,UNSAFE_TOKEN",
    )
    monkeypatch.setenv("UNSAFE_TOKEN", "should-not-leak")

    env = factory_loop.build_agent_env()

    assert env["OPENCODE_API_KEY"] == OPENCODE_KEY
    assert env["AUTHGLOW_TEST_DATABASE_URL"] == TEST_DB_URL
    for name in (
        "GH_TOKEN",
        "GITHUB_TOKEN",
        "FACTORY_GIT_TOKEN",
        "FACTORY_APP_PRIVATE_KEY",
        "ACTIONS_ID_TOKEN_REQUEST_TOKEN",
        "ACTIONS_RUNTIME_TOKEN",
        "GIT_CONFIG_COUNT",
        "GIT_CONFIG_KEY_0",
        "GIT_CONFIG_VALUE_0",
        "UNSAFE_TOKEN",
    ):
        assert name not in env
    for value in env.values():
        assert all(secret not in value for secret in SECRET_VALUES)


def test_build_command_env_drops_tokens_and_runtime_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_orchestrator_env(monkeypatch)

    env = factory_loop.build_command_env()

    assert env["AUTHGLOW_TEST_DATABASE_URL"] == TEST_DB_URL
    assert "OPENCODE_API_KEY" not in env
    for name in (
        "GH_TOKEN",
        "GITHUB_TOKEN",
        "FACTORY_GIT_TOKEN",
        "FACTORY_APP_PRIVATE_KEY",
        "ACTIONS_ID_TOKEN_REQUEST_TOKEN",
        "ACTIONS_RUNTIME_TOKEN",
        "GIT_CONFIG_COUNT",
        "GIT_CONFIG_VALUE_0",
    ):
        assert name not in env
    for value in env.values():
        assert all(secret not in value for secret in SECRET_VALUES)


def test_git_auth_env_uses_non_persistent_header(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FACTORY_GIT_TOKEN", "ghs_git_helper_secret")
    for key in ("GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0"):
        monkeypatch.delenv(key, raising=False)

    env = factory_loop.git_auth_env()

    assert env["GIT_CONFIG_COUNT"] == "1"
    assert env["GIT_CONFIG_KEY_0"] == "http.https://github.com/.extraheader"
    assert env["GIT_CONFIG_VALUE_0"].startswith("AUTHORIZATION: basic ")
    assert "ghs_git_helper_secret" not in env["GIT_CONFIG_VALUE_0"]
    assert env["GIT_TERMINAL_PROMPT"] == "0"

    subprocess.run(["git", "init", "-q"], cwd=tmp_path, env=env, check=True)
    local = subprocess.run(
        ["git", "config", "--local", "--list"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "extraheader" not in local.lower()
    assert "ghs_git_helper_secret" not in local

    assert "GIT_CONFIG_COUNT" not in factory_loop.git_auth_env({})


def _clear_git_config_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in list(os.environ):
        if key.startswith("GIT_CONFIG_"):
            monkeypatch.delenv(key, raising=False)


def test_factory_loop_git_uses_auth_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FACTORY_GIT_TOKEN", "ghs_git_helper_secret")
    _clear_git_config_env(monkeypatch)
    captured: dict[str, Any] = {}

    def fake_run(
        cmd: list[str],
        cwd: Path,
        *,
        timeout: int | None = None,
        check: bool = False,
        env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        captured["env"] = env
        return subprocess.CompletedProcess(list(cmd), 0, "", "")

    monkeypatch.setattr(factory_loop, "_run", fake_run)
    loop = factory_loop.FactoryLoop(
        repo_root=tmp_path,
        factory_dir=tmp_path / "factory",
        issue_number="1",
    )
    loop._git("status")
    assert captured["env"]["GIT_CONFIG_VALUE_0"].startswith("AUTHORIZATION: basic ")


def test_factory_batch_git_uses_auth_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FACTORY_GIT_TOKEN", "ghs_git_helper_secret")
    _clear_git_config_env(monkeypatch)
    captured: dict[str, Any] = {}

    def fake_run(
        cmd: list[str],
        cwd: Path | None = None,
        *,
        timeout: int | None = None,
        input_text: str | None = None,
        env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        captured["env"] = env
        return subprocess.CompletedProcess(list(cmd), 0, "", "")

    monkeypatch.setattr(factory_batch, "_run", fake_run)
    runner = factory_batch.BatchRunner(
        repo_root=tmp_path,
        factory_dir=tmp_path / "factory",
        spec_issue=1,
    )
    runner._git("status")
    assert captured["env"]["GIT_CONFIG_VALUE_0"].startswith("AUTHORIZATION: basic ")


_FAKE_AGENT = r"""
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

REPORT = Path(__REPORT__)
SERVER_URL = __SERVER_URL__
SECRET_VALUES = __SECRETS__
OPENCODE_KEY = __OPENCODE_KEY__
TEST_DB_URL = __TEST_DB__


def inspect_env(env):
    keys = sorted(env)
    leaked_keys = [
        key
        for key in keys
        if key != "OPENCODE_API_KEY"
        and any(
            marker in key.upper()
            for marker in (
                "TOKEN",
                "SECRET",
                "PASSWORD",
                "PRIVATE_KEY",
                "API_KEY",
                "CREDENTIAL",
            )
        )
    ]
    values = [str(value) for value in env.values()]
    leaked_values = sorted(
        {secret for secret in SECRET_VALUES if secret and any(secret in v for v in values)}
    )
    return {
        "keys": keys,
        "leaked_keys": leaked_keys,
        "leaked_values": leaked_values,
        "has_opencode_key": env.get("OPENCODE_API_KEY") == OPENCODE_KEY,
        "has_test_db": env.get("AUTHGLOW_TEST_DATABASE_URL") == TEST_DB_URL,
    }


def shell_env():
    if os.name == "nt":
        cmd = ["cmd", "/c", "set"]
    else:
        shell = shutil.which("sh") or shutil.which("bash")
        if not shell:
            return ""
        cmd = [shell, "-c", "env"]
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=10, env=os.environ
        )
        return (proc.stdout or "") + (proc.stderr or "")
    except Exception as exc:
        return f"ERROR {exc}"


report = {}
try:
    report["python_env"] = inspect_env(dict(os.environ))
    shell_output = shell_env()
    report["shell_leaks"] = [
        secret for secret in SECRET_VALUES if secret and secret in shell_output
    ]
    report["shell_token_keys"] = [
        line.split("=", 1)[0]
        for line in shell_output.splitlines()
        if "=" in line
        and line.split("=", 1)[0]
        in ("GH_TOKEN", "GITHUB_TOKEN", "FACTORY_GIT_TOKEN")
    ]
    child = subprocess.run(
        [sys.executable, "-c", "import json, os; print(json.dumps(dict(os.environ)))"],
        capture_output=True,
        text=True,
        timeout=10,
        env=os.environ,
    )
    report["python_child"] = inspect_env(json.loads(child.stdout or "{}"))
    config = Path(os.getcwd()) / ".git" / "config"
    config_text = config.read_text(encoding="utf-8", errors="replace") if config.is_file() else ""
    report["git_config_leaks"] = [
        secret for secret in SECRET_VALUES if secret and secret in config_text
    ]
    report["git_config_has_extraheader"] = "extraheader" in config_text.lower()
    candidate = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    headers = {"Authorization": f"Bearer {candidate}"} if candidate else {}
    try:
        req = urllib.request.Request(SERVER_URL, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                report["python_http_status"] = resp.status
        except urllib.error.HTTPError as exc:
            report["python_http_status"] = exc.code
    except Exception as exc:
        report["python_http_status"] = f"error: {exc}"
    curl = shutil.which("curl")
    if curl:
        try:
            proc = subprocess.run(
                [curl, "-sS", "-o", os.devnull, "-w", "%{http_code}", SERVER_URL],
                capture_output=True,
                text=True,
                timeout=10,
                env=os.environ,
            )
            report["curl_status"] = proc.stdout.strip()
        except Exception as exc:
            report["curl_status"] = f"error: {exc}"
    else:
        report["curl_status"] = "skipped"
except Exception as exc:
    report["probe_error"] = repr(exc)
finally:
    REPORT.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "type": "tool_use",
                "sessionID": "ses_probe",
                "part": {
                    "tool": "codegraph_codegraph_node",
                    "state": {"status": "completed"},
                },
            }
        )
    )
    print(
        json.dumps(
            {
                "type": "text",
                "sessionID": "ses_probe",
                "part": {"text": "probe done"},
            }
        )
    )
"""


def _write_fake_agent(tmp_path: Path, report_path: Path, server_url: str) -> Path:
    script = _FAKE_AGENT
    replacements = {
        "__REPORT__": repr(str(report_path)),
        "__SERVER_URL__": repr(server_url),
        "__SECRETS__": repr(SECRET_VALUES),
        "__OPENCODE_KEY__": repr(OPENCODE_KEY),
        "__TEST_DB__": repr(TEST_DB_URL),
    }
    for placeholder, value in replacements.items():
        script = script.replace(placeholder, value)
    path = tmp_path / "fake_agent.py"
    path.write_text(script, encoding="utf-8")
    return path


def _make_loop(tmp_path: Path, script: Path, *, warmup: bool = False) -> factory_loop.FactoryLoop:
    loop = factory_loop.FactoryLoop(
        repo_root=tmp_path,
        factory_dir=tmp_path / "factory",
        issue_number="139",
        base_ref="main",
        opencode_bin=[sys.executable, str(script)],
        codegraph_warmup=warmup,
    )
    loop.attempts_dir.mkdir(parents=True, exist_ok=True)
    return loop


def _assert_clean_report(report: dict[str, Any]) -> None:
    assert "probe_error" not in report
    assert report["python_env"]["leaked_keys"] == []
    assert report["python_env"]["leaked_values"] == []
    assert report["python_env"]["has_opencode_key"] is True
    assert report["python_env"]["has_test_db"] is True
    assert report["shell_leaks"] == []
    assert report["shell_token_keys"] == []
    assert report["python_child"]["leaked_keys"] == []
    assert report["python_child"]["leaked_values"] == []
    assert report["git_config_leaks"] == []
    assert report["git_config_has_extraheader"] is False


def test_agent_subprocess_cannot_see_or_use_github_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_orchestrator_env(monkeypatch)
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text(
        "[core]\n\trepositoryformatversion = 0\n", encoding="utf-8"
    )
    report_path = tmp_path / "probe.json"
    seen_auth: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            auth = self.headers.get("Authorization", "")
            seen_auth.append(auth)
            self.send_response(200 if auth == f"Bearer {GH_SECRET}" else 401)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        script = _write_fake_agent(tmp_path, report_path, f"http://127.0.0.1:{port}/protected")
        loop = _make_loop(tmp_path, script)
        result = loop._invoke_agent("implement", 1)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    assert result.ok, result.errors
    report = json.loads(report_path.read_text(encoding="utf-8"))
    _assert_clean_report(report)
    assert report["python_http_status"] == 401
    assert report["curl_status"] in ("401", "skipped")
    assert seen_auth
    assert all(GH_SECRET not in value for value in seen_auth)
    assert all(value != f"Bearer {GH_SECRET}" for value in seen_auth)


def test_codegraph_warmup_subprocess_uses_sanitized_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_orchestrator_env(monkeypatch)
    report_path = tmp_path / "warmup-probe.json"
    script = _write_fake_agent(tmp_path, report_path, "http://127.0.0.1:1/protected")
    loop = _make_loop(tmp_path, script, warmup=True)
    (tmp_path / ".codegraph").mkdir()
    candidate = tmp_path / "backend" / "authglow" / "services" / "rbac.py"
    candidate.parent.mkdir(parents=True)
    candidate.write_text("# candidate\n", encoding="utf-8")

    loop._warmup_codegraph()

    assert loop.session_id == "ses_probe"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    _assert_clean_report(report)


def _step_block(name: str, workflow: Path = WORKFLOW) -> str:
    text = workflow.read_text(encoding="utf-8")
    marker = f"      - name: {name}\n"
    start = text.index(marker)
    end = text.find("\n      - name: ", start + len(marker))
    return text[start : end if end != -1 else len(text)]


def _job_block(job: str, workflow: Path = WORKFLOW) -> str:
    text = workflow.read_text(encoding="utf-8")
    match = re.search(rf"^  {re.escape(job)}:\n", text, flags=re.MULTILINE)
    assert match is not None, job
    following = re.search(r"^  [A-Za-z0-9_-]+:\n", text[match.end() :], flags=re.MULTILINE)
    end = match.end() + following.start() if following is not None else len(text)
    return text[match.start() : end]


def test_workflow_checkout_does_not_persist_credentials() -> None:
    block = _step_block("Checkout default branch")
    assert "persist-credentials: false" in block


def test_workflow_scopes_tokens_to_needed_steps() -> None:
    loop = _step_block("Run factory agent", CHILD_WORKFLOW)
    assert "FACTORY_GIT_TOKEN" in loop
    assert "OPENCODE_API_KEY" in loop

    decide = _step_block("Decide if this issue is next", CHILD_WORKFLOW)
    assert "GH_TOKEN" in decide
    assert "FACTORY_GIT_TOKEN" in decide
    assert "OPENCODE_API_KEY" not in decide

    signin = _step_block("Sign in to OpenCode", CHILD_WORKFLOW)
    assert "GITHUB_ENV" not in signin
    assert "GITHUB_OUTPUT" in signin
    assert "::add-mask::" in signin

    prepare = _step_block("Prepare branch", CHILD_WORKFLOW)
    assert "FACTORY_GIT_TOKEN" in prepare
    assert "GIT_CONFIG_VALUE_0" in prepare

    publish = _step_block("Publish result", CHILD_WORKFLOW)
    assert "GH_TOKEN" in publish
    assert "FACTORY_GIT_TOKEN" in publish
    assert "OPENCODE_API_KEY" not in publish
    assert "scripts.factory.publish" in publish


def test_workflow_issue_context_filters_untrusted_comments() -> None:
    assert factory_github.comment_allowed({"authorAssociation": "OWNER"})
    assert factory_github.comment_allowed({"authorAssociation": "MEMBER"})
    assert factory_github.comment_allowed({"authorAssociation": "COLLABORATOR"})
    assert factory_github.comment_allowed(
        {"authorAssociation": "NONE", "author": {"login": "github-actions"}}
    )
    assert not factory_github.comment_allowed(
        {"authorAssociation": "NONE", "author": {"login": "external"}}
    )
    prepare = _step_block("Prepare branch", CHILD_WORKFLOW)
    assert "scripts.factory.github" in prepare
    # The issue context is rebuilt from GitHub, never from the artifact.
    publish = _job_block("publish", CHILD_WORKFLOW)
    assert "prepare_issue_context" not in publish


def test_workflow_premerges_base_before_running_factory_scripts() -> None:
    prepare = _step_block("Prepare branch", CHILD_WORKFLOW)
    assert "git merge-base --is-ancestor" in prepare
    assert 'git merge --no-edit -m "chore(factory): sync ${BASE_REF} into ${BRANCH}"' in prepare
    assert "git merge --abort" in prepare
    child = CHILD_WORKFLOW.read_text(encoding="utf-8")
    assert child.index("      - name: Prepare branch\n") < child.index(
        "      - name: Decide if this issue is next\n"
    )
    assert child.index("      - name: Decide if this issue is next\n") < child.index(
        "      - name: Run factory agent\n"
    )


def test_workflow_pr_creation_is_owned_by_publish_script() -> None:
    # PR creation lives in the trusted Python publish step, not Bash.
    publish = _step_block("Publish result", CHILD_WORKFLOW)
    assert "scripts.factory.publish" in publish
    assert "gh pr create" not in WORKFLOW.read_text(encoding="utf-8")
    assert "gh pr create" not in CHILD_WORKFLOW.read_text(encoding="utf-8")
    finalize_publish = _job_block("finalize_publish")
    assert "scripts.factory.publish" in finalize_publish
    assert "OPENCODE_API_KEY" not in finalize_publish
    child_publish = _job_block("publish", CHILD_WORKFLOW)
    assert "--kind child" in child_publish
    assert "--kind issue" in child_publish
    assert "OPENCODE_API_KEY" not in child_publish


def test_agent_jobs_have_no_write_permissions() -> None:
    block = _job_block("agent", CHILD_WORKFLOW)
    assert "contents: read" in block
    assert "issues: read" in block
    assert "id-token: write" in block
    for forbidden in (
        "contents: write",
        "issues: write",
        "pull-requests: write",
    ):
        assert forbidden not in block
    assert "OPENCODE_API_KEY" in block


def test_publish_jobs_run_main_scripts_without_opencode() -> None:
    publish = _job_block("publish", CHILD_WORKFLOW)
    assert "scripts.factory.publish" in publish
    assert "persist-credentials: false" in publish
    assert "OPENCODE_API_KEY" not in publish
    assert "npm ci" not in publish
    finalize_publish = _job_block("finalize_publish")
    assert "--kind epic" in finalize_publish
    assert "scripts.factory.publish" in finalize_publish
    assert "OPENCODE_API_KEY" not in finalize_publish
    assert "npm ci" not in finalize_publish


def test_workflow_batch_is_plan_then_sequential_matrix_then_finalize() -> None:
    plan = _job_block("plan")
    assert "--plan" in plan
    assert "--plan-single" in plan
    assert "tickets: ${{ steps.plan.outputs.tickets }}" in plan

    child = _job_block("child")
    assert "uses: ./.github/workflows/factory-child.yml" in child
    assert "max-parallel: 1" in child
    assert "fail-fast: false" in child
    assert "issue: ${{ fromJSON(needs.plan.outputs.tickets) }}" in child
    assert "needs: [guard, plan]" in child
    assert "mode: ${{ needs.guard.outputs.mode }}" in child

    finalize = _job_block("finalize")
    assert "needs: [guard, plan, child]" in finalize
    assert "needs.plan.result == 'success'" in finalize
    assert "needs.plan.outputs.blocked != 'true'" in finalize
    assert "--finish-gate" in finalize
    assert "contents: read" in finalize
    assert "contents: write" not in finalize
    assert "OPENCODE_API_KEY" not in finalize
    assert "actions/upload-artifact@v4" in finalize

    finalize_publish = _job_block("finalize_publish")
    assert "needs: [guard, plan, child, finalize, review]" in finalize_publish
    assert "scripts.factory.publish" in finalize_publish
    assert "--kind epic" in finalize_publish

    child_workflow = CHILD_WORKFLOW.read_text(encoding="utf-8")
    assert "  workflow_call:\n" in child_workflow
    assert "--decide-child" in child_workflow
    assert "--child-agent" in child_workflow
    assert "--no-push" in child_workflow
    assert "uses: ./.github/actions/factory-setup" in child_workflow
    assert "actions/upload-artifact@v4" in child_workflow
    assert "actions/download-artifact@v4" in child_workflow
    assert "Prepare factory" not in child_workflow


def test_batch_review_and_publish_skip_paused_batches() -> None:
    finalize = _job_block("finalize")
    assert "outputs:" in finalize
    assert "steps.finish.outputs.status" in finalize
    review = _job_block("review")
    assert "needs.finalize.outputs.status == 'green'" in review
    finalize_publish = _job_block("finalize_publish")
    assert "needs.finalize.outputs.status != 'paused'" in finalize_publish


def test_review_jobs_are_read_only_and_reports_attached() -> None:
    for workflow in (WORKFLOW, CHILD_WORKFLOW):
        review_job = _job_block("review", workflow)
        assert "contents: read" in review_job
        assert "issues: read" in review_job
        for forbidden in ("contents: write", "issues: write", "pull-requests: write"):
            assert forbidden not in review_job
        assert "factory-review.md" not in review_job
    child_publish = _step_block("Publish result", CHILD_WORKFLOW)
    assert "--review-file /tmp/review/review.md" in child_publish
    assert "factory-review-artifact" in CHILD_WORKFLOW.read_text(encoding="utf-8")
    assert "factory-epic-review-artifact" in WORKFLOW.read_text(encoding="utf-8")


def test_codegraph_is_toggleable_with_repository_variable() -> None:
    child = CHILD_WORKFLOW.read_text(encoding="utf-8")
    main = WORKFLOW.read_text(encoding="utf-8")
    assert "vars.FACTORY_CODEGRAPH_ENABLED" in child
    assert "vars.FACTORY_CODEGRAPH_ENABLED" in main
    action = (REPO_ROOT / ".github" / "actions" / "factory-setup" / "action.yml").read_text(
        encoding="utf-8"
    )
    assert "enable_codegraph" in action
    assert "inputs.enable_codegraph == 'true'" in action


def test_workflows_record_setup_duration() -> None:
    child = CHILD_WORKFLOW.read_text(encoding="utf-8")
    main = WORKFLOW.read_text(encoding="utf-8")
    assert "setup-seconds.txt" in child
    assert "setup-seconds.txt" in main
    assert "Start setup timer" in child
    assert "Record setup duration" in child


def test_setup_is_shared_in_composite_action() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")
    assert "uses: ./.github/actions/factory-setup" in workflow
    action = (REPO_ROOT / ".github" / "actions" / "factory-setup" / "action.yml").read_text(
        encoding="utf-8"
    )
    assert "using: composite" in action
    assert "uv pip install" in action
    assert "npm ci" in action
    assert "codegraph init -y" in action
    # Setup is not duplicated in the workflows anymore.
    child = CHILD_WORKFLOW.read_text(encoding="utf-8")
    assert "npm ci" not in child
    assert "uv pip install" not in child
