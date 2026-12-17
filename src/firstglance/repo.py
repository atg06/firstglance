"""Read-only view of a repository on disk.

Safety: firstglance never executes code from the scanned repository. The only
external program it runs is ``git`` itself, and always with options that
disable repository-controlled command execution (fsmonitor, hooks, pagers,
external diff/textconv).
"""
# Feature: OZ-002

from __future__ import annotations

import fnmatch
import functools
import json
import os
import re
import subprocess
import tomllib
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path, PurePosixPath

from . import markdown

SKIP_DIRS = {
    ".git", "node_modules", ".venv", "venv", "env", "__pycache__", ".tox", ".nox",
    "target", "dist", "build", ".mypy_cache", ".pytest_cache", ".ruff_cache",
    ".next", ".nuxt", ".gradle", ".idea", "vendor", "bower_components", ".cache",
    "coverage", "htmlcov", ".eggs", "site-packages",
}
MAX_FILES = 200_000
MAX_TEXT_BYTES = 2_000_000

@functools.cache
def _git_exe() -> str | None:
    """Locate git using only absolute PATH entries.

    CreateProcess on Windows (and a "." PATH entry anywhere) would otherwise let a
    scanned repository supply its own ``git`` executable.
    """
    names = ["git.exe", "git.cmd", "git"] if os.name == "nt" else ["git"]
    for d in os.environ.get("PATH", "").split(os.pathsep):
        d = d.strip().strip('"')
        if not d or d == "." or not os.path.isabs(d):
            continue
        for name in names:
            cand = os.path.join(d, name)
            if os.path.isfile(cand) and os.access(cand, os.X_OK):
                return cand
    return None


_SAFE_GIT = [
    "-c", "core.fsmonitor=false",
    "-c", f"core.hooksPath={os.devnull}",
    "-c", "core.pager=cat",
    "-c", "diff.external=",
    "-c", "protocol.file.allow=never",
    "--no-pager",
]


def run_git(root: Path, *args: str, timeout: float = 20) -> str | None:
    exe = _git_exe()
    if exe is None:
        return None
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_OPTIONAL_LOCKS"] = "0"
    try:
        out = subprocess.run(
            [exe, *_SAFE_GIT, "-C", str(root), *args],
            capture_output=True,
            timeout=timeout,
            env=env,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return out.stdout.decode("utf-8", "replace")


@dataclass
class Manifest:
    ecosystem: str  # python | node | rust | go | php | ruby | java | dotnet | dart | elixir
    path: str  # repo-relative posix path
    name: str | None = None
    names: set[str] = field(default_factory=set)  # all publishable names (workspaces)
    license: str | None = None
    description: str | None = None
    repository: str | None = None
    homepage: str | None = None
    keywords: list[str] = field(default_factory=list)
    private: bool = False
    workspace: bool = False
    scripts: dict[str, str] = field(default_factory=dict)
    readme: str | None = None
    publishes_readme: bool = False
    classifiers: list[str] = field(default_factory=list)


def _exact_case(root: Path, rel: str) -> bool:
    cur = root
    for part in rel.split("/"):
        try:
            if part not in os.listdir(cur):
                return False
        except OSError:
            return False
        cur = cur / part
    return True


def read_text(path: Path, limit: int = MAX_TEXT_BYTES) -> str | None:
    try:
        if not path.is_file() or (path.is_symlink() and not path.resolve().is_file()):
            return None
        with open(path, "rb") as fh:
            data = fh.read(limit)
    except OSError:
        return None
    # Windows PowerShell 5.1 writes UTF-16 with a BOM (`echo "# x" > README.md`).
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            return None
    if b"\x00" in data[:8192]:
        return None
    return data.decode("utf-8", "replace")


class Repo:
    def __init__(self, root: str | os.PathLike[str]):
        self.root = Path(root).resolve()
        if not self.root.is_dir():
            raise NotADirectoryError(str(root))

    # ------------------------------------------------------------------ files
    @cached_property
    def is_git(self) -> bool:
        out = run_git(self.root, "rev-parse", "--is-inside-work-tree")
        return out is not None and out.strip() == "true"

    @cached_property
    def git_prefix(self) -> str:
        """Path of root relative to the git top-level ('' when root is top)."""
        out = run_git(self.root, "rev-parse", "--show-prefix") if self.is_git else None
        return (out or "").strip()

    @cached_property
    def files(self) -> list[str]:
        """All non-ignored files, repo-relative, posix separators, sorted."""
        if self.is_git:
            out = run_git(self.root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", ".")
            if out is not None:
                result = sorted({p for p in out.split("\0") if p and (self.root / p).exists()})
                return result[:MAX_FILES]
        return self._walk()

    @cached_property
    def tracked_files(self) -> list[str] | None:
        """Files committed to git (None when not a git repo)."""
        if not self.is_git:
            return None
        out = run_git(self.root, "ls-files", "-z", "--cached", "--", ".")
        if out is None:
            return None
        return sorted(p for p in out.split("\0") if p)

    def _walk(self) -> list[str]:
        result: list[str] = []
        for dirpath, dirnames, filenames in os.walk(self.root, followlinks=False):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.endswith(".egg-info"))
            rel_dir = Path(dirpath).relative_to(self.root)
            for name in sorted(filenames):
                result.append((rel_dir / name).as_posix() if str(rel_dir) != "." else name)
                if len(result) >= MAX_FILES:
                    return result
        return sorted(result)

    @cached_property
    def file_set(self) -> set[str]:
        return set(self.files)

    @cached_property
    def dir_set(self) -> set[str]:
        dirs = {""}
        for f in self.files:
            parts = f.split("/")[:-1]
            for i in range(1, len(parts) + 1):
                dirs.add("/".join(parts[:i]))
        return dirs

    @cached_property
    def lower_index(self) -> dict[str, list[str]]:
        idx: dict[str, list[str]] = {}
        for p in list(self.file_set) + list(self.dir_set):
            idx.setdefault(p.lower(), []).append(p)
        return idx

    def exists(self, rel: str) -> bool:
        rel = rel.strip("/")
        if rel in self.file_set or rel in self.dir_set:
            return True
        # Outside git, symlinked directories are not walked; ask the filesystem (exact case only).
        if not self.is_git and rel:
            p = self.root / rel
            return p.exists() and self.case_insensitive_match(rel) is None and _exact_case(self.root, rel)
        return False

    def case_insensitive_match(self, rel: str) -> str | None:
        hits = self.lower_index.get(rel.strip("/").lower())
        return hits[0] if hits else None

    def find(self, *patterns: str, dirs: tuple[str, ...] = ("",)) -> list[str]:
        """Case-insensitive glob match of file names inside the given dirs."""
        found = []
        for f in self.files:
            parent, _, name = f.rpartition("/")
            if parent not in dirs:
                continue
            low = name.lower()
            if any(fnmatch.fnmatchcase(low, p.lower()) for p in patterns):
                found.append(f)
        return found

    def _inside(self, rel: str) -> Path | None:
        """Real path of rel when it stays inside the repo and outside .git, else None."""
        try:
            real = (self.root / rel).resolve()
            parts = real.relative_to(self.root).parts
        except (OSError, ValueError, RuntimeError):
            return None
        if ".git" in parts:
            return None
        return real

    def text(self, rel: str) -> str | None:
        real = self._inside(rel)
        return read_text(real) if real else None

    def size(self, rel: str) -> int:
        real = self._inside(rel)
        if real is None:
            return 0
        try:
            return real.stat().st_size
        except OSError:
            return 0

    # ----------------------------------------------------------------- readme
    @cached_property
    def readme_path(self) -> str | None:
        # GitHub's precedence: .github/, root, docs/.
        for d in (".github", "", "docs"):
            hits = self.find("readme.md", "readme.markdown", "readme.mdown", "readme.mkdn", "readme", "readme.txt",
                             "readme.rst", "readme.adoc", "readme.org", dirs=(d,))
            hits.sort(key=lambda p: (not p.lower().endswith((".md", ".markdown")), p))
            if hits:
                return hits[0]
        return None

    @cached_property
    def readme(self) -> markdown.MarkdownDoc | None:
        if not self.readme_path:
            return None
        txt = self.text(self.readme_path)
        if txt is None:
            return None
        return markdown.parse(txt)

    @property
    def readme_is_markdown(self) -> bool:
        p = (self.readme_path or "").lower()
        return p.endswith((".md", ".markdown", ".mdown", ".mkdn")) or PurePosixPath(p).suffix == ""

    # -------------------------------------------------------------- git meta
    @cached_property
    def remote_url(self) -> str | None:
        if not self.is_git:
            return None
        out = run_git(self.root, "remote", "get-url", "origin")
        if out:
            return out.strip()
        out = run_git(self.root, "remote")
        if out and out.split():
            first = out.split()[0]
            got = run_git(self.root, "remote", "get-url", first)
            return got.strip() if got else None
        return None

    @cached_property
    def github_slug(self) -> tuple[str, str] | None:
        url = self.remote_url or ""
        m = re.search(r"github\.com[:/]+([^/\s]+)/([^/\s]+?)(?:\.git)?/?$", url)
        if m:
            return m.group(1), m.group(2)
        for man in self.manifests:
            m = re.search(r"github\.com[:/]+([^/\s]+)/([^/\s#?]+?)(?:\.git)?(?:[/#?].*)?$", man.repository or "")
            if m:
                return m.group(1), m.group(2)
        return None

    @cached_property
    def default_branch(self) -> str:
        if self.is_git:
            out = run_git(self.root, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
            if out and "/" in out:
                return out.strip().split("/", 1)[1]
            out = run_git(self.root, "branch", "--show-current")
            if out and out.strip():
                return out.strip()
        return "main"

    def git_config(self, key: str) -> str | None:
        out = run_git(self.root, "config", "--get", key)
        return out.strip() if out and out.strip() else None

    # -------------------------------------------------------------- manifests
    @cached_property
    def manifests(self) -> list[Manifest]:
        found: list[Manifest] = []
        for loader in (_load_pyproject, _load_package_json, _load_cargo, _load_gomod, _load_composer,
                       _load_gemspec, _load_pubspec, _load_mix):
            try:
                m = loader(self)
            except Exception:  # a broken manifest must never crash the scan
                m = None
            if m:
                found.append(m)
        return found

    def manifest(self, ecosystem: str) -> Manifest | None:
        return next((m for m in self.manifests if m.ecosystem == ecosystem), None)

    @cached_property
    def stacks(self) -> set[str]:
        s = {m.ecosystem for m in self.manifests}
        exts = {PurePosixPath(f).suffix.lower() for f in self.files[:20000]}
        if exts & {".py"} and not s & {"python"}:
            s.add("python")
        if exts & {".ts", ".tsx", ".js", ".mjs", ".jsx"} and "node" not in s and any(
            f.endswith("package.json") for f in self.files
        ):
            s.add("node")
        if ".go" in exts:
            s.add("go")
        if ".rs" in exts:
            s.add("rust")
        if exts & {".java", ".kt"} or self.exists("pom.xml") or self.exists("build.gradle") or self.exists("build.gradle.kts"):
            s.add("java")
        if exts & {".cs", ".fs"} or any(f.endswith((".csproj", ".sln")) for f in self.files[:20000]):
            s.add("dotnet")
        return s


# ---------------------------------------------------------------------------
# manifest loaders


def _toml(repo: Repo, rel: str) -> dict | None:
    txt = repo.text(rel)
    if txt is None:
        return None
    try:
        return tomllib.loads(txt)
    except tomllib.TOMLDecodeError:
        return None


def _license_from_pyproject(project: dict) -> str | None:
    lic = project.get("license")
    if isinstance(lic, str):
        return lic
    if isinstance(lic, dict):
        if isinstance(lic.get("text"), str) and len(lic["text"]) < 100:
            return lic["text"]
    return None


def _load_pyproject(repo: Repo) -> Manifest | None:
    data = None
    path = "pyproject.toml"
    if repo.exists(path):
        data = _toml(repo, path)
    if data is None:
        if repo.exists("setup.cfg"):
            return _load_setup_cfg(repo)
        if repo.exists("setup.py"):
            return _load_setup_py(repo)
        return None
    project = data.get("project") or {}
    poetry = (data.get("tool") or {}).get("poetry") or {}
    if not project and not poetry:
        cfg = _load_setup_cfg(repo) if repo.exists("setup.cfg") else None
        if cfg:
            return cfg
        if repo.exists("setup.py"):
            return _load_setup_py(repo)
        return Manifest(ecosystem="python", path=path, workspace=True)
    m = Manifest(ecosystem="python", path=path)
    m.name = project.get("name") or poetry.get("name")
    m.description = project.get("description") or poetry.get("description")
    m.license = _license_from_pyproject(project) or (poetry.get("license") if isinstance(poetry.get("license"), str) else None)
    urls = project.get("urls") or {}
    lowered = {str(k).lower(): v for k, v in urls.items()} if isinstance(urls, dict) else {}
    m.repository = next((v for k, v in lowered.items() if k in ("repository", "source", "source code", "github", "code")), None) \
        or poetry.get("repository")
    m.homepage = lowered.get("homepage") or poetry.get("homepage")
    if not m.repository:
        m.repository = next((v for v in lowered.values() if isinstance(v, str) and "github.com" in v), None)
    m.keywords = list(project.get("keywords") or poetry.get("keywords") or [])
    m.classifiers = list(project.get("classifiers") or poetry.get("classifiers") or [])
    readme = project.get("readme") or poetry.get("readme")
    if isinstance(readme, dict):
        readme = readme.get("file")
    if isinstance(readme, list):
        readme = readme[0] if readme else None
    m.readme = readme if isinstance(readme, str) else None
    m.publishes_readme = bool(m.readme) and "readme" not in (project.get("dynamic") or [])
    if "Private :: Do Not Upload" in m.classifiers:
        m.private = True
    if m.name:
        m.names.add(m.name)
    return m


def _load_setup_cfg(repo: Repo) -> Manifest | None:
    import configparser

    txt = repo.text("setup.cfg")
    if not txt:
        return None
    cp = configparser.ConfigParser(interpolation=None)
    try:
        cp.read_string(txt)
    except configparser.Error:
        return None
    if not cp.has_section("metadata"):
        return None
    md = cp["metadata"]
    m = Manifest(ecosystem="python", path="setup.cfg", name=md.get("name"), description=md.get("description"),
                 license=md.get("license"), homepage=md.get("url"))
    m.keywords = [k.strip() for k in re.split(r"[,\n]", md.get("keywords", "")) if k.strip()]
    m.classifiers = [c.strip() for c in md.get("classifiers", "").splitlines() if c.strip()]
    for line in md.get("project_urls", "").splitlines():
        key, _, url = line.partition("=")
        url = url.strip()
        if url and ("github.com" in url or key.strip().lower() in ("source", "source code", "repository", "code")):
            m.repository = m.repository or url
    ld = md.get("long_description", "")
    if ld.startswith("file:"):
        m.readme = ld.split(":", 1)[1].strip()
        m.publishes_readme = True
    if m.name:
        m.names.add(m.name)
    return m


def _load_setup_py(repo: Repo) -> Manifest | None:
    """Best effort: read literal keyword arguments. Never executes setup.py."""
    txt = repo.text("setup.py") or ""
    m = Manifest(ecosystem="python", path="setup.py")
    for key in ("name", "description", "license", "url"):
        mm = re.search(rf"\b{key}\s*=\s*['\"]([^'\"]+)['\"]", txt)
        if mm:
            setattr(m, {"url": "homepage"}.get(key, key), mm.group(1))
    if m.name:
        m.names.add(m.name)
    m.publishes_readme = "long_description" in txt and "README" in txt
    return m


def _load_package_json(repo: Repo) -> Manifest | None:
    txt = repo.text("package.json")
    if txt is None:
        return None
    try:
        data = json.loads(txt)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    m = Manifest(ecosystem="node", path="package.json")
    m.name = data.get("name") if isinstance(data.get("name"), str) else None
    m.description = data.get("description") if isinstance(data.get("description"), str) else None
    lic = data.get("license")
    if isinstance(lic, dict):
        lic = lic.get("type")
    m.license = lic if isinstance(lic, str) else None
    repo_field = data.get("repository")
    if isinstance(repo_field, dict):
        repo_field = repo_field.get("url")
    m.repository = repo_field if isinstance(repo_field, str) else None
    if m.repository and re.match(r"^[\w.-]+/[\w.-]+$", m.repository):
        m.repository = f"https://github.com/{m.repository}"
    elif m.repository and m.repository.startswith("github:"):
        m.repository = "https://github.com/" + m.repository.split(":", 1)[1]
    m.homepage = data.get("homepage") if isinstance(data.get("homepage"), str) else None
    m.keywords = [k for k in (data.get("keywords") or []) if isinstance(k, str)]
    m.private = bool(data.get("private"))
    scripts = data.get("scripts")
    m.scripts = {k: v for k, v in scripts.items() if isinstance(v, str)} if isinstance(scripts, dict) else {}
    m.publishes_readme = not m.private
    if m.name:
        m.names.add(m.name)
    ws = data.get("workspaces")
    if isinstance(ws, dict):
        ws = ws.get("packages")
    patterns = [w for w in ws if isinstance(w, str)] if isinstance(ws, list) else []
    pnpm_ws = repo.text("pnpm-workspace.yaml")
    if pnpm_ws:
        patterns += re.findall(r"^\s*-\s*['\"]?([^'\"\n#]+?)['\"]?\s*$", pnpm_ws, re.M)
    if patterns:
        m.workspace = True
        for f in repo.files:
            if not f.endswith("/package.json") or "node_modules/" in f:
                continue
            d = f[: -len("/package.json")]
            if any(fnmatch.fnmatchcase(d, p.rstrip("/")) or fnmatch.fnmatchcase(d, p.rstrip("/").replace("/**", "/*"))
                   or (p.endswith("/**") and d.startswith(p[:-3])) for p in patterns if not p.startswith("!")):
                try:
                    sub = json.loads(repo.text(f) or "{}")
                except json.JSONDecodeError:
                    continue
                if isinstance(sub, dict) and isinstance(sub.get("name"), str) and not sub.get("private"):
                    m.names.add(sub["name"])
    return m


def _load_cargo(repo: Repo) -> Manifest | None:
    data = _toml(repo, "Cargo.toml") if repo.exists("Cargo.toml") else None
    if data is None:
        return None
    m = Manifest(ecosystem="rust", path="Cargo.toml")
    pkg = data.get("package") or {}
    ws = data.get("workspace") or {}
    ws_pkg = ws.get("package") or {}

    def field_of(table: dict, key: str):
        v = table.get(key)
        if isinstance(v, dict) and v.get("workspace"):
            return ws_pkg.get(key)
        return v

    m.name = pkg.get("name")
    m.description = field_of(pkg, "description") or ws_pkg.get("description")
    lic = field_of(pkg, "license") or ws_pkg.get("license")
    m.license = lic if isinstance(lic, str) else None
    m.repository = field_of(pkg, "repository") or ws_pkg.get("repository")
    m.homepage = field_of(pkg, "homepage") or ws_pkg.get("homepage")
    kw = field_of(pkg, "keywords") or ws_pkg.get("keywords") or []
    m.keywords = [k for k in kw if isinstance(k, str)]
    m.private = pkg.get("publish") is False
    readme = field_of(pkg, "readme")
    m.readme = readme if isinstance(readme, str) else None
    m.publishes_readme = bool(pkg) and readme is not False and not m.private
    if m.name:
        m.names.add(m.name)
    members = ws.get("members") or []
    if members:
        m.workspace = True
        for f in repo.files:
            if not f.endswith("/Cargo.toml"):
                continue
            d = f[: -len("/Cargo.toml")]
            if any(fnmatch.fnmatchcase(d, p.rstrip("/")) for p in members if isinstance(p, str)):
                sub = _toml(repo, f) or {}
                name = (sub.get("package") or {}).get("name")
                if isinstance(name, str) and (sub.get("package") or {}).get("publish") is not False:
                    m.names.add(name)
    return m


def _load_gomod(repo: Repo) -> Manifest | None:
    txt = repo.text("go.mod") if repo.exists("go.mod") else None
    if not txt:
        return None
    mm = re.search(r"^\s*module\s+(\S+)", txt, re.M)
    m = Manifest(ecosystem="go", path="go.mod", name=mm.group(1) if mm else None)
    if m.name:
        m.names.add(m.name)
        if m.name.startswith("github.com/"):
            m.repository = "https://" + "/".join(m.name.split("/")[:3])
    return m


def _load_composer(repo: Repo) -> Manifest | None:
    txt = repo.text("composer.json") if repo.exists("composer.json") else None
    if not txt:
        return None
    try:
        data = json.loads(txt)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    lic = data.get("license")
    if isinstance(lic, list):
        lic = " OR ".join(x for x in lic if isinstance(x, str))
    m = Manifest(ecosystem="php", path="composer.json", name=data.get("name"), description=data.get("description"),
                 license=lic if isinstance(lic, str) else None, homepage=data.get("homepage"))
    m.keywords = [k for k in (data.get("keywords") or []) if isinstance(k, str)]
    support = data.get("support") if isinstance(data.get("support"), dict) else {}
    src = support.get("source")
    m.repository = src if isinstance(src, str) else None
    # An application skeleton ("type": "project") is created, not required as a dependency.
    m.private = data.get("type") == "project"
    if m.name:
        m.names.add(m.name)
    return m


def _load_gemspec(repo: Repo) -> Manifest | None:
    specs = repo.find("*.gemspec")
    if not specs:
        return None
    txt = repo.text(specs[0]) or ""
    m = Manifest(ecosystem="ruby", path=specs[0])
    mm = re.search(r"\.name\s*=\s*['\"]([^'\"]+)['\"]", txt)
    m.name = mm.group(1) if mm else PurePosixPath(specs[0]).stem
    mm = re.search(r"\.licenses?\s*=\s*\[?\s*['\"]([^'\"]+)['\"]", txt)
    m.license = mm.group(1) if mm else None
    mm = re.search(r"\.summary\s*=\s*['\"]([^'\"]+)['\"]", txt)
    m.description = mm.group(1) if mm else None
    m.names.add(m.name)
    return m


def _load_pubspec(repo: Repo) -> Manifest | None:
    txt = repo.text("pubspec.yaml") if repo.exists("pubspec.yaml") else None
    if not txt:
        return None
    mm = re.search(r"^name:\s*['\"]?([\w-]+)", txt, re.M)
    m = Manifest(ecosystem="dart", path="pubspec.yaml", name=mm.group(1) if mm else None)
    mm = re.search(r"^description:\s*(.+)$", txt, re.M)
    m.description = mm.group(1).strip().strip("'\"") if mm else None
    m.private = bool(re.search(r"^publish_to:\s*['\"]?none", txt, re.M))
    if m.name:
        m.names.add(m.name)
    return m


def _load_mix(repo: Repo) -> Manifest | None:
    txt = repo.text("mix.exs") if repo.exists("mix.exs") else None
    if not txt:
        return None
    mm = re.search(r"app:\s*:(\w+)", txt)
    m = Manifest(ecosystem="elixir", path="mix.exs", name=mm.group(1) if mm else None)
    if m.name:
        m.names.add(m.name)
    return m
