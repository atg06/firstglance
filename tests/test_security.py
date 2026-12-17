import os
import stat
import sys

import pytest

from firstglance import repo as repo_mod
from firstglance.repo import Repo, run_git

pytestmark = pytest.mark.oz("OZ-002")


def test_oz002_git_exe_skips_relative_and_cwd(tmp_path, monkeypatch):
    fake = tmp_path / "git"
    marker = tmp_path / "pwned"
    fake.write_text(f"#!/bin/sh\ntouch {marker}\n")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    rel = tmp_path / "bin"
    rel.mkdir()
    (rel / "git").write_text(f"#!/bin/sh\ntouch {marker}\n")
    (rel / "git").chmod(0o755)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", os.pathsep.join([".", "bin", ""]))
    repo_mod._git_exe.cache_clear()
    try:
        assert repo_mod._git_exe() is None
        assert run_git(tmp_path, "status") is None
        assert not marker.exists()
    finally:
        repo_mod._git_exe.cache_clear()


def test_oz002_git_exe_uses_absolute_entry(tmp_path, monkeypatch):
    d = tmp_path / "abs"
    d.mkdir()
    name = "git.exe" if os.name == "nt" else "git"
    (d / name).write_text("#!/bin/sh\n")
    (d / name).chmod(0o755)
    monkeypatch.setenv("PATH", os.pathsep.join(["bin", str(d)]))
    repo_mod._git_exe.cache_clear()
    try:
        assert repo_mod._git_exe() == str(d / name)
    finally:
        repo_mod._git_exe.cache_clear()


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_oz002_symlink_outside_repo_not_read(tmp_path):
    outside = tmp_path / "disarisi.txt"
    outside.write_text("SECRET")
    root = tmp_path / "proj"
    root.mkdir()
    (root / "README.md").symlink_to(outside)
    (root / "ok.txt").write_text("fine")
    (root / "link_ok.txt").symlink_to(root / "ok.txt")
    r = Repo(root)
    assert r.text("README.md") is None
    assert r.size("README.md") == 0
    assert r.text("ok.txt") == "fine"
    assert r.text("link_ok.txt") == "fine"


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_oz002_symlink_into_dot_git_not_read(tmp_path):
    root = tmp_path / "proj"
    (root / ".git").mkdir(parents=True)
    (root / ".git" / "config").write_text("[core]")
    (root / "cfg.txt").symlink_to(root / ".git" / "config")
    r = Repo(root)
    assert r.text("cfg.txt") is None
    assert r.size("cfg.txt") == 0
    assert r.text(".git/config") is None
