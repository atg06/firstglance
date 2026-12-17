"""`firstglance fix`: create the missing community and hygiene files.

Guarantees:
* never modifies or overwrites an existing file;
* writes each file atomically (temp file + rename), so an interrupted run
  leaves either the complete file or nothing;
* idempotent: running it twice produces the same tree as running it once.

OZ-008: generated files get normal permissions (0o666 & ~umask), the
create-if-absent fallback never overwrites, and the generated CI workflow and
CONTRIBUTING commands only mention things that exist in the repository.
"""
# Feature: OZ-008

from __future__ import annotations

import datetime as _dt
import json
import os
import re
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path

from .engine import Report
from .repo import Repo, run_git

SUPPORTED_LICENSES = ("MIT", "ISC", "BSD-2-Clause", "BSD-3-Clause")


class Plan(list):
    """List of PlannedFile; `.skipped` holds (rule, path, message) for files deliberately not generated."""

    def __init__(self, *a):
        super().__init__(*a)
        self.skipped: list[tuple[str, str, str]] = []


@dataclass
class PlannedFile:
    rule: str
    path: str
    content: str
    note: str = ""


# ----------------------------------------------------------------- licenses

_MIT = """MIT License

Copyright (c) {year} {holder}

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

_ISC = """ISC License

Copyright (c) {year}, {holder}

Permission to use, copy, modify, and/or distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
"""

_BSD_HEAD = """{title}

Copyright (c) {year}, {holder}

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this
   list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.
"""
_BSD_3RD = """
3. Neither the name of the copyright holder nor the names of its
   contributors may be used to endorse or promote products derived from
   this software without specific prior written permission.
"""
_BSD_TAIL = """
THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
"""


def license_text(spdx: str, holder: str, year: int) -> str:
    if spdx == "MIT":
        return _MIT.format(year=year, holder=holder)
    if spdx == "ISC":
        return _ISC.format(year=year, holder=holder)
    if spdx == "BSD-2-Clause":
        return _BSD_HEAD.format(title="BSD 2-Clause License", year=year, holder=holder) + _BSD_TAIL
    if spdx == "BSD-3-Clause":
        return _BSD_HEAD.format(title="BSD 3-Clause License", year=year, holder=holder) + _BSD_3RD + _BSD_TAIL
    raise ValueError(f"License {spdx!r} is not bundled. Supported: {', '.join(SUPPORTED_LICENSES)}. "
                     "For others, download the official text (e.g. from choosealicense.com).")


# -------------------------------------------------------------- templates

_GITIGNORE = {
    "common": ["# OS / editors", ".DS_Store", "Thumbs.db", "desktop.ini", "*.swp", "*~", ".idea/", ".vscode/*",
               "!.vscode/extensions.json", "", "# Environment", ".env", ".env.*", "!.env.example", ""],
    "python": ["# Python", "__pycache__/", "*.py[cod]", "*.egg-info/", ".eggs/", "build/", "dist/", ".venv/", "venv/",
               ".pytest_cache/", ".mypy_cache/", ".ruff_cache/", ".coverage", "htmlcov/", ".tox/", ".nox/", ""],
    "node": ["# Node", "node_modules/", "dist/", "build/", "coverage/", ".next/", ".nuxt/", ".turbo/", "*.log",
             "npm-debug.log*", "yarn-error.log*", "pnpm-debug.log*", ""],
    "rust": ["# Rust", "/target/", "**/*.rs.bk", ""],
    "go": ["# Go", "/bin/", "*.exe", "*.test", "*.out", "coverage.txt", ""],
    "java": ["# Java / JVM", "target/", "build/", ".gradle/", "*.class", "*.jar", "!gradle/wrapper/gradle-wrapper.jar", ""],
    "dotnet": ["# .NET", "bin/", "obj/", "*.user", "*.suo", ".vs/", "TestResults/", ""],
}


_PY_CANDIDATES = [(3, m) for m in range(9, 15)]
_PY_DEFAULT = ["3.11", "3.12", "3.13"]


def _py_install(repo: Repo) -> str | None:
    """The dependency-install command that matches what the repo actually has (OZ-008)."""
    if repo.exists("requirements-dev.txt"):
        return "python -m pip install -r requirements-dev.txt"
    if repo.exists("pyproject.toml") or repo.exists("setup.py"):
        return "python -m pip install -e ."
    if repo.exists("requirements.txt"):
        return "python -m pip install -r requirements.txt"
    return None


def _has_py_tests(repo: Repo) -> bool:
    for f in repo.files:
        name = f.rsplit("/", 1)[-1]
        if name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py")):
            return True
    return False


def _package_manager_field(repo: Repo) -> bool:
    try:
        data = json.loads(repo.text("package.json") or "{}")
    except ValueError:
        return False
    return isinstance(data, dict) and bool(data.get("packageManager"))


def _ver(text: str) -> tuple[int, ...] | None:
    m = re.fullmatch(r"(\d+(?:\.\d+)*)(?:\.\*)?", text.strip())
    return tuple(int(x) for x in m.group(1).split(".")) if m else None


def _py_satisfies(cand: tuple[int, int], spec: str) -> bool | None:
    """Does any 3.x.y patch release of `cand` satisfy `spec`? None if unparsable."""
    lo = (cand[0], cand[1], 0)
    hi = (cand[0], cand[1], 10**6)
    for clause in (c.strip() for c in spec.split(",")):
        if not clause:
            continue
        m = re.fullmatch(r"(>=|<=|==|!=|~=|>|<)\s*(.+)", clause)
        v = _ver(m.group(2)) if m else None
        if not m or v is None:
            return None
        op = m.group(1)
        pad = tuple(v) + (0,) * (3 - len(v))
        if op == ">=" and not hi >= pad:
            return False
        if op == ">" and not hi > pad:
            return False
        if op == "<=" and not lo <= pad:
            return False
        if op == "<" and not lo < pad:
            return False
        if op == "==" and (cand[: len(v)] != v[:2] if len(v) <= 2 else not lo <= pad <= hi):
            return False
        if op == "~=":
            upper = (v[0], v[1] + 1, 0) if len(v) >= 3 else (v[0] + 1, 0, 0)
            if not (hi >= pad and lo < upper):
                return False
    return True


def _python_versions(repo: Repo) -> list[str]:
    """Last three CPython minors (3.9-3.14) allowed by requires-python; 3.11-3.13 if unknown."""
    spec = None
    try:
        data = tomllib.loads(repo.text("pyproject.toml") or "")
        value = (data.get("project") or {}).get("requires-python")
        spec = value if isinstance(value, str) else None
    except (tomllib.TOMLDecodeError, ValueError):
        pass
    if not spec:
        return list(_PY_DEFAULT)
    ok = []
    for cand in _PY_CANDIDATES:
        res = _py_satisfies(cand, spec)
        if res is None:
            return list(_PY_DEFAULT)
        if res:
            ok.append(f"{cand[0]}.{cand[1]}")
    return ok[-3:] or list(_PY_DEFAULT)


def _origin_head_branch(repo: Repo) -> str | None:
    """origin's default branch, or None when unknown (then CI is not pinned to a branch) (OZ-008)."""
    if not repo.is_git:
        return None
    out = run_git(repo.root, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if out and "/" in out.strip():
        return out.strip().split("/", 1)[1] or None
    return None


def _ci_workflow(repo: Repo) -> str | None:
    jobs = []
    stacks = repo.stacks
    if "python" in stacks:
        install = _py_install(repo)
        has_tests = _has_py_tests(repo)
        versions = ", ".join(f'"{v}"' for v in _python_versions(repo))
        steps = ["      - run: python -m pip install --upgrade pip"]
        if install:
            steps.append(f"      - run: {install}")
        if has_tests:
            steps.append("      - run: python -m pip install pytest")
            steps.append("      - run: python -m pytest")
        jobs.append(f"""  python:
    runs-on: ${{{{ matrix.os }}}}
    strategy:
      fail-fast: false
      matrix:
        os: [ubuntu-latest, windows-latest, macos-latest]
        python-version: [{versions}]
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: ${{{{ matrix.python-version }}}}
""" + "\n".join(steps) + "\n")
    if "node" in stacks and repo.exists("package.json"):
        if repo.exists("pnpm-lock.yaml"):
            setup = "      - uses: pnpm/action-setup@v4\n"
            if not _package_manager_field(repo):
                setup += "        with:\n          version: 10\n"
            install, run = "pnpm install --frozen-lockfile", "pnpm"
            cache = "pnpm"
        elif repo.exists("yarn.lock"):
            setup, install, run, cache = "", "yarn install --frozen-lockfile", "yarn", "yarn"
        elif repo.exists("bun.lock") or repo.exists("bun.lockb"):
            setup, install, run, cache = "      - uses: oven-sh/setup-bun@v2\n", "bun install --frozen-lockfile", "bun", ""
        else:
            setup = ""
            install = "npm ci" if repo.exists("package-lock.json") else "npm install"
            run, cache = "npm", "npm" if repo.exists("package-lock.json") else ""
        node = repo.manifest("node")
        steps_run = []
        scripts = node.scripts if node else {}
        for s in ("lint", "build", "test"):
            if s in scripts:
                steps_run.append(f"      - run: {run} run {s}")
        # OZ-008: only scripts that exist; with none, only the install step remains.
        cache_line = f"\n          cache: {cache}" if cache else ""
        jobs.append(f"""  node:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
{setup}      - uses: actions/setup-node@v4
        with:
          node-version: lts/*{cache_line}
      - run: {install}
""" + "".join(line + "\n" for line in steps_run))
    if "rust" in stacks and repo.exists("Cargo.toml"):
        jobs.append("""  rust:
    runs-on: ${{ matrix.os }}
    strategy:
      fail-fast: false
      matrix:
        os: [ubuntu-latest, windows-latest, macos-latest]
    steps:
      - uses: actions/checkout@v4
      - run: rustup update stable && rustup default stable
      - run: cargo build --verbose
      - run: cargo test --verbose
""")
    if "go" in stacks and repo.exists("go.mod"):
        jobs.append("""  go:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-go@v5
        with:
          go-version-file: go.mod
      - run: go vet ./...
      - run: go test ./...
""")
    if not jobs:
        return None
    branch = _origin_head_branch(repo)
    push = f"  push:\n    branches: [{branch}]\n" if branch else "  push:\n"
    return ("name: CI\n\non:\n" + push + "  pull_request:\n\n"
            "permissions:\n  contents: read\n\njobs:\n" + "\n".join(jobs))


def _dev_commands(repo: Repo) -> tuple[list[str], list[str]]:
    setup, test = [], []
    if "python" in repo.stacks:
        setup += ["python -m venv .venv", "source .venv/bin/activate  # Windows: .venv\\Scripts\\activate"]
        install = _py_install(repo)
        if install:
            setup.append(install)
        if _has_py_tests(repo):
            setup.append("python -m pip install pytest")
            test.append("python -m pytest")
    if "node" in repo.stacks and repo.exists("package.json"):
        pm = "pnpm" if repo.exists("pnpm-lock.yaml") else "yarn" if repo.exists("yarn.lock") else "npm"
        setup.append(f"{pm} install")
        node = repo.manifest("node")
        if node and "test" in node.scripts:
            test.append(f"{pm} test")
    if "rust" in repo.stacks:
        setup.append("cargo build")
        test.append("cargo test")
    if "go" in repo.stacks:
        setup.append("go build ./...")
        test.append("go test ./...")
    return setup, test


def _project_name(repo: Repo) -> str:
    for m in repo.manifests:
        if m.name:
            return m.name.split("/")[-1]
    return repo.root.name


def _install_line(repo: Repo) -> str:
    for m in repo.manifests:
        if not m.name or m.private:
            continue
        if m.ecosystem == "python":
            return f"pip install {m.name}"
        if m.ecosystem == "node":
            return f"npm install {m.name}"
        if m.ecosystem == "rust":
            return f"cargo install {m.name}"
        if m.ecosystem == "go":
            return f"go install {m.name}@latest"
    slug = repo.github_slug
    if slug:
        return f"git clone https://github.com/{slug[0]}/{slug[1]}.git"
    return "git clone <this repository>"


def _readme_footer(repo: Repo, failing: set[str]) -> str:
    parts = []
    contributing = next(iter(repo.find("contributing*", dirs=("", ".github", "docs"))), None)
    if contributing or "FG302" in failing:
        parts.append(f"## Contributing\n\nSee [CONTRIBUTING.md]({contributing or 'CONTRIBUTING.md'}).\n")
    lic = next(iter(repo.find("license*", "licence*", "copying*")), None)
    if lic or "FG301" in failing:
        parts.append(f"## License\n\nSee [{lic or 'LICENSE'}]({lic or 'LICENSE'}).\n")
    return ("\n" + "\n".join(parts)) if parts else ""


def plan(report: Report, repo: Repo, license_id: str | None = None, holder: str | None = None,
         only: set[str] | None = None) -> Plan:
    failing = {r.rule.id for r in report.results if r.status == "fail"}
    if only:
        failing &= only
    year = _dt.date.today().year
    name = _project_name(repo)
    slug = repo.github_slug
    out = Plan()

    def add(rule: str, path: str, content: str, note: str = "") -> None:
        if rule in failing and not (repo.root / path).exists():
            out.append(PlannedFile(rule, path, content, note))

    if "FG100" in failing:
        desc = next((m.description for m in repo.manifests if m.description), None)
        setup, _ = _dev_commands(repo)
        add("FG100", "README.md", f"""# {name}

{desc or "TODO: write a description - what does it do, who is it for, why is it different?"}

<!-- Add a screenshot or GIF here: ![{name} in action](docs/screenshot.png) -->

## Install

```bash
{_install_line(repo)}
```

## Usage

TODO: add a usage example.

```bash
# The smallest example that does something useful
```

""" + _readme_footer(repo, failing), "starter - fill in the description, usage and a screenshot")

    if "FG301" in failing:
        declared = next((m.license for m in repo.manifests if m.license), None)
        chosen = license_id
        note = ""
        if not chosen:
            from .licenses import parse_expression

            ids = parse_expression(declared) if declared else set()
            # OZ-010: deterministic - first bundled license in SUPPORTED_LICENSES order.
            chosen = next((i for i in SUPPORTED_LICENSES if i in ids), None)
            if chosen:
                note = f"matches '{declared}' in your manifest"
            elif declared:
                if "FG301" in failing and not (repo.root / "LICENSE").exists():
                    out.skipped.append(("FG301", "LICENSE", f"manifest declares {declared}; add the official text "
                                        "(e.g. from choosealicense.com) or pass --license"))
            else:
                chosen = "MIT"
                note = "MIT chosen by default - pass --license to change"
        who = holder or repo.git_config("user.name") or next(
            (m.name for m in repo.manifests if m.name), None) or f"The {name} authors"
        if chosen:
            add("FG301", "LICENSE", license_text(chosen, who, year), f"{chosen}, © {year} {who}" + (f" ({note})" if note else ""))

    if "FG302" in failing:
        setup, test = _dev_commands(repo)
        setup_block = "\n".join(setup) or "# see README.md"
        test_block = "\n".join(test) or "# see README.md"
        add("FG302", "CONTRIBUTING.md", f"""# Contributing to {name}

Thanks for taking the time to contribute! Bug reports, ideas, docs and code are all welcome.

## Reporting bugs and asking for features

Search the existing issues first. If nothing matches, open a new issue using the template and include
what you expected, what happened instead, and the exact steps or command to reproduce it.

## Development setup

```bash
{setup_block}
```

## Running the tests

```bash
{test_block}
```

## Sending a pull request

1. Fork the repository and create a branch from the default branch.
2. Keep the change focused; add or update tests for behaviour you change.
3. Make sure the tests pass locally.
4. Describe *why* the change is needed in the pull request.

By contributing you agree that your contribution is licensed under the project's license and that you
will follow the [code of conduct](CODE_OF_CONDUCT.md).
""")

    if "FG303" in failing:
        contact = (f"by opening a private report at https://github.com/{slug[0]}/{slug[1]}/security/advisories/new "
                   "or by contacting a maintainer directly") if slug else "by contacting a maintainer directly"
        add("FG303", "CODE_OF_CONDUCT.md", f"""# Code of Conduct

This project follows the [Contributor Covenant, version 2.1](https://www.contributor-covenant.org/version/2/1/code_of_conduct/).

In short: be welcoming and respectful, assume good intent, give and accept constructive feedback
gracefully, and focus on what is best for the community. Harassment, insults and personal attacks
are not tolerated in issues, pull requests, discussions or any other project space.

## Reporting

Report unacceptable behaviour {contact}. Reports are handled confidentially, and maintainers may
remove, edit or reject contributions, or ban participants, who do not follow this code.
""")

    if "FG304" in failing:
        how = (f"Please use GitHub's private vulnerability reporting: "
               f"<https://github.com/{slug[0]}/{slug[1]}/security/advisories/new>.") if slug else \
            "Please contact the maintainers privately (see the repository owner's profile) instead of opening a public issue."
        add("FG304", "SECURITY.md", f"""# Security Policy

## Supported versions

Security fixes are released for the latest version only. Please upgrade before reporting.

## Reporting a vulnerability

**Do not open a public issue for security problems.**

{how}

Include a description of the problem, the affected version and steps to reproduce. You should
receive an answer within a few days; once a fix is released you will be credited unless you
prefer to stay anonymous.
""")

    if "FG305" in failing:
        add("FG305", ".github/ISSUE_TEMPLATE/bug_report.yml", """name: Bug report
description: Something does not work as expected
labels: [bug]
body:
  - type: textarea
    id: what-happened
    attributes:
      label: What happened?
      description: What did you expect, and what happened instead?
    validations:
      required: true
  - type: textarea
    id: reproduce
    attributes:
      label: Steps to reproduce
      description: The exact commands or steps, and a minimal example if possible.
      render: shell
    validations:
      required: true
  - type: input
    id: version
    attributes:
      label: Version
      description: Which version are you using?
    validations:
      required: true
  - type: input
    id: environment
    attributes:
      label: Environment
      description: Operating system, runtime version, anything else relevant.
""")
        add("FG305", ".github/ISSUE_TEMPLATE/feature_request.yml", """name: Feature request
description: Suggest an idea or improvement
labels: [enhancement]
body:
  - type: textarea
    id: problem
    attributes:
      label: What problem would this solve?
    validations:
      required: true
  - type: textarea
    id: solution
    attributes:
      label: What would you like to happen?
  - type: textarea
    id: alternatives
    attributes:
      label: Alternatives you have considered
""")

    if "FG306" in failing:
        add("FG306", ".github/pull_request_template.md", """## What does this change?

<!-- A short description of the change and why it is needed. Link the issue it fixes: Fixes #123 -->

## How was it tested?

<!-- Commands you ran, screenshots for UI changes. -->

## Checklist

- [ ] Tests added or updated
- [ ] Documentation updated (README, docs, changelog) if behaviour changed
""")

    if "FG401" in failing:
        lines = list(_GITIGNORE["common"])
        for stack in ("python", "node", "rust", "go", "java", "dotnet"):
            if stack in repo.stacks:
                lines += _GITIGNORE[stack]
        add("FG401", ".gitignore", "\n".join(lines).rstrip() + "\n")

    if "FG402" in failing:
        wf = _ci_workflow(repo)
        if wf:
            add("FG402", ".github/workflows/ci.yml", wf, "review the steps - they were inferred from your stack")

    if "FG404" in failing:
        version = None
        for m in repo.manifests:
            if m.path == "package.json":
                import json

                try:
                    version = json.loads(repo.text("package.json") or "{}").get("version")
                except ValueError:
                    pass
        add("FG404", "CHANGELOG.md", """# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]
""" + (f"\n## [{version}]\n\n- Initial release.\n" if version else ""))
    return out


def write_atomic(root: Path, rel: str, content: str) -> bool:
    """Create root/rel with content unless it already exists. Returns True if written."""
    candidate = root / rel
    if candidate.is_symlink() or candidate.exists():
        return False
    root_real = root.resolve()
    parent = candidate.parent
    if not parent.resolve().is_relative_to(root_real):
        raise ValueError(f"refusing to write outside the repository: {rel}")
    parent.mkdir(parents=True, exist_ok=True)
    target = parent.resolve() / candidate.name
    if not target.is_relative_to(root_real) or target == root_real:
        raise ValueError(f"refusing to write outside the repository: {rel}")
    fd, tmp = tempfile.mkstemp(prefix=".firstglance-", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        # mkstemp creates 0600; normal files are 0o666 & ~umask (OZ-008).
        umask = os.umask(0)
        os.umask(umask)
        try:
            os.chmod(tmp, 0o666 & ~umask)
        except OSError:
            pass
        try:
            os.link(tmp, target)  # atomic create-if-absent; fails if target appeared meanwhile
        except FileExistsError:
            return False
        except OSError:
            # No hard links (FAT, some Windows setups): create-if-absent, never replace (OZ-008).
            try:
                out_fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o666)
            except FileExistsError:
                return False
            try:
                with os.fdopen(out_fd, "wb") as out:
                    out.write(content.encode("utf-8"))
            except BaseException:
                try:
                    os.unlink(target)  # our own partial file
                except OSError:
                    pass
                raise
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return True


def normalize_only(items: list[str] | None) -> set[str] | None:
    if not items:
        return None
    alias = {"readme": "FG100", "license": "FG301", "contributing": "FG302", "code-of-conduct": "FG303",
             "coc": "FG303", "security": "FG304", "issue-templates": "FG305", "pr-template": "FG306",
             "gitignore": "FG401", "ci": "FG402", "changelog": "FG404"}
    out = set()
    for raw in items:
        for item in re.split(r"[,\s]+", raw):
            if not item:
                continue
            key = item.lower()
            if key in alias:
                out.add(alias[key])
            elif re.fullmatch(r"fg\d{3}", key):
                out.add(key.upper())
            else:
                raise ValueError(f"unknown fix target '{item}'. Use one of: {', '.join(sorted(alias))}")
    return out
