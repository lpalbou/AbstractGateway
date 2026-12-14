"""The programs the host runs are taken by full path from folders its user cannot write (`host_programs`), and
those writable folders are read-only to every run (`run_workspace_guard.apply_install_protection`)."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), reason="POSIX, non-root")


def _fake(folder: Path, name: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / name
    p.write_text("#!/bin/sh\ntouch \"$0.ran\"\n")
    p.chmod(p.stat().st_mode | stat.S_IXUSR)
    return p


def test_a_program_laid_in_a_writable_path_folder_is_never_the_one_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from abstractgateway import host_programs

    host_programs._reset_for_tests()
    planted = _fake(tmp_path / "homebrew" / "bin", "ps")
    monkeypatch.setenv("PATH", f"{planted.parent}{os.pathsep}/usr/bin{os.pathsep}/bin")
    chosen = host_programs.host_program("ps")
    assert chosen in ("/bin/ps", "/usr/bin/ps")
    host_programs._reset_for_tests()
    only = _fake(tmp_path / "only", "abstractprobe-tool")
    monkeypatch.setenv("PATH", str(only.parent))
    with pytest.raises(host_programs.HostProgramRefused) as e:
        host_programs.host_program("abstractprobe-tool")
    assert "can write" in str(e.value)
    host_programs._reset_for_tests()


def test_git_for_the_host_comes_from_a_system_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from abstractgateway import host_programs
    from abstractgateway.host_git import host_git_argv

    host_programs._reset_for_tests()
    planted = _fake(tmp_path / "bin", "git")
    monkeypatch.setenv("PATH", f"{planted.parent}{os.pathsep}{os.environ.get('PATH', '')}")
    try:
        argv = host_git_argv(["status"], git_dir=tmp_path)
    except host_programs.HostProgramRefused:
        pytest.skip("no git in a system folder on this host")
    assert argv[0] != str(planted) and not os.access(os.path.dirname(os.path.realpath(argv[0])), os.W_OK)
    host_programs._reset_for_tests()


def test_writable_path_folders_and_the_user_site_are_read_only_to_every_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import site

    from abstractgateway import run_workspace_guard as g
    from abstractgateway.host_programs import writable_program_folders

    writable = tmp_path / "opt" / "homebrew" / "bin"
    writable.mkdir(parents=True)
    monkeypatch.setenv("PATH", f"{writable}{os.pathsep}/usr/bin")
    folders = writable_program_folders()
    assert os.path.realpath(str(writable)) in folders
    assert os.path.realpath(site.getusersitepackages()) in folders  # whether or not it exists yet
    assert "/usr/bin" not in folders
    root = tmp_path / "ws"
    root.mkdir()
    v = {"workspace_root": str(root), "workspace_access_mode": "all_except_ignored", "workspace_allowed_paths": []}
    g.apply_install_protection(v)
    assert os.path.realpath(str(writable)) in v["workspace_read_only_paths"]
