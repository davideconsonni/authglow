"""Metrics, test-diff signals, review helper and CodeGraph toggle tests."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from scripts import affected_tests
from scripts.factory import agent, loop, metrics, review, test_diff


def test_parse_usage_reads_opencode_step_finish_events(tmp_path: Path) -> None:
    events = tmp_path / "events.jsonl"
    events.write_text(
        "\n".join(
            [
                json.dumps({"type": "text", "part": {"type": "text", "text": "hi"}}),
                json.dumps(
                    {
                        "type": "step_finish",
                        "part": {
                            "type": "step-finish",
                            "tokens": {
                                "input": 100,
                                "output": 20,
                                "reasoning": 3,
                                "cache": {"read": 40, "write": 5},
                            },
                            "cost": 0.0123,
                        },
                    }
                ),
                json.dumps(
                    {
                        "type": "step_finish",
                        "part": {
                            "type": "step-finish",
                            "tokens": {"input": 50, "output": 10},
                            "cost": 0.001,
                        },
                    }
                ),
            ]
        ),
        encoding="utf-8",
    )

    usage = agent.parse_usage(events)

    assert usage is not None
    assert usage["tokens"] == {
        "input": 150,
        "output": 30,
        "reasoning": 3,
        "cache_read": 40,
        "cache_write": 5,
    }
    assert usage["cost_usd"] == pytest.approx(0.0133)


def test_parse_usage_reports_none_when_opencode_does_not_expose_usage(tmp_path: Path) -> None:
    events = tmp_path / "events.jsonl"
    events.write_text(
        json.dumps({"type": "text", "part": {"type": "text", "text": "done"}}) + "\n",
        encoding="utf-8",
    )
    assert agent.parse_usage(events) is None


def test_step_summary_includes_metrics_and_unknown_usage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    data = metrics.build_result(
        status="green",
        issue="1",
        branch="factory/issue-1",
        setup_seconds=12.5,
        agent_seconds=30.0,
        gate_seconds=8.0,
        repairs=1,
        attempts=2,
        tokens={"input": 10, "output": 2},
        cost_usd=0.25,
    )
    metrics.append_step_summary(data, source="issue")
    text = summary.read_text(encoding="utf-8")
    assert "| Outcome | green |" in text
    assert "| Setup (s) | 12.5 |" in text
    assert "| Agent (s) | 30.0 |" in text
    assert "| Gate (s) | 8.0 |" in text
    assert "| Repairs | 1 |" in text
    assert "input=10" in text
    assert "| Cost (USD) | 0.25 |" in text

    unknown = metrics.build_result(status="failed", issue="1", branch="b")
    assert unknown["tokens"] is None
    assert unknown["cost_usd"] is None
    assert "not reported by OpenCode" in metrics.render_summary(unknown, source="issue")


def _git_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.email", "test@example.test"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    return repo


def _commit(repo: Path, message: str) -> None:
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-q", "-m", message], cwd=repo, check=True, capture_output=True
    )


def test_test_diff_reports_removed_assertions_skips_and_deleted_files(tmp_path: Path) -> None:
    repo = _git_repo(tmp_path)
    (repo / "backend" / "tests" / "unit").mkdir(parents=True)
    kept = repo / "backend" / "tests" / "unit" / "test_kept.py"
    deleted = repo / "backend" / "tests" / "unit" / "test_deleted.py"
    kept.write_text(
        "def test_a():\n    assert 1 == 1\n    assert 2 == 2\n",
        encoding="utf-8",
    )
    deleted.write_text("def test_b():\n    assert True\n", encoding="utf-8")
    (repo / "README.md").write_text("base\n", encoding="utf-8")
    _commit(repo, "base")
    subprocess.run(["git", "checkout", "-q", "-b", "feature"], cwd=repo, check=True)

    kept.write_text(
        "import pytest\n\ndef test_a():\n    assert 1 == 1\n"
        "@pytest.mark.skip(reason='later')\ndef test_new():\n    assert True\n",
        encoding="utf-8",
    )
    deleted.unlink()
    _commit(repo, "change")

    report = test_diff.analyze_test_diff(repo, "HEAD~1")

    assert any("assert 2 == 2" in item for item in report["removed_assertions"])
    assert any("pytest.mark.skip" in item for item in report["new_skips"])
    assert report["deleted_test_files"] == ["backend/tests/unit/test_deleted.py"]
    text = test_diff.format_report(report)
    assert "Deleted test files (1)" in text
    assert "Removed assertion lines (1)" in text
    assert "New skip/xfail markers (1)" in text
    assert "No test-diff findings" in test_diff.format_report(
        {"removed_assertions": [], "new_skips": [], "deleted_test_files": []}
    )


def test_review_agent_saves_final_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out_dir = tmp_path / "review"
    out_dir.mkdir()
    (out_dir / "issue.md").write_text("# Issue #1\n", encoding="utf-8")
    (out_dir / "diff.patch").write_text("diff --git a/x b/x\n", encoding="utf-8")

    def fake_run(cmd, **kwargs):
        kwargs["stdout"].write(
            json.dumps(
                {"type": "text", "part": {"text": "## Findings\n\n| ID | Severity |"}}
            )
            + "\n"
        )
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(review.subprocess, "run", fake_run)
    report = review.run_review_agent(repo_root=tmp_path, out_dir=out_dir)

    assert "## Findings" in report
    assert (out_dir / "review.md").read_text(encoding="utf-8") == report
    profile = Path(__file__).resolve().parents[3] / ".opencode" / "agents" / "factory-review.md"
    assert profile.exists()
    assert "read-only" in profile.read_text(encoding="utf-8").lower()


def test_codegraph_can_be_disabled_for_union_and_loop(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("VERIFY_CODEGRAPH_AFFECTED", "1")
    monkeypatch.setenv("FACTORY_CODEGRAPH_ENABLED", "false")

    def runner(*args: object, **kwargs: object) -> object:
        raise AssertionError("codegraph affected must not run when disabled")

    assert affected_tests.codegraph_affected_tests(["backend/a.py"], runner=runner) == set()

    monkeypatch.setenv("FACTORY_CODEGRAPH_WARMUP", "1")
    loop_obj = loop.FactoryLoop(
        repo_root=tmp_path,
        factory_dir=tmp_path / "factory",
        issue_number="1",
    )
    assert loop_obj.codegraph_enabled is False
    assert loop_obj.codegraph_warmup_enabled is False
    prompt = loop_obj._prompt_for("implement", None)
    assert "CodeGraph is disabled" in prompt

    monkeypatch.setenv("FACTORY_CODEGRAPH_ENABLED", "true")
    from scripts.factory import git

    env = git.build_agent_env()
    assert env["FACTORY_CODEGRAPH_ENABLED"] == "true"
    plugin = (
        Path(__file__).resolve().parents[3] / ".opencode" / "plugins" / "codegraph-guard.ts"
    ).read_text(encoding="utf-8")
    assert "FACTORY_CODEGRAPH_ENABLED" in plugin
    assert "if (!codegraphEnabled()) return" in plugin
