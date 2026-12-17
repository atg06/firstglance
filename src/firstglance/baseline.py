"""Baseline / PR diff: scan a git ref and compare it with the working tree."""
# Feature: OZ-013

from __future__ import annotations

import os
import re
import subprocess
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from .engine import Report, scan
from .repo import _SAFE_GIT, _git_exe, run_git
from .reporters import _md_escape, _term_safe

MAX_LINES = 20
MAX_ARCHIVE_BYTES = 1 << 30
MAX_FILE_COUNT = 200_000
_FILE_MODES = {"100644": 0o644, "100755": 0o755}

Finding5 = tuple[str, str, str, "str | None", "int | None"]


def _git_bytes(root: Path, *args: str, timeout: float = 120, stdin: bytes | None = None) -> bytes | None:
    """Like repo.run_git but returns raw stdout (binary safe) and can feed stdin."""
    exe = _git_exe()
    if exe is None:
        return None
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_OPTIONAL_LOCKS"] = "0"
    try:
        out = subprocess.run(
            [exe, *_SAFE_GIT, "-C", str(root), *args],
            capture_output=True, timeout=timeout, env=env,
            input=stdin if stdin is not None else None,
            stdin=None if stdin is not None else subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0 or len(out.stdout) > MAX_ARCHIVE_BYTES:
        return None
    return out.stdout


def _safe_rel(name: str) -> PurePosixPath:
    """Validate a repo-relative path: no absolute, '..', empty or drive-letter parts."""
    n = name.replace("\\", "/")
    parts = PurePosixPath(n).parts
    if (not parts or n.startswith("/") or ".." in parts or "" in n.split("/")
            or re.match(r"^[A-Za-z]:", parts[0]) or "\x00" in n):
        raise ValueError(f"unsafe path in git tree: {name}")
    return PurePosixPath(*parts)


def _list_blobs(top: Path, commit: str, prefix: str) -> list[tuple[str, str, str]] | None:
    """(mode, sha, path) of regular files at ``commit``; symlinks/submodules skipped."""
    args = ["ls-tree", "-r", "-l", "-z", "--full-tree", commit]
    if prefix:
        args += ["--", prefix + "/"]
    raw = _git_bytes(top, *args)
    if raw is None:
        return None
    out: list[tuple[str, str, str]] = []
    total = 0
    for rec in raw.split(b"\0"):
        if not rec:
            continue
        meta, _, path = rec.partition(b"\t")
        fields = meta.decode("ascii", "replace").split()
        if len(fields) != 4 or fields[1] != "blob" or fields[0] not in _FILE_MODES:
            continue  # symlink (120000), submodule (160000), anything unusual
        total += int(fields[3]) if fields[3].isdigit() else 0
        if total > MAX_ARCHIVE_BYTES or len(out) >= MAX_FILE_COUNT:
            raise ValueError("git tree too large to scan")
        out.append((fields[0], fields[2], os.fsdecode(path)))
    return out


def _read_blobs(top: Path, shas: list[str]) -> dict[str, bytes]:
    """Read blobs through ``git cat-file --batch`` (no export-ignore / attributes involved)."""
    if not shas:
        return {}
    raw = _git_bytes(top, "cat-file", "--batch", stdin=("\n".join(shas) + "\n").encode("ascii"))
    if raw is None:
        raise ValueError("cannot read git objects")
    blobs: dict[str, bytes] = {}
    pos = 0
    for sha in shas:
        nl = raw.find(b"\n", pos)
        if nl < 0:
            raise ValueError("truncated git cat-file output")
        header = raw[pos:nl].split()
        if len(header) != 3 or header[1] != b"blob":
            raise ValueError(f"cannot read git object {sha}")
        size = int(header[2])
        blobs[sha] = raw[nl + 1: nl + 1 + size]
        pos = nl + 1 + size + 1
    return blobs


def _mirror_git_index(dest: Path) -> None:
    """Make the temp dir a throwaway git repo (index only, no hooks/templates) so that
    git-dependent rules (tracked files, junk, large files) see the same facts as for the
    real checkout and the comparison is symmetric. Best effort."""
    if _git_bytes(dest, "init", "-q", "--template=") is None:
        return
    _git_bytes(dest, "add", "-A", "-f", "--", ".")


def scan_ref(path: str, ref: str, **scan_kwargs) -> Report:
    """Scan the regular files of ``ref`` (ls-tree + cat-file -> temp dir), never the working tree."""
    root = Path(path)
    if not root.is_dir():
        raise NotADirectoryError(str(path))
    root = root.resolve()
    if (run_git(root, "rev-parse", "--is-inside-work-tree") or "").strip() != "true":
        raise ValueError(f"not a git repository: {path}")
    ok = run_git(root, "rev-parse", "--verify", "--quiet", ref + "^{commit}") if ref and not ref.startswith("-") else None
    if not ok or not ok.strip():
        msg = f"unknown git ref: {ref}"
        if (run_git(root, "rev-parse", "--is-shallow-repository") or "").strip() == "true":
            msg += " (this is a shallow clone; fetch more history, e.g. actions/checkout with fetch-depth: 0)"
        raise ValueError(msg)
    commit = ok.strip()
    top = (run_git(root, "rev-parse", "--show-toplevel") or "").strip()
    prefix = (run_git(root, "rev-parse", "--show-prefix") or "").strip().strip("/")
    if not top:
        raise ValueError(f"not a git repository: {path}")
    entries = _list_blobs(Path(top), commit, prefix)
    if entries is None:
        raise ValueError(f"cannot read git ref: {ref}")
    entries = [(m, sha, _safe_rel(p)) for m, sha, p in entries]  # validate before writing anything
    with tempfile.TemporaryDirectory(prefix="firstglance-baseline-") as tmp:
        dest = Path(tmp)
        blobs = _read_blobs(Path(top), list(dict.fromkeys(sha for _, sha, _ in entries)))
        for mode, sha, rel in entries:
            out = dest.joinpath(*rel.parts)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(blobs[sha])
            out.chmod(_FILE_MODES[mode])
        _mirror_git_index(dest)
        target = dest / prefix if prefix else dest
        target.mkdir(parents=True, exist_ok=True)
        return scan(str(target), **scan_kwargs)


@dataclass
class Delta:
    old_score: int
    new_score: int
    score_delta: int
    new_findings: list[Finding5] = field(default_factory=list)
    fixed_findings: list[Finding5] = field(default_factory=list)
    regressed: bool = False


def _norm(msg: str, root: str) -> str:
    if root:
        msg = msg.replace(root, "")
    msg = re.sub(r"\b(line|lines|ln)\s*\d+", "line", msg, flags=re.I)
    msg = re.sub(r":\d+\b", ":", msg)
    msg = re.sub(r"\d+", "#", msg)  # "~15 characters" and "~31 characters" are the same finding
    return re.sub(r"\s+", " ", msg).strip().lower()


def _items(rep: Report) -> list[tuple[tuple, Finding5]]:
    out = []
    for rule, f in rep.findings:
        rid = getattr(f, "rule", None) or rule.id
        out.append(((rid, f.path or "", _norm(f.message, rep.root)),
                    (rid, f.severity, f.message, f.path, f.line)))
    return out


def compare(old: Report, new: Report) -> Delta:
    o, n = _items(old), _items(new)
    old_count = Counter(k for k, _ in o)
    new_count = Counter(k for k, _ in n)
    seen: Counter = Counter()
    added: list[Finding5] = []
    for k, f in n:
        seen[k] += 1
        if seen[k] > old_count.get(k, 0):
            added.append(f)
    seen = Counter()
    fixed: list[Finding5] = []
    for k, f in o:
        seen[k] += 1
        if seen[k] > new_count.get(k, 0):
            fixed.append(f)
    delta = new.score - old.score
    regressed = delta < 0 or any(f[1] == "error" for f in added)
    return Delta(old.score, new.score, delta, added, fixed, regressed)


def _header(d: Delta) -> str:
    return f"Score {d.old_score} \u2192 {d.new_score} ({d.score_delta:+d})"


def _fmt(f: Finding5, md: bool = False) -> str:
    rid, sev, msg, path, line = f
    loc = f" ({path}{':' + str(line) if line else ''})" if path else ""
    if md:
        return _md_escape(f"{rid} [{sev}] {msg}{loc}")
    return _term_safe(f"{rid} [{sev}] {msg}{loc}")


def _lines(title: str, items: list[Finding5], prefix: str, budget: int, md: bool = False) -> tuple[list[str], int]:
    if not items:
        return [], budget
    out = [title]
    shown = items[: max(budget, 0)]
    out += [f"{prefix}{_fmt(f, md)}" for f in shown]
    rest = len(items) - len(shown)
    if rest:
        out.append(f"... and {rest} more")
    return out, budget - len(shown)


def _body(d: Delta, plus: str, minus: str, h1: str, h2: str, md: bool = False) -> list[str]:
    lines: list[str] = []
    a, budget = _lines(f"{h1} ({len(d.new_findings)}):", d.new_findings, plus, MAX_LINES, md)
    b, _ = _lines(f"{h2} ({len(d.fixed_findings)}):", d.fixed_findings, minus, budget, md)
    return a + ([""] if a and b else []) + b if (a or b) else lines


def render_delta_text(delta: Delta) -> str:
    body = _body(delta, "  + ", "  - ", "New findings", "Fixed findings")
    head = _header(delta) + (" - regression" if delta.regressed else "")
    if not body:
        body = ["No change in findings."]
    return "\n".join([head, *body])


def render_delta_markdown(delta: Delta) -> str:
    body = _body(delta, "- :red_circle: ", "- :white_check_mark: ", "**New findings**", "**Fixed findings**", md=True)
    head = f"**{_header(delta)}**" + (" :warning: regression" if delta.regressed else "")
    if not body:
        body = ["No change in findings."]
    # blank line after bold headings so lists render
    out: list[str] = [head, ""]
    for line in body:
        out.append(line)
        if line.startswith("**") and line.endswith(":"):
            out.append("")
    return "\n".join(out).rstrip() + "\n"
