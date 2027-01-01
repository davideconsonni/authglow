"""Git, environment and bundle helpers for the factory."""

from __future__ import annotations

import base64
import contextlib
import os
import subprocess
import sys
from pathlib import Path
from typing import Optional, Sequence

from scripts.factory import policy
from scripts.factory.errors import LoopError, PublishError

WIP_TRAILER = "Factory-State: wip"
AGENT_ENV_PASSTHROUGH = "FACTORY_AGENT_ENV_ALLOWLIST"
GIT_TOKEN_ENV = "FACTORY_GIT_TOKEN"
GIT_HOST_ENV = "FACTORY_GIT_HOST"
AGENT_ENV_SAFE = frozenset(
    {
        "PATH",
        "HOME",
        "USERPROFILE",
        "HOMEDRIVE",
        "HOMEPATH",
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "PATHEXT",
        "TMP",
        "TEMP",
        "TMPDIR",
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "SHELL",
        "TERM",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_CACHE_HOME",
        "XDG_STATE_HOME",
        "APPDATA",
        "LOCALAPPDATA",
        "PROGRAMDATA",
        "PROGRAMFILES",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
        "NODE_EXTRA_CA_CERTS",
    }
)
AGENT_ENV_RUNTIME_AUTH = frozenset({"OPENCODE_API_KEY"})
AGENT_ENV_FACTORY_FLAGS = frozenset({"FACTORY_CODEGRAPH_ENABLED"})
_AGENT_ENV_DENIED_PREFIXES = (
    "GH_",
    "GITHUB_",
    "ACTIONS_",
    "FACTORY_",
    "GIT_CONFIG",
    "GIT_ASKPASS",
    "GIT_SSH_COMMAND",
)
_AGENT_ENV_DENIED_FRAGMENTS = (
    "TOKEN",
    "SECRET",
    "PASSWORD",
    "PRIVATE_KEY",
    "API_KEY",
    "CREDENTIAL",
)


def has_wip_trailer(message: str) -> bool:
    """True when a commit message carries the factory WIP trailer."""
    return any(line.strip() == WIP_TRAILER for line in message.splitlines())


def _agent_env_name_forbidden(name: str) -> bool:
    upper = name.upper()
    if upper in AGENT_ENV_RUNTIME_AUTH or upper in AGENT_ENV_FACTORY_FLAGS:
        return False
    if upper.startswith(_AGENT_ENV_DENIED_PREFIXES):
        return True
    return any(fragment in upper for fragment in _AGENT_ENV_DENIED_FRAGMENTS)


def _extra_env_names(source: dict[str, str]) -> set[str]:
    extra: set[str] = set()
    for raw in source.get(AGENT_ENV_PASSTHROUGH, "").split(","):
        name = raw.strip()
        if not name or _agent_env_name_forbidden(name):
            continue
        extra.add(name)
    return extra


def _sanitized_env(source: dict[str, str], *, include_runtime_auth: bool) -> dict[str, str]:
    allowed = set(AGENT_ENV_SAFE) | _extra_env_names(source) | AGENT_ENV_FACTORY_FLAGS
    if include_runtime_auth:
        allowed |= AGENT_ENV_RUNTIME_AUTH
    return {name: source[name] for name in sorted(allowed) if name in source}


def build_agent_env(environ: Optional[dict[str, str]] = None) -> dict[str, str]:
    source = dict(os.environ if environ is None else environ)
    return _sanitized_env(source, include_runtime_auth=True)


def build_command_env(environ: Optional[dict[str, str]] = None) -> dict[str, str]:
    source = dict(os.environ if environ is None else environ)
    return _sanitized_env(source, include_runtime_auth=False)


def git_auth_env(environ: Optional[dict[str, str]] = None) -> dict[str, str]:
    """Return a git subprocess env with a non-persistent auth header from env."""
    env = dict(os.environ if environ is None else environ)
    token = env.get(GIT_TOKEN_ENV)
    if not token:
        return env
    host = (env.get(GIT_HOST_ENV) or "github.com").strip() or "github.com"
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode("ascii")
    try:
        count = int(env.get("GIT_CONFIG_COUNT", "0") or "0")
    except ValueError:
        count = 0
    env[f"GIT_CONFIG_KEY_{count}"] = f"http.https://{host}/.extraheader"
    env[f"GIT_CONFIG_VALUE_{count}"] = f"AUTHORIZATION: basic {basic}"
    env["GIT_CONFIG_COUNT"] = str(count + 1)
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def run(
    cmd: Sequence[str],
    cwd: Path,
    *,
    timeout: Optional[int] = None,
    check: bool = False,
    env: Optional[dict[str, str]] = None,
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        [str(part) for part in cmd],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    if check and result.returncode != 0:
        raise LoopError(
            f"Command failed ({result.returncode}): {' '.join(str(p) for p in cmd)}\n"
            f"{result.stdout}{result.stderr}"
        )
    return result


def split_nul_paths(stdout: str) -> list[str]:
    """Split ``git diff -z`` output into repository-relative paths."""
    return [part for part in stdout.split("\0") if part]


def protected_changes(git_fn, base_ref: str) -> list[str]:
    result = git_fn(
        "diff", "--name-only", "--no-renames", "-z", f"origin/{base_ref}...HEAD"
    )
    return policy.denied_paths(split_nul_paths(result.stdout))


def git_cmd(
    repo_root: Path,
    *args: str,
    check: bool = False,
    auth: bool = True,
) -> subprocess.CompletedProcess[str]:
    env = git_auth_env() if auth else build_command_env()
    return run(["git", *args], repo_root, check=check, env=env)


def head(loop: object) -> str:
    return loop._git("rev-parse", "HEAD", check=True).stdout.strip()  # type: ignore[attr-defined]


def is_dirty(loop: object) -> bool:
    return bool(loop._git("status", "--porcelain").stdout.strip())  # type: ignore[attr-defined]


def commits_ahead(loop: object) -> int:
    result = loop._git("rev-list", "--count", f"origin/{loop.base_ref}..HEAD")  # type: ignore[attr-defined]
    if result.returncode != 0:
        return 0
    try:
        return int(result.stdout.strip() or "0")
    except ValueError:
        return 0


def merge_in_progress(loop: object) -> bool:
    return loop._git("rev-parse", "-q", "--verify", "MERGE_HEAD").returncode == 0  # type: ignore[attr-defined]


def head_is_wip(loop: object) -> bool:
    result = loop._git(  # type: ignore[attr-defined]
        "log", "--no-merges", "-1", "--format=%B", f"origin/{loop.base_ref}..HEAD"  # type: ignore[attr-defined]
    )
    return result.returncode == 0 and has_wip_trailer(result.stdout)


def assert_protected_untouched(loop: object) -> None:
    changed = loop._protected_changes()  # type: ignore[attr-defined]
    if changed:
        raise LoopError(
            "The factory branch modifies protected verification scripts "
            f"({', '.join(changed)}). Merge that change to {loop.base_ref} via "  # type: ignore[attr-defined]
            "human review before running the factory again."
        )


def push_branch(loop: object) -> None:
    if not loop.push_enabled:  # type: ignore[attr-defined]
        print("Push disabled in agent job; publish job pushes later.", flush=True)
        return
    if loop._commits_ahead() <= 0:  # type: ignore[attr-defined]
        return
    result = loop._git("push", "origin", f"HEAD:refs/heads/{loop.branch}")  # type: ignore[attr-defined]
    if result.returncode != 0:
        raise LoopError(
            f"Could not push factory branch {loop.branch}:\n{result.stdout}{result.stderr}"  # type: ignore[attr-defined]
        )


def commit_remaining(loop: object, message: str) -> None:
    if not loop._is_dirty():  # type: ignore[attr-defined]
        return
    loop._git("add", "-A", check=True)  # type: ignore[attr-defined]
    if loop._merge_in_progress():  # type: ignore[attr-defined]
        result = loop._git("commit", "--no-edit")  # type: ignore[attr-defined]
    else:
        result = loop._git("commit", "-m", message)  # type: ignore[attr-defined]
    if result.returncode != 0:
        raise LoopError(f"Commit failed:\n{result.stdout}{result.stderr}")


def save_wip(loop: object, prev_head: str) -> None:
    """Preserve partial work before failing; callers must not mask their error."""
    if loop._merge_in_progress():  # type: ignore[attr-defined]
        loop._git("merge", "--abort")  # type: ignore[attr-defined]
    current = loop._head()  # type: ignore[attr-defined]
    dirty = loop._is_dirty()  # type: ignore[attr-defined]
    if current == prev_head and not dirty:
        return
    message = f"chore(factory): wip issue #{loop.issue_number} (attempt {loop.attempt_no})"  # type: ignore[attr-defined]
    if dirty:
        loop._git("add", "-A", check=True)  # type: ignore[attr-defined]
        result = loop._git("commit", "-m", message, "-m", WIP_TRAILER)  # type: ignore[attr-defined]
    else:
        result = loop._git("commit", "--allow-empty", "-m", message, "-m", WIP_TRAILER)  # type: ignore[attr-defined]
    if result.returncode != 0:
        raise LoopError(f"WIP commit failed:\n{result.stdout}{result.stderr}")
    loop._wip_saved = True  # type: ignore[attr-defined]
    protected = loop._protected_changes()  # type: ignore[attr-defined]
    if protected:
        print(
            "warning: WIP commit touches protected paths "
            f"({', '.join(protected)}); not pushing the branch.",
            file=sys.stderr,
            flush=True,
        )
        return
    loop._push_branch()  # type: ignore[attr-defined]


def sync_with_base_before_push(loop: object) -> None:
    """Fetch and merge the latest base branch so the push is never stale."""
    from scripts.factory.agent import _short

    fetch = loop._git("fetch", "origin", loop.base_ref)  # type: ignore[attr-defined]
    if fetch.returncode != 0:
        print(
            f"warning: could not fetch origin/{loop.base_ref} before push: "  # type: ignore[attr-defined]
            f"{_short(fetch.stderr)}",
            flush=True,
        )
        return
    ancestor = loop._git("merge-base", "--is-ancestor", f"origin/{loop.base_ref}", "HEAD")  # type: ignore[attr-defined]
    if ancestor.returncode == 0:
        return
    merge = loop._git("merge", "--no-edit", f"origin/{loop.base_ref}")  # type: ignore[attr-defined]
    if merge.returncode == 0:
        print(f"Merged latest origin/{loop.base_ref} before push.", flush=True)  # type: ignore[attr-defined]
        return
    if loop._merge_in_progress():  # type: ignore[attr-defined]
        loop._git("merge", "--abort")  # type: ignore[attr-defined]
    with contextlib.suppress(LoopError):
        loop._push_branch()  # type: ignore[attr-defined]
    raise LoopError(
        f"Could not merge latest origin/{loop.base_ref} before push:\n"  # type: ignore[attr-defined]
        f"{merge.stdout}{merge.stderr}"
    )


def push_after_sync(loop: object) -> None:
    loop._sync_with_base_before_push()  # type: ignore[attr-defined]
    loop._push_branch()  # type: ignore[attr-defined]


def merge_main(loop: object) -> str:
    """Merge origin/<base> into the branch; returns 'clean' or 'conflict'."""
    from scripts.factory.agent import _short

    fetch = loop._git("fetch", "origin", loop.base_ref)  # type: ignore[attr-defined]
    if fetch.returncode != 0:
        print(
            f"warning: could not fetch origin/{loop.base_ref}: {_short(fetch.stderr)}",  # type: ignore[attr-defined]
            flush=True,
        )
    ancestor = loop._git("merge-base", "--is-ancestor", f"origin/{loop.base_ref}", "HEAD")  # type: ignore[attr-defined]
    if ancestor.returncode == 0:
        return "clean"
    merge = loop._git("merge", "--no-edit", f"origin/{loop.base_ref}")  # type: ignore[attr-defined]
    if merge.returncode == 0:
        print(f"Merged origin/{loop.base_ref} into {loop.branch}.")  # type: ignore[attr-defined]
        loop._push_branch()  # type: ignore[attr-defined]
        return "clean"
    if loop._merge_in_progress():  # type: ignore[attr-defined]
        conflicted = loop._git("diff", "--name-only", "--diff-filter=U")  # type: ignore[attr-defined]
        files = [line.strip() for line in conflicted.stdout.splitlines() if line.strip()]
        loop._conflict_files = files  # type: ignore[attr-defined]
        print(f"Merge conflict with origin/{loop.base_ref}: {', '.join(files)}")  # type: ignore[attr-defined]
        return "conflict"
    raise LoopError(
        f"Could not merge origin/{loop.base_ref}:\n{merge.stdout}{merge.stderr}"  # type: ignore[attr-defined]
    )


def has_conflict_leftovers(loop: object) -> bool:
    files = list(loop._conflict_files)  # type: ignore[attr-defined]
    if not files:
        conflicted = loop._git("diff", "--name-only", "--diff-filter=U")  # type: ignore[attr-defined]
        files = [line.strip() for line in conflicted.stdout.splitlines() if line.strip()]
    for rel in files:
        path = loop.repo_root / rel  # type: ignore[attr-defined]
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for line in text.splitlines():
            if (
                line.startswith("<<<<<<< ")
                or line.startswith(">>>>>>> ")
                or line.strip() == "======="
            ):
                print(f"Unresolved conflict marker in {rel}: {line}")
                return True
    return False


def abort_merge(loop: object) -> None:
    if loop._merge_in_progress():  # type: ignore[attr-defined]
        loop._git("merge", "--abort")  # type: ignore[attr-defined]


def bundle_refs(repo_root: Path, bundle_path: Path) -> list[str]:
    result = git_cmd(repo_root, "bundle", "list-heads", str(bundle_path), auth=False)
    if result.returncode != 0:
        raise PublishError(f"Invalid git bundle: {result.stderr.strip()}")
    refs: list[str] = []
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) == 2:
            refs.append(parts[1])
    return refs


def validate_bundle(
    repo_root: Path,
    bundle_path: Path,
    *,
    expected_branch: str,
    deny_base_ref: str,
    remote_ref: Optional[str] = None,
) -> str:
    """Verify the bundle and return the incoming commit SHA.

    Rejects unexpected refs, non-descending updates and denylisted diffs.
    """
    if not bundle_path.is_file():
        raise PublishError("branch bundle missing from artifact")
    expected_ref = f"refs/heads/{expected_branch}"
    refs = bundle_refs(repo_root, bundle_path)
    if refs != [expected_ref]:
        raise PublishError(
            f"Unexpected bundle refs: expected only {expected_ref}, got {refs}"
        )
    verify = git_cmd(repo_root, "bundle", "verify", str(bundle_path), auth=False)
    if verify.returncode != 0:
        raise PublishError(f"git bundle verify failed: {verify.stderr.strip()}")
    fetch_ref = f"refs/factory/incoming/{expected_branch.replace('/', '-')}"
    fetch = git_cmd(
        repo_root,
        "fetch",
        "--no-tags",
        "--force",
        str(bundle_path),
        f"{expected_ref}:{fetch_ref}",
    )
    if fetch.returncode != 0:
        raise PublishError(f"Could not fetch bundle: {fetch.stderr.strip()}")
    head = git_cmd(repo_root, "rev-parse", fetch_ref, check=True).stdout.strip()
    if remote_ref:
        ancestor = git_cmd(
            repo_root, "merge-base", "--is-ancestor", remote_ref, head, auth=False
        )
        if ancestor.returncode != 0:
            raise PublishError(
                f"Remote branch {remote_ref} is not an ancestor of the incoming commit"
            )
    base = git_cmd(repo_root, "rev-parse", deny_base_ref, check=True).stdout.strip()
    merge_base = git_cmd(repo_root, "merge-base", base, head, auth=False)
    if merge_base.returncode != 0:
        raise PublishError("Incoming commit has no merge base with the base branch")
    diff = git_cmd(
        repo_root,
        "diff",
        "--name-only",
        "--no-renames",
        "-z",
        merge_base.stdout.strip(),
        head,
        auth=False,
    )
    if diff.returncode != 0:
        raise PublishError(f"Could not diff incoming commit: {diff.stderr.strip()}")
    denied = policy.denied_paths(split_nul_paths(diff.stdout))
    if denied:
        raise PublishError(
            "Incoming branch touches denylisted paths: " + ", ".join(denied)
        )
    return head
