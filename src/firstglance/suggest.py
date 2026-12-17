"""Fix suggestions for README findings, rendered as a unified diff.

Only corrections that can be made with confidence are produced: a wrong letter case,
a path that git saw being renamed (or a single clearly closest file), a heading anchor
with a single clearly closest slug, an install name taken from the manifest, and a
code-fence language guessed from unambiguous content.  When in doubt there is no
suggestion.  Nothing here ever writes to the repository; ``to_patch`` returns text.
"""
# Feature: OZ-014

from __future__ import annotations

import difflib
import json
import posixpath
import re
import tomllib
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from types import SimpleNamespace

from . import commands
from .engine import Report
from .markdown import MarkdownDoc, github_slug, parse
from .repo import Repo, run_git
from .rules import _doc_anchors, _resolve_local

__all__ = ["Suggestion", "suggest", "to_patch"]

PATH_RATIO = 0.8
ANCHOR_RATIO = 0.75
MARGIN = 0.05
MAX_CANDIDATES = 5000


@dataclass
class Suggestion:
    rule: str  # "FG202", or "FG201,FG203" when several fixes land on one line
    path: str  # repo-relative, posix
    line: int  # 1-based
    old: str  # the line as it is (without line ending)
    new: str  # the line as it should be
    reason: str  # short English justification


@dataclass
class _Edit:
    rule: str
    path: str
    line: int
    fn: Callable[[str], str | None]
    reason: str


# ------------------------------------------------------------------ file access
_LINE_RE = re.compile(r"[^\n]*\n|[^\n]+")


def _read(repo: Repo, rel: str) -> str | None:
    """Exact UTF-8 text of a file inside the repo, or None when it cannot be edited safely."""
    real = repo._inside(rel)
    if real is None or not real.is_file():
        return None
    try:
        text = real.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    if "\r" in text.replace("\r\n", ""):
        return None  # lone CR: line numbers would not match the parser's
    return text


def _split_lines(text: str) -> list[str]:
    return _LINE_RE.findall(text)


def _bare(line: str) -> str:
    if line.endswith("\r\n"):
        return line[:-2]
    return line[:-1] if line.endswith("\n") else line


# ------------------------------------------------------------------ helpers
def _base_dir(path: str) -> str:
    parent = posixpath.dirname(path)
    return parent


def _resolve(repo: Repo, target: str, base: str) -> tuple[str | None, str]:
    return _resolve_local(SimpleNamespace(repo=repo), target, base)


def _replace_target(line: str, old: str, new: str) -> str | None:
    pat = re.compile(r"(?<![\w/.%~-])" + re.escape(old) + r"(?![\w/%~#?&=-]|\.\w)")
    out, n = pat.subn(lambda _m: new, line)
    return out if n else None


def _retarget(target: str, base: str, new_rel: str, repo: Repo) -> str:
    """Rewrite the path part of a link target to point at new_rel, keeping style, query and fragment."""
    m = re.match(r"^([^?#]*)(.*)$", target, re.S)
    path_part, suffix = m.group(1), m.group(2)
    if path_part.startswith("/"):
        new = "/" + repo.git_prefix + new_rel
    else:
        new = posixpath.relpath(new_rel, base or ".")
        if path_part.startswith("./") and not new.startswith("."):
            new = "./" + new
    if path_part.endswith("/") and new_rel in repo.dir_set and not new.endswith("/"):
        new += "/"
    if "%" in path_part:
        new = urllib.parse.quote(new, safe="/")
    return new + suffix


def _ratio(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b).ratio()


def _digit_sibling(a: str, b: str) -> bool:
    """True when a and b differ only in their digits (v1/v2, example1/example2, api-v1/api-v2)."""
    return a != b and re.sub(r"\d+", "", a) == re.sub(r"\d+", "", b)


def _unique_best(scored: list[tuple[float, str]], threshold: float, query: str | None = None) -> str | None:
    """Best candidate when it passes the threshold and is clearly ahead of the runner-up.

    With a query, a candidate that differs from it only in digits is a sibling, not a typo: no suggestion.
    """
    scored = sorted(scored, key=lambda s: (-s[0], s[1]))
    if not scored or scored[0][0] < threshold:
        return None
    if len(scored) > 1 and scored[0][0] - scored[1][0] < MARGIN:
        return None
    if query is not None and _digit_sibling(scored[0][1], query):
        return None
    return scored[0][1]


# ------------------------------------------------------------------ FG202
def _fg202(repo: Repo, path: str, f) -> list[_Edit]:
    t = f.data.get("target", "")
    real = f.data.get("actual")
    if not t or not real or f.line is None:
        return []
    rel, _ = _resolve(repo, t, _base_dir(path))
    if not rel or rel == real or not repo.exists(real):
        return []
    new_t = _retarget(t, _base_dir(path), real, repo)
    reason = f"Link target has the wrong letter case; the real path is '{real}'."
    return [_Edit("FG202", path, f.line, lambda s, t=t, n=new_t: _replace_target(s, t, n), reason)]


# ------------------------------------------------------------------ FG201
class _Renames:
    """Lazy view of the rename history (oldest first), as repo-relative paths."""

    def __init__(self, repo: Repo):
        self.repo = repo
        self._pairs: list[tuple[str, str]] | None = None

    @property
    def pairs(self) -> list[tuple[str, str]]:
        if self._pairs is None:
            self._pairs = self._load()
        return self._pairs

    def _load(self) -> list[tuple[str, str]]:
        if not self.repo.is_git:
            return []
        out = run_git(self.repo.root, "-c", "core.quotepath=false", "log", "--diff-filter=R", "--name-status", "-M",
                      "--format=", timeout=30)
        if not out:
            return []
        prefix = self.repo.git_prefix
        pairs = []
        for ln in out.splitlines():
            parts = ln.split("\t")
            if len(parts) != 3 or not parts[0].startswith("R"):
                continue
            old, new = parts[1], parts[2]
            if prefix:
                if not (old.startswith(prefix) and new.startswith(prefix)):
                    continue
                old, new = old[len(prefix):], new[len(prefix):]
            pairs.append((old, new))
        pairs.reverse()  # git log is newest first
        return pairs

    def follow(self, rel: str) -> str | None:
        """Where did rel (a file or a directory) go? None unless there is exactly one existing answer."""
        found: set[str] = set()
        cur = rel
        for old, new in self.pairs:
            if old == cur:
                cur = new
        if cur != rel and self.repo.exists(cur):
            found.add(cur)
        if not found:
            # Directory rename: git reports each file inside it.
            for old, new in self.pairs:
                if old.startswith(rel + "/"):
                    tail = old[len(rel):]
                    if new.endswith(tail):
                        d = new[: -len(tail)]
                        if d and d != rel and self.repo.exists(d) and self.repo.exists(d + tail):
                            found.add(d)
        return next(iter(found)) if len(found) == 1 else None


def _closest_path(repo: Repo, rel: str) -> str | None:
    ext = posixpath.splitext(rel)[1].lower()
    pool = [p for p in repo.files if posixpath.splitext(p)[1].lower() == ext]
    if not ext:
        pool += sorted(d for d in repo.dir_set if d and not posixpath.splitext(d)[1])
    sm = difflib.SequenceMatcher(None)
    sm.set_seq2(rel)
    scored = []
    for cand in pool[:MAX_CANDIDATES]:
        sm.set_seq1(cand)
        if sm.real_quick_ratio() < 0.6 or sm.quick_ratio() < 0.6:
            continue
        scored.append((sm.ratio(), cand))
    return _unique_best(scored, PATH_RATIO, rel)


def _fg201(repo: Repo, path: str, f, renames: _Renames) -> list[_Edit]:
    t = f.data.get("target", "")
    if not t or f.line is None:
        return []
    base = _base_dir(path)
    rel, _ = _resolve(repo, t, base)
    if not rel or repo.exists(rel):
        return []
    cand = renames.follow(rel)
    if cand:
        reason = f"'{rel}' was renamed to '{cand}' in git history."
    else:
        cand = _closest_path(repo, rel)
        if not cand:
            return []
        reason = f"'{rel}' does not exist; '{cand}' is the single closest file."
    new_t = _retarget(t, base, cand, repo)
    return [_Edit("FG201", path, f.line, lambda s, t=t, n=new_t: _replace_target(s, t, n), reason)]


# ------------------------------------------------------------------ FG203
def _fg203(repo: Repo, path: str, f, doc: MarkdownDoc) -> list[_Edit]:
    t = f.data.get("target", "")
    if "#" not in t or f.line is None:
        return []
    rel, frag = _resolve(repo, t, _base_dir(path))
    if not frag or rel is None:
        return []
    if rel == "":
        anchors = _doc_anchors(SimpleNamespace(repo=repo), path, doc)
    else:
        if not rel.lower().endswith((".md", ".markdown")) or not repo.exists(rel):
            return []
        txt = repo.text(rel)
        if txt is None:
            return []
        anchors = _doc_anchors(SimpleNamespace(repo=repo), rel, parse(txt))
    frag_norm = frag[len("user-content-"):] if frag.startswith("user-content-") else frag
    queries = {frag_norm.lower(), github_slug(frag_norm)} - {""}
    scored = [(max(_ratio(q, a) for q in queries), a) for a in anchors if a]
    best = _unique_best(scored, ANCHOR_RATIO)
    if not best or any(_digit_sibling(best, q) for q in queries):
        return []
    new_t = t.split("#", 1)[0] + "#" + best
    reason = f"Anchor '#{frag}' not found; '#{best}' is the single closest heading."
    return [_Edit("FG203", path, f.line, lambda s, t=t, n=new_t: _replace_target(s, t, n), reason)]


# ------------------------------------------------------------------ FG204
_NAME_RE = re.compile(r"^(@?[^@=<>!~\[;,\s]+)(.*)$", re.S)


def _fg204(repo: Repo, path: str, f, doc: MarkdownDoc) -> list[_Edit]:
    expected = f.data.get("expected") or []
    raw = f.data.get("command")
    if len(expected) != 1 or not raw or f.line is None or not (1 <= f.line <= len(doc.lines)):
        return []
    cmd = next((c for c in commands.iter_commands(doc) if c.line == f.line and c.raw == raw), None)
    ic = commands.classify_install(cmd) if cmd else None
    if ic is None or ic.local:
        return []
    names = {expected[0]}
    line = doc.lines[f.line - 1]
    pkgs = {commands.normalize(ic.ecosystem, p) for p in ic.packages}
    hits = []
    for m in re.finditer(r"\S+", line):
        tok = m.group(0)
        stripped = tok.lstrip("'\"")
        offset = m.start() + (len(tok) - len(stripped))
        nm = _NAME_RE.match(stripped)
        if not nm or nm.group(1).startswith("-"):
            continue
        name = nm.group(1)
        if commands.normalize(ic.ecosystem, name) in pkgs and not commands.names_match(ic.ecosystem, name, names) \
                and commands.looks_like(name, names):
            hits.append((offset, name))
    if len(hits) != 1:
        return []
    offset, wrong = hits[0]
    right = expected[0]

    def fn(s: str, offset=offset, wrong=wrong, right=right) -> str | None:
        if s[offset:offset + len(wrong)] != wrong:
            i = s.find(wrong)
            if i < 0:
                return None
            offset = i
        return s[:offset] + right + s[offset + len(wrong):]

    return [_Edit("FG204", path, f.line, fn, f"The package is published as '{right}', not '{wrong}'.")]


# ------------------------------------------------------------------ FG108
_FENCE_RE = re.compile(r"^((?: {0,3}>[ \t]?)*[ \t]*)(`{3,}|~{3,})(\s*)$")
_SHELL_WORDS = {
    "pip", "pip3", "python", "python3", "py", "pipx", "uv", "uvx", "poetry", "npm", "npx", "yarn", "pnpm", "bun", "node",
    "git", "cd", "ls", "mkdir", "cp", "mv", "rm", "cat", "echo", "export", "source", "sudo", "apt", "apt-get", "brew",
    "cargo", "rustup", "go", "make", "cmake", "docker", "docker-compose", "kubectl", "curl", "wget", "chmod", "tar",
    "unzip", "gem", "bundle", "composer", "dotnet", "mvn", "gradle", "pytest", "ruff", "firstglance", "gh", "dart",
    "flutter", "conda", "winget", "choco", "scoop",
}
_PY_RES = (re.compile(r"^\s*def \w+\s*\("),
           re.compile(r"^\s*(?:import [\w.]+(?: as \w+)?(?:\s*,\s*[\w.]+(?: as \w+)?)*|from [\w.]+ import [\w*, ()]+)\s*$"))
_JS_RES = (re.compile(r"^\s*(?:const|let|var) \w+\s*="), re.compile(r"^\s*(?:async\s+)?function\s*\w*\s*\("),
           re.compile(r"=>"), re.compile(r"^\s*import\s.+\sfrom\s+['\"]"), re.compile(r"\brequire\("))
_YAML_KEY = re.compile(r"^\s*[\w.-]+:(?:\s+\S.*)?$")
_YAML_LINE = re.compile(r"^\s*(?:[\w.-]+:(?:\s.*)?|- .*|-)$")
_TOML_HEAD = re.compile(r"^\s*\[\[?[\w.\-\"' ]+\]\]?\s*$")
_TOML_KV = re.compile(r"^\s*[\w.\-\"']+\s*=\s*\S")


def _is_json(body: str) -> bool:
    s = body.strip()
    if not s or s[0] not in "{[":
        return False
    try:
        json.loads(s)
    except ValueError:
        return False
    return True


def _is_toml(lines: list[str], body: str) -> bool:
    if not any(_TOML_HEAD.match(ln) for ln in lines) or not any(_TOML_KV.match(ln) for ln in lines):
        return False
    if not all(_TOML_HEAD.match(ln) or _TOML_KV.match(ln) or ln.lstrip().startswith("#") for ln in lines):
        return False
    try:
        tomllib.loads(body)
    except tomllib.TOMLDecodeError:
        return False
    return True


_SUBCOMMANDS: dict[str, set[str]] = {
    "git": {"clone", "init", "add", "commit", "push", "pull", "checkout", "switch", "branch", "merge", "rebase", "status",
            "log", "diff", "fetch", "remote", "tag", "stash", "reset", "submodule", "config", "restore", "clean"},
    "pip": {"install", "uninstall", "list", "freeze", "show", "download", "wheel", "config", "cache"},
    "npm": {"install", "i", "run", "test", "start", "init", "ci", "publish", "build", "link", "exec", "create", "update",
            "uninstall", "audit", "pack", "login"},
    "uv": {"sync", "run", "pip", "add", "init", "venv", "tool", "lock", "build", "publish", "remove"},
    "poetry": {"install", "add", "run", "build", "publish", "init", "shell", "update", "lock"},
    "cargo": {"install", "build", "run", "test", "new", "add", "init", "check", "clippy", "fmt", "publish", "doc"},
    "rustup": {"update", "install", "default", "toolchain", "component", "target", "self", "show"},
    "go": {"run", "build", "install", "get", "test", "mod", "fmt", "generate", "vet", "version", "env", "work"},
    "make": {"all", "install", "test", "clean", "build", "check", "lint", "docs", "dev", "run", "dist", "format"},
    "cmake": {"build", "install"},
    "docker": {"run", "build", "pull", "compose", "ps", "exec", "images", "push", "login", "stop", "start", "rm", "logs"},
    "docker-compose": {"up", "down", "build", "ps", "logs", "run", "exec", "pull"},
    "kubectl": {"apply", "get", "delete", "create", "describe", "logs", "exec", "port-forward", "config"},
    "apt": {"install", "update", "upgrade", "remove", "search"},
    "brew": {"install", "update", "tap", "upgrade", "uninstall", "cask"},
    "gem": {"install", "update", "uninstall"},
    "bundle": {"install", "exec", "update", "add"},
    "composer": {"install", "require", "update", "create-project", "dump-autoload"},
    "dotnet": {"add", "build", "run", "new", "restore", "test", "publish", "tool"},
    "mvn": {"clean", "install", "package", "test", "verify", "compile"},
    "gradle": {"build", "run", "test", "clean", "assemble"},
    "conda": {"install", "create", "activate", "env", "update", "init"},
    "winget": {"install", "upgrade", "search"},
    "choco": {"install", "upgrade"},
    "scoop": {"install", "bucket", "update"},
    "gh": {"pr", "repo", "issue", "auth", "release", "run", "workflow", "extension", "api"},
    "dart": {"pub", "run", "test", "create", "compile"},
    "flutter": {"pub", "run", "build", "create", "doctor", "test"},
}
_SUBCOMMANDS["pip3"] = _SUBCOMMANDS["pip"]
_SUBCOMMANDS["apt-get"] = _SUBCOMMANDS["apt"]
_SUBCOMMANDS["yarn"] = _SUBCOMMANDS["npm"] | {"add", "global"}
_SUBCOMMANDS["pnpm"] = _SUBCOMMANDS["npm"] | {"add", "dlx", "store"}
_SUBCOMMANDS["bun"] = _SUBCOMMANDS["npm"] | {"add", "x"}
_SUBCOMMANDS["pipx"] = {"install", "run", "uninstall", "upgrade", "ensurepath", "list"}
_PLAIN_ARG_COMMANDS = {"mkdir", "ls", "cat", "rm", "cp", "mv", "chmod", "echo", "touch", "tar", "unzip", "source", "export"}
_PROSE_WORDS = {"to", "the", "a", "an", "is", "are", "your", "you", "it", "this", "that", "if", "and", "or", "of", "in",
                "on", "for", "with", "sure", "will", "can", "should", "must", "then", "now", "first", "also", "not"}
_ARG_CHARS = re.compile(r"""[/.~$=:@"'*\\|>]""")
_SAFE_BARE = {"ls", "pwd", "pytest", "ruff", "firstglance", "clear", "tox", "nox", "mypy"}


def _argish(tok: str) -> bool:
    """A flag, path, URL, assignment or quoted string: something a person types, not a word of prose."""
    tok = tok.rstrip(".,;:!?")
    return bool(tok) and (tok.startswith("-") or bool(_ARG_CHARS.search(tok)))


def _command_ok(seg: str) -> bool | None:
    """Is this one command (without && / | chains) a real shell command line and not a sentence?"""
    toks = seg.split()
    while toks and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=\S*$", toks[0]):  # FOO=bar cmd
        toks.pop(0)
    if toks and toks[0] == "sudo":
        toks.pop(0)
        while toks and toks[0].startswith("-"):
            toks.pop(0)
    if not toks:
        return False
    first, rest = toks[0], toks[1:]
    if first.startswith(("./", "~/", "/")):
        return True
    if first not in _SHELL_WORDS:
        return False
    if not rest:
        if first in _SAFE_BARE or any(ch in first for ch in "-0123456789"):
            return True
        return None  # a bare "make" or "go": a command only next to real commands
    second = rest[0]
    if second.lower() in _PROSE_WORDS:
        return False
    if first in _SUBCOMMANDS and second in _SUBCOMMANDS[first]:
        return True
    if first in ("python", "python3", "py", "node"):
        return second.startswith("-") or second.endswith((".py", ".js", ".mjs", ".cjs", ".pyw")) or "/" in second
    if first in ("npx", "uvx", "bunx", "cd"):
        return len(rest) <= 3 and (_argish(second) or "-" in second or (first == "cd" and len(rest) == 1))
    if first in _SUBCOMMANDS:
        return second.startswith("-")
    if first in _PLAIN_ARG_COMMANDS:
        return len(rest) <= 3 and not any(t.lower().rstrip(".,") in _PROSE_WORDS for t in rest)
    return _argish(second)


def _is_shell(lines: list[str]) -> bool:
    if lines[0].lstrip().startswith("$ "):
        return True
    saw_cmd = False
    for ln in lines:
        s = ln.strip()
        if s.startswith("#"):
            continue
        if ln[:1] in (" ", "\t") or s.startswith(("&&", "|", "--")):
            continue  # continuation
        if s.endswith("\\"):
            s = s[:-1].strip()
        segs = re.split(r"\s*(?:&&|\|\||;)\s*", s)
        ok = _command_ok(segs[0])
        if ok is False:
            return False
        saw_cmd = saw_cmd or ok is True
    return saw_cmd


_YAML_KV = re.compile(r"^\s*(?:- )?([\w.-]+):(?:\s+(.*))?$")


def _is_yaml(code: list[str]) -> bool:
    """Structured YAML: only key/list lines, at least two different keys, and no sentences as values (not a log)."""
    if not all(_YAML_LINE.match(ln) for ln in code):
        return False
    keys: set[str] = set()
    nested = False
    for ln in code:
        m = _YAML_KV.match(ln)
        if m is None:
            nested = nested or ln.lstrip().startswith("-")
            continue
        keys.add(re.sub(r"\d+", "", m.group(1)))
        value = (m.group(2) or "").strip()
        if not value:
            nested = True
            continue
        if value[0] in "\"'[{|>&*!":
            continue
        if len(value.split()) >= 3 or (len(value.split()) >= 2 and value.endswith((".", "!", "?"))):
            return False  # a sentence, not a scalar
    n_keys = sum(1 for ln in code if _YAML_KEY.match(ln))
    if n_keys < 2:
        return False
    return len(keys) >= 2 or nested


def guess_language(body: str) -> str | None:
    """Language of a fenced block from its content, or None when not clear-cut."""
    lines = [ln for ln in body.splitlines() if ln.strip()]
    if not lines:
        return None
    found = set()
    if _is_json(body):
        found.add("json")
    if _is_toml(lines, body):
        found.add("toml")
    if _is_shell(lines):
        found.add("bash")
    if any(p.match(ln) for ln in lines for p in _PY_RES):
        found.add("python")
    if any(p.search(ln) for ln in lines for p in _JS_RES):
        found.add("js")
    code = [ln for ln in lines if not ln.lstrip().startswith("#")]
    if code and _is_yaml(code):
        found.add("yaml")
    return next(iter(found)) if len(found) == 1 else None


def _fg108(repo: Repo, path: str, f, doc: MarkdownDoc) -> list[_Edit]:
    by_line = {b.line: b for b in doc.code_blocks if b.fenced and not b.lang and b.body.strip()}
    out = []
    for ln in f.data.get("lines") or []:
        b = by_line.get(ln)
        if b is None or not (1 <= ln <= len(doc.lines)):
            continue
        lang = guess_language(b.body)
        if not lang:
            continue

        def fn(s: str, lang=lang) -> str | None:
            m = _FENCE_RE.match(s)
            return f"{m.group(1)}{m.group(2)}{lang}{m.group(3)}" if m else None

        out.append(_Edit("FG108", path, ln, fn, f"Code block looks like {lang}; added the language tag."))
    return out


# ------------------------------------------------------------------ public API
def suggest(report: Report, repo: Repo) -> list[Suggestion]:
    """Confident fixes for the findings in report. Never touches the filesystem (read-only)."""
    renames = _Renames(repo)
    cache: dict[str, tuple[list[str], MarkdownDoc] | None] = {}

    def load(path: str):
        if path not in cache:
            text = _read(repo, path)
            cache[path] = (_split_lines(text), parse(text)) if text is not None else None
        return cache[path]

    edits: list[_Edit] = []
    for _rule, f in report.findings:
        if f.rule not in ("FG201", "FG202", "FG203", "FG204", "FG108") or not f.path or f.line is None:
            continue
        loaded = load(f.path)
        if loaded is None:
            continue
        _, doc = loaded
        try:
            if f.rule == "FG202":
                edits += _fg202(repo, f.path, f)
            elif f.rule == "FG201":
                edits += _fg201(repo, f.path, f, renames)
            elif f.rule == "FG203":
                edits += _fg203(repo, f.path, f, doc)
            elif f.rule == "FG204":
                edits += _fg204(repo, f.path, f, doc)
            else:
                edits += _fg108(repo, f.path, f, doc)
        except (ValueError, OSError):
            continue

    grouped: dict[tuple[str, int], list[_Edit]] = {}
    for e in edits:
        grouped.setdefault((e.path, e.line), []).append(e)

    out: list[Suggestion] = []
    for (path, line), group in sorted(grouped.items()):
        lines = cache[path][0]
        if not (1 <= line <= len(lines)):
            continue
        old = _bare(lines[line - 1])
        cur = old
        rules: list[str] = []
        reasons: list[str] = []
        for e in group:
            new = e.fn(cur)
            if new is not None and new != cur:
                cur = new
                if e.rule not in rules:
                    rules.append(e.rule)
                reasons.append(e.reason)
        if cur != old:
            out.append(Suggestion(",".join(rules), path, line, old, cur, " ".join(reasons)))
    return out


def to_patch(suggestions: list[Suggestion], repo: Repo) -> str:
    """Unified diff (git apply compatible) for the suggestions; never writes any file."""
    by_path: dict[str, dict[int, Suggestion]] = {}
    for s in suggestions:
        by_path.setdefault(s.path, {}).setdefault(s.line, s)
    chunks: list[str] = []
    for path in sorted(by_path):
        text = _read(repo, path)
        if text is None:
            continue
        old_lines = _split_lines(text)
        new_lines = list(old_lines)
        changed = False
        for ln, s in by_path[path].items():
            if not (1 <= ln <= len(old_lines)) or _bare(old_lines[ln - 1]) != s.old or s.new == s.old:
                continue
            raw = old_lines[ln - 1]
            ending = raw[len(_bare(raw)):]
            new_lines[ln - 1] = s.new + ending
            changed = True
        if not changed:
            continue
        diff = list(difflib.unified_diff(old_lines, new_lines, f"a/{path}", f"b/{path}", n=2))
        for i, d in enumerate(diff):
            if i < 2:
                chunks.append(d if d.endswith("\n") else d + "\n")
            elif d.endswith("\n"):
                chunks.append(d)
            else:
                chunks.append(d + "\n\\ No newline at end of file\n")
    return "".join(chunks)

