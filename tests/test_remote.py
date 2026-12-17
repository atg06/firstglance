import subprocess
from pathlib import Path

import pytest

from firstglance import remote

pytestmark = pytest.mark.oz("OZ-015")

GOOD = [
    ("https://github.com/o/r", ("github.com", "o", "r")),
    ("https://github.com/o/r.git", ("github.com", "o", "r")),
    ("https://github.com/o/r/", ("github.com", "o", "r")),
    ("https://gitlab.com/o/r/tree/main", ("gitlab.com", "o", "r")),
    ("https://codeberg.org/o/r.git", ("codeberg.org", "o", "r")),
    ("https://bitbucket.org/o/r", ("bitbucket.org", "o", "r")),
    ("https://GitHub.com/o/r", ("github.com", "o", "r")),
]
BAD = [
    "http://github.com/o/r", "ssh://git@github.com/o/r", "file:///etc/passwd", "git@github.com:o/r.git",
    "javascript:alert(1)", "https://user:pw@github.com/o/r", "https://user@github.com/o/r",
    "https://example.com/o/r", "https://github.com.evil.com/o/r", "o/r", "", "https://github.com/o",
    "https://github.com/o/r/issues", "https://github.com/o/r?x=1", "https://github.com/../r",
    "https://github.com:8080/o/r", "https://github.com/o/r/tree/--upload-pack=x",
]


@pytest.mark.parametrize("url,expected", GOOD)
def test_parse_url_accepts(url, expected):
    assert remote.parse_url(url) == expected
    assert remote.is_remote(url)


@pytest.mark.parametrize("url", BAD)
def test_parse_url_rejects(url):
    with pytest.raises(ValueError):
        remote.parse_url(url)
    assert not remote.is_remote(url)


def test_branch_is_returned():
    assert remote.parse_target("https://github.com/o/r/tree/feat/x")[3] == "feat/x"
    assert remote.parse_target("https://github.com/o/r")[3] is None


def _fake_run(calls, rc=0, exc=None):
    def run(cmd, **kw):
        calls.append((cmd, kw))
        if exc:
            raise exc
        if rc == 0:
            Path(cmd[-1]).mkdir(parents=True)
            (Path(cmd[-1]) / "f.txt").write_text("x")
        return subprocess.CompletedProcess(cmd, rc, b"", b"fatal: repository not found\n")
    return run


def test_clone_command_is_safe(monkeypatch):
    calls = []
    monkeypatch.setattr(remote.subprocess, "run", _fake_run(calls))
    with remote.clone("https://github.com/o/r/tree/dev") as path:
        assert (path / "f.txt").exists()
    cmd, kw = calls[0]
    assert Path(cmd[0]).is_absolute()
    joined = " ".join(cmd)
    for opt in ("protocol.allow=never", "protocol.https.allow=always", "core.fsmonitor=false",
                "submodule.recurse=false", "--depth 1", "--single-branch", "--no-tags",
                "--filter=blob:limit=5m", "--branch dev"):
        assert opt in joined
    assert any(a.startswith("core.hooksPath=") for a in cmd)
    assert cmd[-3] == "--" and cmd[-2] == "https://github.com/o/r.git"
    assert kw["env"]["GIT_TERMINAL_PROMPT"] == "0" and kw["env"]["GIT_ASKPASS"] == ""
    assert kw["timeout"] == 120


def test_clone_failure_raises(monkeypatch):
    monkeypatch.setattr(remote.subprocess, "run", _fake_run([], rc=128))
    with pytest.raises(RuntimeError, match="not found"), remote.clone("https://github.com/o/r"):
        pass


def test_clone_timeout_raises(monkeypatch):
    exc = subprocess.TimeoutExpired("git", 1)
    monkeypatch.setattr(remote.subprocess, "run", _fake_run([], exc=exc))
    with pytest.raises(RuntimeError, match="timed out"), remote.clone("https://github.com/o/r", timeout=1):
        pass


def test_clone_rejects_bad_url_without_running(monkeypatch):
    calls = []
    monkeypatch.setattr(remote.subprocess, "run", _fake_run(calls))
    with pytest.raises(ValueError), remote.clone("http://github.com/o/r"):
        pass
    assert calls == []


@pytest.mark.parametrize("fail", [False, True])
def test_directory_is_removed(monkeypatch, fail):
    monkeypatch.setattr(remote.subprocess, "run", _fake_run([]))
    seen = {}
    try:
        with remote.clone("https://github.com/o/r") as path:
            seen["p"] = path
            (path / ".git").mkdir()
            ro = path / ".git" / "pack.idx"
            ro.write_text("x")
            ro.chmod(0o444)
            if fail:
                raise KeyError("boom")
    except KeyError:
        pass
    assert not seen["p"].exists() and not seen["p"].parent.exists()


def test_redact_url_masks_userinfo():
    assert remote.redact_url("https://user:s3cret@github.com/o/r") == "https://***@github.com/o/r"
    assert "s3cret" not in remote.redact_url("clone of ssh://git:s3cret@host/x failed")
    assert remote.redact_url("https://github.com/o/r") == "https://github.com/o/r"
    assert remote.redact_url("/tmp/a@b/c") == "/tmp/a@b/c"


@pytest.mark.parametrize("target,yes", [
    ("https://x/y", True), ("ssh://git@github.com/o/r", True), ("file:///etc/passwd", True),
    ("git@github.com:o/r.git", True), ("user@host:path", True), ("javascript:alert(1)", False),
    ("./rel/dir", False), ("/abs/dir", False), ("C:\\work\\repo", False), ("dir@v2/x", False),
])
def test_looks_like_url(target, yes):
    assert remote.looks_like_url(target) is yes


def test_reject_reasons():
    assert "unsupported URL: only https://github.com, gitlab.com, codeberg.org, bitbucket.org" in remote.target_error("http://github.com/o/r")
    assert "unsupported URL" in remote.target_error("git@github.com:o/r.git")
    assert "unsupported URL" in remote.target_error("https://example.com/o/r")
    msg = remote.target_error("https://user:s3cret@github.com/o/r")
    assert "credentials in URLs are not allowed" in msg and "s3cret" not in msg and "***" in msg


@pytest.mark.parametrize("stderr", [
    b"fatal: could not read Username for 'https://github.com': terminal prompts disabled\n",
    b"remote: Repository not found.\nfatal: repository 'https://github.com/o/r.git/' not found\n",
])
def test_clone_missing_repo_message(monkeypatch, stderr):
    def run(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 128, b"", stderr)

    monkeypatch.setattr(remote.subprocess, "run", run)
    with pytest.raises(RuntimeError) as ei, remote.clone("https://github.com/o/r"):
        pass
    assert str(ei.value) == "repository not found or not public: https://github.com/o/r.git"


def test_scan_extra_detects_parameter():
    def with_it(path, use_repo_config=True):
        pass

    def without(path):
        pass

    def kw(path, **kwargs):
        pass

    assert remote.scan_extra(with_it) == {"use_repo_config": False}
    assert remote.scan_extra(kw) == {"use_repo_config": False}
    assert remote.scan_extra(without) == {}
