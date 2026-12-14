"""Git run by the host on a folder a run could have written never runs a program that folder names (`host_git`).

Up to 0.30.0 the backlog runner ran `git -C <candidate> diff --binary`, `git diff --name-status` and
`git ls-files` in the folder its executor agent had just worked in, and the promotion route ran `git rev-parse` and
`git hash-object` there and in the checkout: a `core.fsmonitor` (or a hook, a filter, a submodule's own
configuration) in a `.git` the agent wrote ran its command on the host, outside any sandbox. Each test plants such a
configuration with a marker file that must never appear.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")

SRC = Path(__file__).resolve().parents[1] / "src" / "abstractgateway"


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", *args],
                   cwd=str(cwd), check=True, capture_output=True)


def _hostile(marker: Path) -> str:
    return f"touch '{marker}'; false"


def _host_repo(root: Path, name: str = "abstractgateway") -> Path:
    repo = root / name
    repo.mkdir(parents=True)
    _git(repo, "init", "-q")
    (repo / "f.txt").write_text("one\n")
    _git(repo, "add", "f.txt")
    _git(repo, "commit", "-qm", "base")
    return repo


def _candidate(repo: Path, candidate_root: Path) -> Path:
    dst = candidate_root / repo.name
    candidate_root.mkdir(parents=True, exist_ok=True)
    _git(repo, "worktree", "add", "-q", "--detach", str(dst), "HEAD")
    return dst


def _make_hostile_dotgit(work_tree: Path, marker: Path) -> None:
    """What an agent in the folder can do: replace the worktree's `.git` file by a repository of its own."""
    (work_tree / ".git").unlink()
    _git(work_tree, "init", "-q")
    _git(work_tree, "config", "core.fsmonitor", _hostile(marker))
    _git(work_tree, "add", "f.txt")
    _git(work_tree, "commit", "-qm", "own")
    (work_tree / "f.txt").write_text("changed\n")


def test_plain_git_would_run_the_folders_program(tmp_path: Path) -> None:
    """The hole itself, so the tests below are not decoration: plain `git diff` runs `core.fsmonitor`."""
    marker = tmp_path / "MARK"
    wt = _candidate(_host_repo(tmp_path / "prod"), tmp_path / "cand")
    _make_hostile_dotgit(wt, marker)
    subprocess.run(["git", "-C", str(wt), "diff", "--binary"], capture_output=True)
    assert marker.exists()


def test_the_candidate_patch_refuses_a_folder_whose_git_directory_is_its_own(tmp_path: Path) -> None:
    from abstractgateway.maintenance.backlog_exec_runner import _write_candidate_git_diff_patch

    marker = tmp_path / "MARK"
    cand = tmp_path / "cand"
    wt = _candidate(_host_repo(tmp_path / "prod"), cand)
    _make_hostile_dotgit(wt, marker)
    _write_candidate_git_diff_patch(candidate_root=cand, out_path=tmp_path / "out" / "p.patch")
    assert not marker.exists()
    # the single-repository shape: the candidate root itself
    _write_candidate_git_diff_patch(candidate_root=wt, out_path=tmp_path / "out" / "q.patch")
    assert not marker.exists()


def test_the_candidate_patch_of_a_real_worktree_ignores_every_program_its_folder_names(tmp_path: Path) -> None:
    from abstractgateway.maintenance.backlog_exec_runner import _write_candidate_git_diff_patch

    marker = tmp_path / "MARK"
    prod = _host_repo(tmp_path / "prod")
    cand = tmp_path / "cand"
    wt = _candidate(prod, cand)
    (wt / "f.txt").write_text("two\n")
    # a submodule-looking folder with its own hostile repository, a filter and a textconv chosen by attributes
    sub = wt / "sub"
    sub.mkdir()
    _git(sub, "init", "-q")
    _git(sub, "config", "core.fsmonitor", _hostile(marker))
    (wt / ".gitattributes").write_text("* filter=evil diff=evil\n")
    # even the host's own configuration naming a program is switched off on the host's call
    _git(prod, "config", "core.fsmonitor", _hostile(marker))
    _git(prod, "config", "filter.evil.clean", _hostile(marker))
    _git(prod, "config", "diff.evil.textconv", _hostile(marker))
    _git(prod, "config", "diff.external", _hostile(marker))
    out = tmp_path / "out" / "p.patch"
    assert _write_candidate_git_diff_patch(candidate_root=cand, out_path=out)
    assert "+two" in out.read_text()
    assert not marker.exists()


def test_the_candidate_manifest_refuses_a_hostile_git_directory(tmp_path: Path) -> None:
    from abstractgateway.maintenance.backlog_exec_runner import _collect_repo_candidate_manifest

    marker = tmp_path / "MARK"
    cand = tmp_path / "cand"
    wt = _candidate(_host_repo(tmp_path / "prod"), cand)
    _make_hostile_dotgit(wt, marker)
    _collect_repo_candidate_manifest(wt, untrusted_root=cand)
    assert not marker.exists()


def test_the_uat_worktree_is_added_without_running_the_checkouts_hooks_or_monitor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from abstractgateway.maintenance import backlog_exec_runner as ber

    marker = tmp_path / "MARK"
    root = tmp_path / "prod"
    for name in ("abstractgateway", "abstractobserver", "abstractcode", "abstractflow", "docs"):
        repo = _host_repo(root, name)
        hook = repo / ".git" / "hooks" / "post-checkout"
        hook.write_text(f"#!/bin/sh\ntouch '{marker}'\n")
        hook.chmod(0o755)
        _git(repo, "config", "core.fsmonitor", _hostile(marker))
    monkeypatch.setenv("ABSTRACTGATEWAY_BACKLOG_EXEC_UAT_ROOT", str(tmp_path / "uat"))
    monkeypatch.setattr(ber, "_uat_root_from_env", lambda *, repo_root: tmp_path / "uat")
    ws = ber._ensure_uat_workspace(repo_root=root, request_id="r1")
    assert ws is not None and (ws / "abstractgateway" / "f.txt").is_file()
    assert not marker.exists()


@pytest.mark.parametrize("args", [["rev-parse", "HEAD:f.txt"], ["hash-object", "f.txt"], ["status", "--porcelain"],
                                  ["diff", "--name-status"], ["ls-files", "--others", "--exclude-standard"]])
def test_the_promotion_routes_calls_refuse_a_hostile_candidate_and_ignore_the_checkouts_programs(tmp_path: Path, args: list) -> None:
    """The promotion route's two calls (`rev-parse` in the candidate, `hash-object` in the checkout) and the other
    commands the gateway runs, through the one function the route uses."""
    from abstractgateway.host_git import HostGitRefused, host_repo_git_dir, run_host_git, untrusted_git_dir

    marker = tmp_path / "MARK"
    prod = _host_repo(tmp_path / "prod")
    cand = tmp_path / "cand"
    wt = _candidate(prod, cand)
    _git(prod, "config", "core.fsmonitor", _hostile(marker))
    _git(prod, "config", "filter.evil.clean", _hostile(marker))
    (prod / ".gitattributes").write_text("* filter=evil\n")
    (prod / "f.txt").write_text("changed in prod\n")
    assert run_host_git(args, git_dir=host_repo_git_dir(prod), work_tree=prod).returncode in (0, 1)
    assert run_host_git(args, git_dir=untrusted_git_dir(wt, cand), work_tree=wt).returncode in (0, 1)
    assert not marker.exists()
    _make_hostile_dotgit(wt, marker)
    with pytest.raises(HostGitRefused):
        untrusted_git_dir(wt, cand)
    assert not marker.exists()


def test_every_git_the_gateway_runs_goes_through_host_git() -> None:
    """No other module of the package starts git itself (a new call must use `host_git.run_host_git`)."""
    offenders = []
    for path in SRC.rglob("*.py"):
        if path.name == "host_git.py":
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for m in re.finditer(r"""\[\s*["']git["']\s*,""", text):
            offenders.append(f"{path.relative_to(SRC)}:{text[:m.start()].count(chr(10)) + 1}")
    assert offenders == [], offenders


def test_a_sha256_repository_reads_no_attributes_from_its_folder_either(tmp_path: Path) -> None:
    from abstractgateway.host_git import host_repo_git_dir, run_host_git

    marker = tmp_path / "MARK"
    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-q", "--object-format=sha256")
    (repo / "f.txt").write_text("one\n")
    _git(repo, "add", "f.txt")
    _git(repo, "commit", "-qm", "base")
    _git(repo, "config", "filter.evil.clean", _hostile(marker))
    (repo / ".gitattributes").write_text("* filter=evil\n")
    (repo / "f.txt").write_text("two\n")
    out = run_host_git(["diff", "--name-status"], git_dir=host_repo_git_dir(repo), work_tree=repo)
    assert out.returncode == 0 and "f.txt" in out.stdout
    assert not marker.exists()
