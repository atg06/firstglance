"""Project-defined rules from `[[custom]]` tables in the config."""
# Feature: OZ-016

from __future__ import annotations

import functools
import multiprocessing
import re
from collections.abc import Callable

from .rules import ERROR, INFO, WARNING, Context, Finding, Rule

CHECK_KEYS = ("require_files", "forbid_files", "readme_must_match", "readme_must_not_match", "require_sections")
OPTIONAL_KEYS = ("severity", "points", "fix")
ALLOWED = ("id", "title", *OPTIONAL_KEYS, *CHECK_KEYS)
_ID = re.compile(r"CUS\d{1,4}")
_MAX_REGEX = 1000
_MAX_REPORTED = 10


def _fail(idx: int, msg: str) -> ValueError:
    return ValueError(f"config: custom[{idx}]: {msg}")


def _str_items(idx: int, key: str, val: object) -> list[str]:
    if not isinstance(val, list) or not val or not all(isinstance(x, str) and x.strip() for x in val):
        raise _fail(idx, f"'{key}' must be a non-empty list of non-empty strings")
    return [x.strip() for x in val]


def _regex(idx: int, key: str, val: object) -> str:
    if not isinstance(val, str) or not val:
        raise _fail(idx, f"'{key}' must be a non-empty regex string")
    if len(val) > _MAX_REGEX:
        raise _fail(idx, f"'{key}' regex is longer than {_MAX_REGEX} characters")
    try:
        re.compile(val, re.M)
    except re.error as exc:
        raise _fail(idx, f"invalid regex in '{key}' {val!r}: {exc}") from exc
    return val


def validate(raw: object) -> list[dict]:
    """Validate the `custom` config value and return normalised definitions (ValueError on any problem)."""
    if not isinstance(raw, list) or not all(isinstance(x, dict) for x in raw):
        raise ValueError("config: 'custom' must be an array of tables ([[custom]])")
    out: list[dict] = []
    seen: set[str] = set()
    for idx, item in enumerate(raw):
        for key in item:
            if key not in ALLOWED:
                raise _fail(idx, f"unknown key '{key}' (allowed: {', '.join(ALLOWED)})")
        rid = item.get("id")
        if not isinstance(rid, str) or not _ID.fullmatch(rid):
            raise _fail(idx, f"'id' is required and must look like CUS001 (CUS + 1-4 digits), got {rid!r}")
        if rid in seen:
            raise _fail(idx, f"duplicate id '{rid}'")
        seen.add(rid)
        title = item.get("title")
        if not isinstance(title, str) or not title.strip():
            raise _fail(idx, f"'title' is required for {rid}")
        sev = item.get("severity", WARNING)
        sev = sev.strip().lower() if isinstance(sev, str) else sev
        if sev not in (ERROR, WARNING, INFO):
            raise _fail(idx, f"severity of {rid} must be error, warning or info, got {item.get('severity')!r}")
        pts = item.get("points", 5)
        if isinstance(pts, bool) or not isinstance(pts, int | float) or not 1 <= pts <= 50:
            raise _fail(idx, f"points of {rid} must be a number between 1 and 50, got {pts!r}")
        fix = item.get("fix")
        if fix is not None and (not isinstance(fix, str) or not fix.strip()):
            raise _fail(idx, f"'fix' of {rid} must be a non-empty string")
        present = [k for k in CHECK_KEYS if k in item]
        if len(present) != 1:
            raise _fail(idx, f"{rid} needs exactly one check key ({', '.join(CHECK_KEYS)}), found "
                             f"{len(present)}" + (f": {', '.join(present)}" if present else ""))
        key = present[0]
        value = (_regex(idx, key, item[key]) if key.startswith("readme_must")
                 else _str_items(idx, key, item[key]))
        out.append({"id": rid, "title": title.strip(), "severity": sev, "points": pts,
                    "fix": fix.strip() if fix else None, "check": key, "value": value})
    return out


# ---------------------------------------------------------------- glob (no backtracking)
# Tokens: ("lit", ch) | ("one",) | ("star",) | ("dstar",) | ("dslash",) | ("cls", re.Pattern)
_Token = tuple


def _glob_tokens(pattern: str) -> list[_Token]:
    pat = pattern.strip().lstrip("./") if pattern.startswith("./") else pattern.strip()
    pat = pat.lstrip("/")
    toks: list[_Token] = [("dslash",)] if "/" not in pat else []  # bare name matches at any depth
    i, n = 0, len(pat)
    while i < n:
        c = pat[i]
        if c == "*":
            if pat.startswith("**", i):
                i += 2
                if pat.startswith("/", i):
                    i += 1
                    toks.append(("dslash",))
                else:
                    toks.append(("dstar",))
                continue
            toks.append(("star",))
        elif c == "?":
            toks.append(("one",))
        elif c == "[":
            j = pat.find("]", i + 2)
            if j == -1:
                toks.append(("lit", c))
            else:
                body = pat[i + 1:j]
                neg = body.startswith("!")
                toks.append(("cls", re.compile("[" + ("^" if neg else "") + body[1 if neg else 0:].replace("\\", "\\\\") + "]")))
                i = j
        else:
            toks.append(("lit", c))
        i += 1
    return toks


class Glob:
    """gitignore-like glob matched with a position-set simulation: O(len(name) * len(pattern)), no backtracking.

    `*`/`?` stay inside one path segment, `**` crosses directories, a pattern without `/` matches
    the file name at any depth.
    """

    def __init__(self, pattern: str) -> None:
        self.toks = _glob_tokens(pattern)

    def _closure(self, states: set[int]) -> set[int]:
        toks, out = self.toks, set(states)
        stack = list(states)
        while stack:
            k = stack.pop()
            if k < len(toks) and toks[k][0] in ("star", "dstar", "dslash") and k + 1 not in out:
                out.add(k + 1)  # these may match the empty string
                stack.append(k + 1)
        return out

    def fullmatch(self, name: str) -> bool:
        toks, end = self.toks, len(self.toks)
        cur = self._closure({0})
        for ch in name:
            nxt: set[int] = set()
            for k in cur:
                if k == end:
                    continue
                t = toks[k]
                kind = t[0]
                if kind == "lit":
                    if ch == t[1]:
                        nxt.add(k + 1)
                elif kind == "one":
                    if ch != "/":
                        nxt.add(k + 1)
                elif kind == "star":
                    if ch != "/":
                        nxt.add(k)
                elif kind == "dstar":
                    nxt.add(k)
                elif kind == "dslash":
                    nxt.add(k)  # inside ".*"
                    if ch == "/":
                        nxt.add(k + 1)  # the closing "/"
                elif t[1].fullmatch(ch):
                    nxt.add(k + 1)
            if not nxt:
                return False
            cur = self._closure(nxt)
        return end in cur


@functools.lru_cache(maxsize=256)
def glob_regex(pattern: str) -> Glob:
    """Compile a glob (kept under its old name; the object offers `.fullmatch(name)`)."""
    return Glob(pattern)


def _matches(files: list[str], pattern: str) -> list[str]:
    g = glob_regex(pattern)
    return [f for f in files if g.fullmatch(f)]


# ---------------------------------------------------------------- regex in a separate process
_REGEX_TIMEOUT = 2.0
_TIMEOUT_MSG = "custom rule {rid}: regex timed out (possible catastrophic backtracking)"


def _regex_worker(conn, text: str, items: list[tuple[str, str]]) -> None:
    """Child process target (module level, spawn/Windows safe): run each regex, send results one by one."""
    try:
        for rid, pattern in items:
            m = re.search(pattern, text, re.M)
            conn.send((rid, None if m is None else (m.start(), m.group(0)[:40])))
    finally:
        conn.close()


class RegexBatch:
    """Runs all README regex checks of one scan in a single spawned process with a per-regex timeout.

    Results are computed lazily on first use. Only if a regex times out is the process killed and a
    fresh one started for the remaining patterns (the timed-out rule is marked and not retried).
    """

    def __init__(self, text: str, items: list[tuple[str, str]], timeout: float = _REGEX_TIMEOUT) -> None:
        self.text, self.items, self.timeout = text, list(items), timeout
        self._results: dict[str, tuple | None] | None = None
        self._timed_out: set[str] = set()

    def _run(self) -> None:
        self._results = {}
        ctx = multiprocessing.get_context("spawn")
        todo = list(self.items)
        while todo:
            parent, child = ctx.Pipe(duplex=False)
            proc = ctx.Process(target=_regex_worker, args=(child, self.text, todo), daemon=True)
            proc.start()
            child.close()
            done = 0
            try:
                while done < len(todo):
                    if not parent.poll(self.timeout):
                        self._timed_out.add(todo[done][0])
                        done += 1
                        break
                    try:
                        rid, res = parent.recv()
                    except EOFError:  # worker died
                        for rid, _ in todo[done:]:
                            self._timed_out.add(rid)
                        done = len(todo)
                        break
                    self._results[rid] = res
                    done += 1
            finally:
                if proc.is_alive():
                    proc.kill()
                proc.join(5)
                parent.close()
            todo = todo[done:]

    def get(self, rid: str) -> tuple[bool, tuple | None]:
        """Return (timed_out, match) where match is None or (start, matched_text[:40])."""
        if self._results is None:
            self._run()
        if rid in self._timed_out:
            return True, None
        return False, self._results.get(rid)  # type: ignore[union-attr]


def _make_check(d: dict, batch: RegexBatch | None = None) -> Callable[[Context], list[Finding] | None]:
    rid, sev, kind, value = d["id"], d["severity"], d["check"], d["value"]

    def check(ctx: Context) -> list[Finding] | None:
        repo = ctx.repo
        if kind == "require_files":
            return [Finding(rid, sev, f"No file matches '{g}'.") for g in value if not _matches(repo.files, g)]
        if kind == "forbid_files":
            hits = [(g, f) for g in value for f in _matches(repo.files, g)]
            seen: set[str] = set()
            out = []
            for g, f in hits:
                if f not in seen:
                    seen.add(f)
                    out.append(Finding(rid, sev, f"Forbidden file present (matches '{g}'): {f}", f))
            return out[:_MAX_REPORTED]
        doc = repo.readme
        if doc is None:
            return None  # no README: FG100 reports that, a README rule cannot be judged
        path = repo.readme_path
        if kind in ("readme_must_match", "readme_must_not_match"):
            b = batch if batch is not None else RegexBatch(doc.text, [(rid, value)])
            timed_out, m = b.get(rid)
            if timed_out:
                return [Finding(rid, sev, _TIMEOUT_MSG.format(rid=rid), path)]
            if kind == "readme_must_match":
                return [] if m else [Finding(rid, sev, f"README does not match /{value}/.", path)]
            if not m:
                return []
            line = doc.text.count("\n", 0, m[0]) + 1
            return [Finding(rid, sev, f"README matches forbidden /{value}/ ('{m[1]}').", path, line)]
        have = [h.text.lower() for h in doc.headings]
        return [Finding(rid, sev, f"README has no heading containing '{s}'.", path)
                for s in value if not any(s.lower() in h for h in have)]

    return check


_DEFAULT_FIX = {
    "require_files": "Add the missing file(s).",
    "forbid_files": "Remove or git-ignore the file(s).",
    "readme_must_match": "Update the README so it matches the required pattern.",
    "readme_must_not_match": "Remove the matching text from the README.",
    "require_sections": "Add the missing section heading(s) to the README.",
}


def make_batch(defs: list[dict], text: str, active: set[str] | None = None) -> RegexBatch:
    """One shared RegexBatch for the (active) README regex rules of a scan."""
    items = [(d["id"], d["value"]) for d in defs
             if d["check"].startswith("readme_must") and (active is None or d["id"] in active)]
    return RegexBatch(text, items)


def build_rules(defs: list[dict], batch: RegexBatch | None = None) -> list[Rule]:
    """Turn validated definitions into dynamic Rule objects (category `custom`)."""
    return [Rule(d["id"], d["id"].lower(), "custom", d["severity"], d["points"], d["title"],
                 "Defined by this project in its firstglance configuration.",
                 d["fix"] or _DEFAULT_FIX[d["check"]], _make_check(d, batch)) for d in defs]
