"""Safe shallow clone of remote repositories for scanning.

Only https URLs on a small allow-list of hosts are accepted. The clone never runs
repository-controlled code: hooks and fsmonitor are disabled, submodules are not
fetched, and the work tree lives in a temporary directory that is always removed.
"""
# Feature: OZ-015

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import tempfile
import urllib.parse
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .repo import _git_exe

HOSTS = frozenset({"github.com", "gitlab.com", "codeberg.org", "bitbucket.org"})
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_BRANCH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/+-]*$")
UNSUPPORTED = "unsupported URL: only https://github.com, gitlab.com, codeberg.org, bitbucket.org"
_USERINFO = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*://)[^/?#\s@]*@")
_URL_LIKE = re.compile(r"^(?:[A-Za-z][A-Za-z0-9+.-]*://|[^/\\\s@:]+@[^/\\\s:]+:)")


def redact_url(text: str) -> str:
    """Mask the user:password part of every URL in text with ***."""
    return _USERINFO.sub(r"\1***@", text) if isinstance(text, str) else text


def looks_like_url(target: str) -> bool:
    """True for scheme://... and user@host:path targets, which are never local paths."""
    return isinstance(target, str) and bool(_URL_LIKE.match(target))


def target_error(target: str) -> str:
    """Why a URL-looking target was rejected (credentials masked), for error messages."""
    try:
        parse_target(target)
    except ValueError as exc:
        reason = str(exc)
    else:
        reason = "not a valid repository URL"
    return f"{reason}: {redact_url(target)}"


def parse_target(url: str) -> tuple[str, str, str, str | None]:
    """Return (host, owner, repo, branch|None) or raise ValueError."""
    if not isinstance(url, str) or not url.startswith("https://"):
        raise ValueError(UNSUPPORTED)
    if any(c.isspace() or ord(c) < 32 or c in "\\" for c in url):
        raise ValueError("invalid characters in URL")
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise ValueError(f"invalid URL: {exc}") from None
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise ValueError("credentials in URLs are not allowed")
    if port is not None:
        raise ValueError("custom ports are not allowed")
    if parts.query or parts.fragment:
        raise ValueError("query strings and fragments are not allowed")
    host = (parts.hostname or "").lower()
    if host not in HOSTS:
        raise ValueError(f"{UNSUPPORTED} (got host {host or '(none)'})")
    segs = [s for s in parts.path.split("/")]
    if segs and segs[-1] == "":
        segs.pop()
    if not segs or segs[0] != "":
        raise ValueError("URL must look like https://host/owner/repo")
    segs = segs[1:]
    if len(segs) < 2:
        raise ValueError("URL must look like https://host/owner/repo")
    owner, repo, rest = segs[0], segs[1], segs[2:]
    if repo.endswith(".git"):
        repo = repo[:-4]
    if not _NAME.fullmatch(owner) or not _NAME.fullmatch(repo) or ".." in owner or ".." in repo:
        raise ValueError("invalid owner or repository name")
    branch = None
    if rest:
        if rest[0] != "tree" or len(rest) < 2:
            raise ValueError("only /tree/<branch> paths are supported")
        branch = "/".join(rest[1:])
        if not _BRANCH.fullmatch(branch) or ".." in branch or branch.endswith(("/", ".lock")) or "//" in branch:
            raise ValueError("invalid branch name")
    return host, owner, repo, branch


def parse_url(url: str) -> tuple[str, str, str]:
    """Return (host, owner, repo) or raise ValueError."""
    return parse_target(url)[:3]


def is_remote(target: str) -> bool:
    """True when target is a valid, supported remote URL."""
    try:
        parse_target(target)
    except ValueError:
        return False
    return True


def _rmtree(path: Path) -> None:
    def onerror(func, p, _exc):  # read-only .git files on Windows
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except OSError:
            pass

    shutil.rmtree(path, onerror=onerror)


def _clone_cmd(exe: str, url: str, dest: str, branch: str | None) -> list[str]:
    cmd = [
        exe,
        "-c", "protocol.allow=never",
        "-c", "protocol.https.allow=always",
        "-c", f"core.hooksPath={os.devnull}",
        "-c", "core.fsmonitor=false",
        "-c", "submodule.recurse=false",
        "clone", "--depth", "1", "--single-branch", "--no-tags", "--filter=blob:limit=5m",
    ]
    if branch:
        cmd += ["--branch", branch]
    return [*cmd, "--", url, dest]


@contextmanager
def clone(url: str, timeout: float = 120) -> Iterator[Path]:
    """Shallow-clone url into a temporary directory, yield its path, always delete it."""
    host, owner, repo, branch = parse_target(url)
    clean_url = f"https://{host}/{owner}/{repo}.git"
    exe = _git_exe()
    if exe is None:
        raise RuntimeError("git was not found on PATH; it is required to scan remote repositories")
    tmp = Path(tempfile.mkdtemp(prefix="firstglance-"))
    try:
        dest = tmp / "repo"
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env["GIT_TERMINAL_PROMPT"] = "0"
        env["GIT_ASKPASS"] = ""
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        try:
            proc = subprocess.run(
                _clone_cmd(exe, clean_url, str(dest), branch),
                capture_output=True, timeout=timeout, env=env, stdin=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"clone of {clean_url} timed out after {timeout:g}s") from None
        except OSError as exc:
            raise RuntimeError(f"could not run git: {exc}") from None
        if proc.returncode != 0:
            err = (proc.stderr or b"").decode("utf-8", "replace").strip().splitlines()
            text = " ".join(err)
            m = re.search(r"Remote branch (\S+) not found", text)
            if m:
                raise RuntimeError(f"branch not found: {m.group(1)} in {clean_url}")
            if re.search(r"not found|could not read (?:Username|Password)|terminal prompts disabled|"
                         r"Authentication failed|returned error: 40[134]|does not exist", text, re.I):
                raise RuntimeError(f"repository not found or not public: {clean_url}")
            msg = redact_url(err[-1]) if err else f"git exited with code {proc.returncode}"
            raise RuntimeError(f"clone of {clean_url} failed: {msg[:300]}")
        yield dest
    finally:
        _rmtree(tmp)


def scan_extra(scan_fn) -> dict:
    """Keyword arguments for scanning an untrusted clone: ignore config files that live in the repository."""
    import inspect

    try:
        params = inspect.signature(scan_fn).parameters
    except (TypeError, ValueError):
        return {}
    if "use_repo_config" in params or any(p.kind is p.VAR_KEYWORD for p in params.values()):
        return {"use_repo_config": False}
    return {}
