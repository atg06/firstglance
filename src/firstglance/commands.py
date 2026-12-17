"""Extract shell commands from README code and classify install commands."""
# Feature: OZ-005

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass

from .markdown import MarkdownDoc

SHELL_LANGS = {"", "sh", "bash", "shell", "console", "zsh", "fish", "powershell", "ps1", "pwsh", "ps", "cmd", "bat",
               "batch", "terminal", "shell-session", "shellsession", "sh-session", "text", "txt", "plaintext", "nu",
               "bash-session", "zsh-session", "posh"}
_PROMPT_RE = re.compile(r"^\s*(?:\$|%|>|❯|➜|PS(?: [^>]*)?>|C:\\[^>]*>|\w+@[\w.-]+:[^$#]*[$#])\s+")


@dataclass(frozen=True)
class Command:
    argv: tuple[str, ...]
    line: int
    raw: str
    in_code_block: bool
    after_cd: bool  # a `cd` happened earlier in the same block/line


def _split(raw: str) -> list[str]:
    try:
        return shlex.split(raw, comments=True, posix=True)
    except ValueError:
        return raw.split()


_OPERATORS = {"&&", "||", ";", "|", "&", ";;", "|&"}


def split_pipeline(raw: str) -> list[list[str]]:
    """Split a shell line into simple commands on && || ; | - but never inside quotes."""
    try:
        lex = shlex.shlex(raw, posix=True, punctuation_chars=";&|")
        lex.whitespace_split = True
        lex.commenters = "#"
        tokens = list(lex)
    except ValueError:
        return [p.split() for p in re.split(r"\s*(?:&&|\|\||;|\|)\s*", raw) if p.strip()]
    out: list[list[str]] = [[]]
    for tok in tokens:
        if tok in _OPERATORS:
            out.append([])
        else:
            out[-1].append(tok)
    return [c for c in out if c]


def iter_commands(doc: MarkdownDoc) -> list[Command]:
    out: list[Command] = []
    for block in doc.code_blocks:
        if block.lang not in SHELL_LANGS:
            continue
        has_prompts = any(_PROMPT_RE.match(line) for line in block.body.splitlines())
        saw_cd = False
        joined: list[tuple[str, int]] = []
        buf = ""
        buf_line = 0
        for off, line in enumerate(block.body.splitlines()):
            if not buf:
                buf_line = block.line + 1 + off
                if has_prompts and not _PROMPT_RE.match(line):
                    continue  # output line in a console transcript
                line = _PROMPT_RE.sub("", line, count=1)
            if line.rstrip().endswith(("\\", "`")) and not line.rstrip().endswith("``"):
                buf += line.rstrip()[:-1] + " "
                continue
            buf += line
            joined.append((buf, buf_line))
            buf = ""
        if buf:
            joined.append((buf, buf_line))
        for raw, line_no in joined:
            for argv in split_pipeline(raw):
                part = " ".join(argv)
                if not argv:
                    continue
                while argv and re.match(r"^[A-Z_][A-Z0-9_]*=", argv[0]):
                    argv = argv[1:]  # FOO=bar cmd
                if argv and argv[0] in ("sudo", "doas", "time", "exec"):
                    argv = argv[1:]
                if not argv:
                    continue
                out.append(Command(tuple(argv), line_no, part.strip(), True, saw_cd))
                if argv[0] in ("cd", "pushd", "Set-Location", "sl"):
                    saw_cd = True
    for code, line_no in doc.inline_code:
        code = _PROMPT_RE.sub("", code, count=1)
        saw_cd = False
        for argv in split_pipeline(code):
            part = " ".join(argv)
            if argv and argv[0] in ("sudo",):
                argv = argv[1:]
            if argv:
                out.append(Command(tuple(argv), line_no, part.strip(), False, saw_cd))
                if argv[0] == "cd":
                    saw_cd = True
    return out


# ------------------------------------------------------------------ installs


@dataclass(frozen=True)
class InstallCommand:
    ecosystem: str
    packages: tuple[str, ...]  # normalised package names
    local: bool  # installs from the working tree / a VCS url
    command: Command


_PY_VALUE_FLAGS = {"-r", "--requirement", "-c", "--constraint", "-i", "--index-url", "--extra-index-url", "-f",
                   "--find-links", "-t", "--target", "--python", "--prefix", "--root", "--src", "--upgrade-strategy",
                   "-p", "--with", "--from", "--group", "--extra", "--optional", "-G", "--source", "--index",
                   "--python-version", "--platform", "--only-binary", "--no-binary", "--trusted-host", "--cert",
                   "--proxy", "--timeout", "--retries", "--log", "--config-settings", "-C"}
_NODE_VALUE_FLAGS = {"--prefix", "--registry", "-w", "--workspace", "--filter", "-F", "--tag", "--cwd", "-C",
                     "--dir", "--save-prefix", "--omit", "--include", "--package", "-p", "--cache"}
_CARGO_VALUE_FLAGS = {"--version", "--vers", "--root", "--features", "-F", "--bin", "--example", "--target",
                      "--profile", "--registry", "--index", "--branch", "--tag", "--rev", "-j", "--jobs",
                      "--target-dir", "--rename", "--manifest-path", "-p", "--package", "--config"}
_CARGO_LOCAL_FLAGS = {"--path", "--git"}


def _strip_py(tok: str) -> str:
    tok = tok.strip("'\"")
    tok = re.split(r"[\[<>=!~;@ ]", tok, maxsplit=1)[0]
    return tok


def _strip_npm(tok: str) -> str:
    tok = tok.strip("'\"")
    at = tok.rfind("@")
    if at > 0:
        tok = tok[:at]
    return tok


def _is_local_token(tok: str) -> bool:
    t = tok.strip("'\"")
    return (
        t in (".", "..")
        or t.startswith(("./", "../", "/", "~/", ".\\", "file:", "git+", "git@", "github:", "gitlab:", "bitbucket:"))
        or re.match(r"^[a-z]+://", t) is not None
        or t.endswith((".whl", ".tar.gz", ".zip", ".tgz", ".crate"))
        or re.match(r"^\.\[[^\]]*\]$", t) is not None
        or t.startswith(".[")
    )


def _positional(args: list[str], value_flags: set[str]) -> tuple[list[str], list[str]]:
    """Return (positional args, values of local flags like -e/--path/--git)."""
    pos: list[str] = []
    local_vals: list[str] = []
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-e", "--editable", "--path", "--git"):
            if i + 1 < len(args):
                local_vals.append(args[i + 1])
            i += 2
            continue
        if a.startswith(("--editable=", "--path=", "--git=")):
            local_vals.append(a.split("=", 1)[1])
            i += 1
            continue
        if a.startswith("-"):
            if a in value_flags:
                i += 2
                continue
            i += 1
            continue
        pos.append(a)
        i += 1
    return pos, local_vals


def classify_install(cmd: Command) -> InstallCommand | None:
    argv = list(cmd.argv)
    if not argv:
        return None
    prog = argv[0].lower()
    if prog.endswith(".exe"):
        prog = prog[:-4]
    rest = argv[1:]

    # --- installing the working tree itself (clone-and-build instructions)
    local_forms = {
        "python": [("setup.py", "install"), ("setup.py", "develop"), ("uv", "sync"), ("poetry", "install"),
                   ("pdm", "install"), ("pipenv", "install"), ("hatch", "env"), ("rye", "sync"), ("flit", "install")],
        "node": [("npm", "ci"), ("npm", "link"), ("pnpm", "link"), ("yarn", "link")],
        "rust": [("cargo", "build"), ("cargo", "run")],
        "go": [("go", "build"), ("go", "run")],
        "php": [("composer", "install"), ("composer", "create-project")],
        "ruby": [("bundle", "install"), ("rake", "install")],
    }
    words = rest if _is_python(prog) else [prog, *rest]
    head = (words[0] if words else "", words[1] if len(words) > 1 else "")
    for eco, forms in local_forms.items():
        if head in forms:
            return InstallCommand(eco, (), True, cmd)
    if prog in ("dart", "flutter") and rest[:2] == ["pub", "get"]:
        return InstallCommand("dart", (), True, cmd)

    # --- python
    if _is_python(prog) and rest[:2] == ["-m", "pip"]:
        prog, rest = "pip", rest[2:]
    if prog in ("pip", "pip3") and rest and rest[0] == "install":
        return _mk("python", rest[1:], _PY_VALUE_FLAGS, _strip_py, cmd)
    if prog == "uv" and rest[:2] == ["pip", "install"]:
        return _mk("python", rest[2:], _PY_VALUE_FLAGS, _strip_py, cmd)
    if prog == "uv" and rest and rest[0] == "add":
        return _mk("python", rest[1:], _PY_VALUE_FLAGS, _strip_py, cmd)
    if prog == "uv" and rest[:2] in (["tool", "install"], ["tool", "run"]):
        return _mk("python", rest[2:3] + [a for a in rest[3:] if a.startswith("-")], _PY_VALUE_FLAGS, _strip_py, cmd)
    if prog in ("pipx",) and rest and rest[0] in ("install", "run", "inject"):
        pos, _ = _positional(rest[1:], _PY_VALUE_FLAGS)
        return _mk("python", pos[:1] if rest[0] == "run" else rest[1:], _PY_VALUE_FLAGS, _strip_py, cmd)
    if prog == "uvx":
        pos, _ = _positional(rest, _PY_VALUE_FLAGS)
        frm = [rest[i + 1] for i, a in enumerate(rest[:-1]) if a == "--from"]
        return _mk("python", (frm or pos[:1]), set(), _strip_py, cmd)
    if prog in ("poetry", "pdm", "rye", "hatch") and rest and rest[0] == "add":
        return _mk("python", rest[1:], _PY_VALUE_FLAGS, _strip_py, cmd)

    # --- node
    if prog == "npm" and rest and rest[0] in ("install", "i", "add", "isntall", "in", "ins", "inst", "insta", "instal"):
        return _mk("node", rest[1:], _NODE_VALUE_FLAGS, _strip_npm, cmd, empty_is_local=True)
    if prog in ("npx", "bunx", "pnpx"):
        pos, _ = _positional(rest, _NODE_VALUE_FLAGS)
        pkg = [rest[i + 1] for i, a in enumerate(rest[:-1]) if a in ("-p", "--package")]
        return _mk("node", (pkg or pos[:1]), set(), _strip_npm, cmd)
    if prog == "yarn":
        if rest[:2] == ["global", "add"]:
            return _mk("node", rest[2:], _NODE_VALUE_FLAGS, _strip_npm, cmd)
        if rest and rest[0] == "add":
            return _mk("node", rest[1:], _NODE_VALUE_FLAGS, _strip_npm, cmd)
        if rest and rest[0] == "dlx":
            pos, _ = _positional(rest[1:], _NODE_VALUE_FLAGS)
            return _mk("node", pos[:1], set(), _strip_npm, cmd)
        if not rest or rest[0] == "install":
            return InstallCommand("node", (), True, cmd)
    if prog == "pnpm":
        if rest and rest[0] in ("add",):
            return _mk("node", rest[1:], _NODE_VALUE_FLAGS, _strip_npm, cmd)
        if rest and rest[0] in ("install", "i"):
            return _mk("node", rest[1:], _NODE_VALUE_FLAGS, _strip_npm, cmd, empty_is_local=True)
        if rest and rest[0] == "dlx":
            pos, _ = _positional(rest[1:], _NODE_VALUE_FLAGS)
            return _mk("node", pos[:1], set(), _strip_npm, cmd)
    if prog == "bun" and rest and rest[0] in ("add", "install", "i"):
        return _mk("node", rest[1:], _NODE_VALUE_FLAGS, _strip_npm, cmd, empty_is_local=rest[0] != "add")

    # --- rust
    if prog == "cargo" and rest and rest[0] in ("install", "add", "binstall"):
        return _mk("rust", rest[1:], _CARGO_VALUE_FLAGS, lambda t: _strip_npm(t).strip("'\""), cmd)

    # --- go
    if prog == "go" and rest and rest[0] in ("install", "get"):
        pos, _ = _positional(rest[1:], set())
        pkgs = tuple(p.split("@")[0] for p in pos if p not in ("./...", "."))
        local = any(p in (".", "./...") or p.startswith("./") for p in pos)
        return InstallCommand("go", pkgs, local, cmd)

    # --- php / ruby / dart
    if prog == "composer" and ((rest and rest[0] == "require") or rest[:2] == ["global", "require"]):
        args = rest[2:] if rest[0] == "global" else rest[1:]
        return _mk("php", args, set(), lambda t: t.split(":")[0].strip("'\"").lower(), cmd)
    if prog == "gem" and rest and rest[0] == "install":
        return _mk("ruby", rest[1:], {"-v", "--version", "-s", "--source"}, lambda t: t.strip("'\""), cmd)
    if prog == "bundle" and rest and rest[0] == "add":
        return _mk("ruby", rest[1:], {"-v", "--version"}, lambda t: t.strip("'\""), cmd)
    if prog in ("dart", "flutter") and rest[:2] in (["pub", "add"], ["pub", "global"]):
        args = rest[2:] if rest[1] == "add" else rest[3:]
        return _mk("dart", args, set(), lambda t: t.split(":")[0].strip("'\""), cmd)
    return None


def _mk(eco, args, value_flags, strip, cmd, empty_is_local=False) -> InstallCommand:
    args = list(args)
    pos, local_vals = _positional(args, value_flags)
    local = bool(local_vals) or any(_is_local_token(p) for p in pos)
    if eco == "python" and any(a in ("-r", "--requirement") or a.startswith("--requirement=") for a in args):
        local = True  # installing the project's own requirements: a from-source setup
    pkgs = tuple(s for s in (strip(p) for p in pos if not _is_local_token(p)) if s and not s.startswith("$"))
    if not pos and not local_vals and empty_is_local:
        local = True
    return InstallCommand(eco, pkgs, local, cmd)


def normalize(ecosystem: str, name: str) -> str:
    n = name.strip().lower()
    if ecosystem == "python":
        return re.sub(r"[-_.]+", "-", n)
    if ecosystem == "rust":
        return n.replace("_", "-")
    return n


def looks_like(token: str, project_names: set[str]) -> bool:
    """Is the token plausibly an attempt to name this project (typo, separator or suffix variant)?"""
    import difflib

    t = re.sub(r"[^a-z0-9]", "", token.lower().split("/")[-1])
    for name in project_names:
        n = re.sub(r"[^a-z0-9]", "", name.lower().split("/")[-1])
        if not t or not n:
            continue
        if t == n or (len(n) >= 4 and (n in t or t in n)):
            return True
        if difflib.SequenceMatcher(None, t, n).ratio() >= 0.8:
            return True
    return False


def _is_python(prog: str) -> bool:
    return bool(re.fullmatch(r"python(?:3(?:\.\d+)?)?", prog)) or prog == "py"


def names_match(ecosystem: str, token: str, project_names: set[str]) -> bool:
    t = normalize(ecosystem, token)
    for name in project_names:
        n = normalize(ecosystem, name)
        if t == n:
            return True
        if ecosystem == "go" and (t.startswith(n + "/") or n.startswith(t + "/")):
            return True
    return False
