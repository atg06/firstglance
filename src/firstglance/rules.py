"""The rule catalogue.

Every rule answers one question a first-time visitor (or a package registry)
implicitly asks. A rule returns:

* ``None``  - not applicable to this repository (excluded from the score)
* ``[]``    - passed
* findings  - failed; points are deducted per finding up to the rule's weight
"""
# Feature: OZ-004, OZ-005, OZ-006

from __future__ import annotations

import re
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from . import commands, licenses
from .markdown import Link, MarkdownDoc, github_slug, strip_inline_markup
from .repo import Repo

ERROR, WARNING, INFO = "error", "warning", "info"
SEVERITY_ORDER = {ERROR: 0, WARNING: 1, INFO: 2}

CATEGORIES = {
    "first-impression": ("First impression", 30),
    "accuracy": ("README accuracy", 25),
    "community": ("Community", 20),
    "hygiene": ("Project hygiene", 15),
    "metadata": ("Package metadata", 10),
    "discoverability": ("Discoverability (online)", 10),
    "custom": ("Custom rules", 10),
}


@dataclass
class Finding:
    rule: str
    severity: str
    message: str
    path: str | None = None
    line: int | None = None
    data: dict = field(default_factory=dict)


@dataclass
class Context:
    repo: Repo
    config: dict
    online: object | None = None  # online.OnlineData when --online

    @property
    def doc(self) -> MarkdownDoc | None:
        return self.repo.readme if self.repo.readme_is_markdown else None


@dataclass(frozen=True)
class Rule:
    id: str
    name: str
    category: str
    severity: str
    points: float
    title: str
    why: str
    fix: str
    check: Callable[[Context], list[Finding] | None]
    per_finding: float | None = None  # None: a single finding costs all points
    online: bool = False
    fixable: bool = False


RULES: list[Rule] = []


def rule(id, name, category, severity, points, title, why, fix, per_finding=None, online=False, fixable=False):
    def deco(fn):
        RULES.append(Rule(id, name, category, severity, points, title, why, fix, fn, per_finding, online, fixable))
        return fn
    return deco


def rules_by_id() -> dict[str, Rule]:
    return {r.id: r for r in RULES}


# --------------------------------------------------------------------------
# helpers

BADGE_HOSTS = (
    "img.shields.io", "shields.io", "badgen.net", "badge.fury.io", "travis-ci.org", "travis-ci.com", "circleci.com",
    "codecov.io", "coveralls.io", "app.codacy.com", "api.codacy.com", "pepy.tech", "static.pepy.tech", "snyk.io",
    "api.codeclimate.com", "codeclimate.com", "deepsource.io", "app.deepsource.com", "badges.gitter.im",
    "sonarcloud.io", "bestpractices.coreinfrastructure.org", "www.bestpractices.dev", "api.securityscorecards.dev",
    "api.scorecard.dev", "goreportcard.com", "deps.rs", "ci.appveyor.com", "dev.azure.com", "readthedocs.org",
    "github.com/sponsors", "www.herokucdn.com", "vercel.com", "deploy.workers.cloudflare.com", "badge.buildkite.com",
    "results.pre-commit.ci", "flat.badgen.net", "anaconda.org", "img.buymeacoffee.com", "ko-fi.com", "liberapay.com",
    "opencollective.com", "repology.org", "hits.seeyoufarm.com", "visitor-badge", "komarev.com", "trendshift.io",
    "api.producthunt.com", "discordapp.com/api/guilds", "codspeed.io", "mybinder.org", "colab.research.google.com",
    "gitpod.io", "open.vscode.dev", "replit.com/badge", "app.netlify.com", "bundlephobia.com", "packagephobia.com",
    "npm.im", "nodei.co", "cdn.jsdelivr.net/npm/@intergrav", "awesome.re", "cdn.rawgit.com/sindresorhus/awesome",
)
_VIDEO_EXT = (".gif", ".mp4", ".webm", ".mov", ".apng", ".webp", ".avif", ".m4v")
_DEMO_HOSTS = ("asciinema.org/a/", "youtube.com/watch", "youtu.be/", "vimeo.com/", "loom.com/share",
               "github.com/user-attachments/assets/", "user-images.githubusercontent.com",
               "private-user-images.githubusercontent.com", "streamable.com/")


def is_badge(link: Link) -> bool:
    t = link.target.lower()
    if any(h in t for h in BADGE_HOSTS):
        return True
    path = urllib.parse.urlsplit(t).path
    return (
        "badge" in path
        or path.endswith(("/badge.svg", "status.svg", "/build.svg"))
        or re.search(r"/actions/workflows/[^/]+/badge\.svg", t) is not None
        or ("?style=" in t and t.split("?")[0].endswith(".svg"))
    )


def is_logo(link: Link) -> bool:
    base = PurePosixPath(urllib.parse.urlsplit(link.target).path).name.lower()
    alt = link.text.lower()
    return bool(re.search(r"logo|icon|favicon|banner|wordmark|brand", base)) or alt.strip() in ("logo", "icon")


def _readme_dir(ctx) -> str:
    parent = PurePosixPath(ctx.repo.readme_path).parent.as_posix()
    return "" if parent == "." else parent


def is_remote(url: str) -> bool:
    return bool(re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", url)) or url.startswith("//")


def code_file_count(repo: Repo) -> int:
    exts = {".py", ".js", ".ts", ".tsx", ".jsx", ".mjs", ".cjs", ".go", ".rs", ".java", ".kt", ".kts", ".c", ".h",
            ".cpp", ".hpp", ".cc", ".cs", ".fs", ".rb", ".php", ".swift", ".m", ".scala", ".clj", ".ex", ".exs",
            ".erl", ".hs", ".lua", ".dart", ".zig", ".nim", ".r", ".jl", ".sh", ".ps1", ".vue", ".svelte", ".sol",
            ".gd", ".ml", ".elm", ".pl", ".groovy", ".tf", ".nix", ".v", ".sv", ".vhd", ".ipynb", ".lisp", ".el"}
    return sum(1 for f in repo.files if PurePosixPath(f).suffix.lower() in exts and not f.startswith(".github/"))


def visible_text(line: str) -> str:
    line = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", line)
    line = re.sub(r"!\[[^\]]*\]\[[^\]]*\]", " ", line)
    line = re.sub(r"<img\b[^<>]*>", " ", line, flags=re.I)
    return strip_inline_markup(line)


def suppressed(ctx: Context, rule_id: str) -> bool:
    doc = ctx.repo.readme
    if not doc:
        return False
    for body, _ in doc.comments:  # comments in code fences / inline code are never collected (OZ-006)
        m = re.match(r"firstglance-disable\b(.*)", body)
        if m and (not m.group(1).strip() or rule_id in re.split(r"[\s,]+", m.group(1))):
            return True
    return False


_INSTALL_HEAD = re.compile(r"install|setup|set up|getting started|get started|quick ?start|download|requirements|"
                           r"build(?:ing)? from source|deploy|usage|how to (?:use|run)|run(?:ning)?\b", re.I)
_USAGE_HEAD = re.compile(r"usage|example|how to|getting started|get started|quick ?start|tutorial|demo|guide|"
                         r"basic use|use it|commands|cli\b|api\b|running|configuration|walkthrough|features?", re.I)


def section_of(doc: MarkdownDoc, line: int) -> str:
    current = ""
    for h in doc.headings:
        if h.line <= line:
            current = h.text
        else:
            break
    return current


# --------------------------------------------------------------------------
# FIRST IMPRESSION


@rule("FG100", "readme-missing", "first-impression", ERROR, 40,
      "The repository has no README",
      "The README is the landing page. Without one, GitHub shows a bare file list and most visitors leave.",
      "Add a README.md with a one-line pitch, a screenshot, install and usage. `firstglance fix` writes a starter.",
      fixable=True)
def _readme_missing(ctx):
    if not ctx.repo.readme_path:
        return [Finding("FG100", ERROR, "No README found (looked in /, .github/ and docs/).")]
    if not ctx.repo.readme_is_markdown:
        return None  # rst/adoc/org: the Markdown-based first-impression rules do not apply
    if ctx.repo.text(ctx.repo.readme_path) is None:
        return [Finding("FG100", ERROR, "README could not be read as text.", ctx.repo.readme_path)]
    return []


def _md(ctx) -> MarkdownDoc | None:
    return ctx.doc


_SKIP_DOC_DIRS = {"node_modules", "vendor"}
MAX_ALL_DOCS = 2000
MAX_DOC_BYTES = 2_000_000


def _extra_doc_paths(repo) -> list[str]:
    readme = repo.readme_path
    out = []
    for f in repo.files:
        low = f.lower()
        if not low.endswith((".md", ".markdown")) or f == readme:
            continue
        parts = low.split("/")
        if _SKIP_DOC_DIRS & set(parts[:-1]) or low.startswith(".github/issue_template/"):
            continue
        if parts[-1].startswith("changelog"):
            continue
        out.append(f)
        if len(out) >= MAX_ALL_DOCS:
            break
    return out


_SITE_FILE_RE = re.compile(r"^(?:mkdocs\.ya?ml|docusaurus\.config\.[a-z]+|astro\.config\.[a-z]+|_config\.yml|book\.toml)$",
                           re.IGNORECASE)
_SITE_DIRS = (".vitepress", ".vuepress")


def docs_site(repo) -> bool:
    """True when the repository builds a documentation site (MkDocs, Docusaurus, VitePress, VuePress, Astro, Jekyll, mdBook).

    Such sites resolve links by site routes, not by repository paths, so the checks that only make
    sense on GitHub are relaxed for Markdown files other than the README.
    """
    cache = repo.__dict__
    if "_docs_site" not in cache:
        found = False
        for f in repo.files:
            parts = f.split("/")
            if _SITE_FILE_RE.match(parts[-1]) or any(d in parts[:-1] for d in _SITE_DIRS):
                found = True
                break
        cache["_docs_site"] = found
    return cache["_docs_site"]


def site_route(ctx, doc_path: str, target: str) -> bool:
    """In site mode, links in non-README docs that are site routes rather than repository paths."""
    if not docs_site(ctx.repo) or doc_path == ctx.repo.readme_path:
        return False
    path = urllib.parse.urlsplit(target).path
    if not path:
        return False  # "#fragment" inside the same document
    if path.startswith("/"):
        return True  # root-relative: relative to the site, not the repository
    if path.lower().endswith((".html", ".htm")):
        return True
    return "." not in path.rstrip("/").rsplit("/", 1)[-1]  # extensionless: a route such as ../guide/intro


def _doc_anchors(ctx, path: str, doc: MarkdownDoc) -> set[str]:
    """Anchors a link into this doc can use: heading slugs, HTML ids and, in site mode, custom {#id}s."""
    if docs_site(ctx.repo) and path != ctx.repo.readme_path:
        return doc.anchors | doc.custom_anchors
    return doc.anchors


def _docs(ctx) -> list[tuple[str, MarkdownDoc, str]]:
    """(path, parsed doc, directory links resolve against) for the README and, with all_docs, other Markdown files."""
    out: list[tuple[str, MarkdownDoc, str]] = []
    if ctx.doc is not None:
        out.append((ctx.repo.readme_path, ctx.doc, _readme_dir(ctx)))
    if ctx.config.get("all_docs"):
        cache = ctx.repo.__dict__.setdefault("_all_docs_cache", {})
        if "docs" not in cache:
            from .markdown import parse

            found = []
            for f in _extra_doc_paths(ctx.repo):
                if ctx.repo.size(f) > MAX_DOC_BYTES:
                    continue
                txt = ctx.repo.text(f)
                if txt is None:
                    continue
                parent = PurePosixPath(f).parent.as_posix()
                found.append((f, parse(txt), "" if parent == "." else parent))
            cache["docs"] = found
        out.extend(cache["docs"])
    return out


@rule("FG101", "no-title", "first-impression", WARNING, 5,
      "README does not open with a title",
      "A heading at the top tells visitors they are in the right place and names the project in search results.",
      "Start the README with `# Project name` (or an <h1> in a centered header).")
def _no_title(ctx):
    doc = _md(ctx)
    if doc is None:
        return None
    # Sponsor blocks and link definitions often come first; a title within the first
    # screens still reads as the title.
    if any(h.level == 1 and h.line <= 120 for h in doc.headings):
        return []
    names = _project_names(ctx)
    first = doc.headings[0] if doc.headings else None
    if first and first.line <= 120 and first.level <= 2 and _mentions(first.text, names):
        return []
    for link in doc.images:
        if link.line <= 60 and not is_badge(link) and (is_logo(link) or _mentions(link.text, names)
                                                         or _mentions(PurePosixPath(link.target).stem, names)):
            return []  # a logo/wordmark used as the title
    first_img = next((l for l in doc.images if not is_badge(l) and l.source != "source"), None)
    if first_img and first_img.line <= 60 and (first is None or first_img.line < first.line):
        return []  # an image header (wordmark) opens the README
    return [Finding("FG101", WARNING, "No title: no H1, no heading naming the project and no logo at the top.",
                    ctx.repo.readme_path, 1)]


def _norm_name(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _project_names(ctx) -> set[str]:
    names = {ctx.repo.root.name}
    for m in ctx.repo.manifests:
        for n in m.names:
            names.add(n.split("/")[-1])
    if ctx.repo.github_slug:
        names.add(ctx.repo.github_slug[1])
    return {_norm_name(n) for n in names if len(_norm_name(n)) >= 2}


def _mentions(text: str, names: set[str]) -> bool:
    t = _norm_name(text)
    return any(n in t for n in names)


def _title_line(doc: MarkdownDoc) -> int:
    """Line of the heading that acts as the title: the first H1, else the first heading."""
    h1 = next((h.line for h in doc.headings if h.level == 1 and h.line <= 40), None)
    if h1 is not None:
        return h1
    first = doc.headings[0].line if doc.headings and doc.headings[0].line <= 40 else 0
    return first


def _top_region_end(doc: MarkdownDoc) -> int:
    title = _title_line(doc)
    for h in doc.headings:
        if h.level <= 2 and h.line > title and h.line > 3:
            return max(min(h.line, 80), 20)
    return min(len(doc.lines), 80)


@rule("FG102", "no-pitch", "first-impression", WARNING, 10,
      "No one-sentence pitch near the top",
      "Visitors decide in seconds. If the first screen is only badges and a logo, they cannot tell what the project does.",
      "Put one plain sentence right under the title: what it is, who it is for, why it is different.")
def _no_pitch(ctx):
    doc = _md(ctx)
    if doc is None:
        return None
    end = _top_region_end(doc)
    heading_lines = {h.line: h for h in doc.headings}
    for idx in range(min(end, len(doc.prose_lines))):
        line_no = idx + 1
        raw = doc.prose_lines[idx]
        if line_no in heading_lines:
            h = heading_lines[line_no]
            if h.level >= 2 and len(h.text.split()) >= 3:
                return []  # a tagline heading such as <h2>Opinionated Code Formatter</h2>
            continue
        if re.match(r"^\s*\[[^\]]+\]:", raw):
            continue
        txt = visible_text(raw)
        txt = re.sub(r"^[>\-*+#|\s]+", "", txt)
        words = re.findall(r"[^\W\d_][\w'’-]*", txt)
        if len(words) >= 5 and len(txt) >= 25 and not re.fullmatch(r"[\s|·•\-]*", txt):
            return []
    return [Finding("FG102", WARNING, f"No descriptive sentence in the first {end} lines (only title, badges or images).",
                    ctx.repo.readme_path, 1)]


@rule("FG103", "no-visual", "first-impression", WARNING, 8,
      "No screenshot, GIF or demo",
      "Repositories that show the result (screenshot, terminal GIF, short video) earn far more trust than text alone.",
      "Add a screenshot or a short GIF/asciinema recording right after the pitch.")
def _no_visual(ctx):
    doc = _md(ctx)
    if doc is None:
        return None
    if code_file_count(ctx.repo) == 0:
        return None
    logo_only = False
    for link in doc.links:
        t = link.target.lower()
        if link.is_image and not is_badge(link):
            if is_logo(link):
                logo_only = True
                continue
            return []
        if any(h in t for h in _DEMO_HOSTS) or urllib.parse.urlsplit(t).path.endswith(_VIDEO_EXT):
            return []
    # For a library the code example is the demo.
    install_lines = {ic.command.line for ic in _install_cmds(ctx)}
    for b in doc.code_blocks:
        if b.body.strip() and b.lang and b.lang not in commands.SHELL_LANGS and b.lang not in ("json", "yaml", "yml", "toml", "ini", "xml"):
            return []
        if b.lang in commands.SHELL_LANGS and b.lang not in ("", "text", "txt", "plaintext"):
            body_lines = [b.line + 1 + i for i, l in enumerate(b.body.splitlines()) if l.strip()]
            if body_lines and not all(n in install_lines for n in body_lines):
                return []  # a CLI example with its output
    msg = "Only a logo - nothing shows the project in action." if logo_only else "No screenshot, GIF or demo video."
    return [Finding("FG103", WARNING, msg, ctx.repo.readme_path)]


def _install_cmds(ctx) -> list[commands.InstallCommand]:
    doc = _md(ctx)
    if doc is None:
        return []
    out = []
    for c in commands.iter_commands(doc):
        ic = commands.classify_install(c)
        if ic:
            out.append(ic)
    return out


def _first_install_line(ctx) -> int | None:
    doc = _md(ctx)
    lines = [h.line for h in doc.headings if re.search(r"install|getting started|get started|quick ?start|download", h.text, re.I)]
    lines += [ic.command.line for ic in _install_cmds(ctx)]
    return min(lines) if lines else None


@rule("FG104", "no-install", "first-impression", WARNING, 10,
      "README never says how to install or run the project",
      "If a visitor cannot get it running in a minute, the star rarely follows.",
      "Add an 'Install' (or 'Getting started') section with copy-pasteable commands.")
def _no_install(ctx):
    doc = _md(ctx)
    if doc is None or code_file_count(ctx.repo) == 0:
        return None
    if _first_install_line(ctx) is not None:
        return []
    if any(_INSTALL_HEAD.search(h.text) for h in doc.headings):
        return []
    if any(b.lang in commands.SHELL_LANGS and b.body.strip() for b in doc.code_blocks):
        return []
    if re.search(r"\b(download|releases? page|install(?:ation|er|ing)?|run (?:it|the))\b", "\n".join(doc.prose_lines), re.I):
        return []
    return [Finding("FG104", WARNING, "No install/getting-started section or install command.", ctx.repo.readme_path)]


@rule("FG105", "no-usage", "first-impression", WARNING, 8,
      "README shows no usage example",
      "An example is the fastest proof of value; without one visitors must guess the API or CLI.",
      "Add a 'Usage' section with the smallest example that does something useful, plus its output.")
def _no_usage(ctx):
    doc = _md(ctx)
    if doc is None or code_file_count(ctx.repo) == 0:
        return None
    if any(_USAGE_HEAD.search(h.text) for h in doc.headings):
        return []
    install_lines = {ic.command.line for ic in _install_cmds(ctx)}
    for b in doc.code_blocks:
        body_lines = range(b.line + 1, b.line + 1 + len(b.body.splitlines()))
        if b.body.strip() and not all(n in install_lines or not doc.lines[n - 1].strip() for n in body_lines if n - 1 < len(doc.lines)):
            return []
    if any(link.is_image and not is_badge(link) and not is_logo(link) for link in doc.links):
        return []  # a screenshot is usage evidence for apps
    return [Finding("FG105", WARNING, "No usage/example section and no example code.", ctx.repo.readme_path)]


@rule("FG106", "install-buried", "first-impression", INFO, 3,
      "Install instructions are buried deep in the README",
      "Most readers never scroll that far; the path to 'it works' should be on the first screens.",
      "Move the install/quick-start section above long explanations, or add a 'Quick start' near the top.")
def _install_buried(ctx):
    doc = _md(ctx)
    if doc is None:
        return None
    first = _first_install_line(ctx)
    if first is None:
        return None
    if first > 150:
        return [Finding("FG106", INFO, f"First install instruction is on line {first}.", ctx.repo.readme_path, first)]
    return []


@rule("FG107", "thin-readme", "first-impression", WARNING, 6,
      "README is too thin to explain the project",
      "A few lines of text rarely answer 'what is this, why should I care, how do I start'.",
      "Expand it: pitch, features, install, usage, license. Aim for at least a screenful.")
def _thin(ctx):
    doc = _md(ctx)
    if doc is None:
        return None
    chars = sum(len(visible_text(l)) for l in doc.prose_lines)
    chars += sum(len(b.body) for b in doc.code_blocks) // 2
    if chars < 350:
        return [Finding("FG107", WARNING, f"Only ~{chars} characters of readable content.", ctx.repo.readme_path)]
    return []


@rule("FG108", "code-no-language", "first-impression", INFO, 2,
      "Code blocks without a language",
      "Without a language tag GitHub cannot syntax-highlight, and examples look like a wall of grey text.",
      "Add the language after the fence: ```bash, ```python, ```ts ...", per_finding=1)
def _code_lang(ctx):
    doc = _md(ctx)
    if doc is None or not doc.code_blocks:
        return None
    missing = [b for b in doc.code_blocks if b.fenced and not b.lang and b.body.strip()]
    if not missing:
        return []
    return [Finding("FG108", INFO, f"{len(missing)} fenced code block(s) have no language tag.", ctx.repo.readme_path,
                    missing[0].line, {"lines": [b.line for b in missing]})]


@rule("FG109", "image-no-alt", "first-impression", INFO, 2,
      "Images without alt text",
      "Alt text is read by screen readers and shown when an image fails to load.",
      "Describe each image, e.g. `![Dashboard showing ...](docs/screenshot.png)`", per_finding=1)
def _alt(ctx):
    doc = _md(ctx)
    if doc is None:
        return None
    imgs = [l for l in doc.images if not is_badge(l)]
    if not imgs:
        return None
    bad = [l for l in imgs if not l.text.strip() and l.source != "source"]  # <source> cannot carry alt
    return [Finding("FG109", INFO, f"Image has no alt text: {l.target[:80]}", ctx.repo.readme_path, l.line) for l in bad[:5]]


@rule("FG110", "heading-skip", "first-impression", INFO, 2,
      "Heading levels jump (e.g. # then ###)",
      "Skipped levels break the outline GitHub shows in its table-of-contents menu.",
      "Use consecutive levels: #, ##, ###.", per_finding=1)
def _heading_skip(ctx):
    doc = _md(ctx)
    if doc is None or len(doc.headings) < 2:
        return None
    out = []
    prev = doc.headings[0].level
    for h in doc.headings[1:]:
        if h.level > prev + 1:
            out.append(Finding("FG110", INFO, f"Heading '{h.text[:50]}' jumps from h{prev} to h{h.level}.",
                               ctx.repo.readme_path, h.line))
        prev = h.level
    return out[:3]


@rule("FG111", "badge-wall", "first-impression", INFO, 2,
      "Too many badges",
      "A wall of badges pushes the pitch below the fold and dilutes the signal of the important ones.",
      "Keep the 3-6 badges that matter (CI, version, license, downloads).")
def _badges(ctx):
    doc = _md(ctx)
    if doc is None:
        return None
    n = len({l.target for l in doc.images if is_badge(l)})
    if n > 14:
        return [Finding("FG111", INFO, f"{n} badges.", ctx.repo.readme_path)]
    return []


# --------------------------------------------------------------------------
# README ACCURACY


def _resolve_local(ctx, target: str, base_dir: str) -> tuple[str | None, str]:
    """Return (repo-relative path or None if it escapes/should be skipped, fragment)."""
    parts = urllib.parse.urlsplit(target)
    path = urllib.parse.unquote(parts.path)
    frag = urllib.parse.unquote(parts.fragment)
    if not path:
        return "", frag
    if path.startswith("/"):
        stripped = path.lstrip("/")
        prefix = ctx.repo.git_prefix
        if prefix:
            # GitHub resolves "/x" from the git root; the scan root is a subdirectory of it.
            if not stripped.startswith(prefix):
                return None, frag
            stripped = stripped[len(prefix):]
        joined = PurePosixPath(stripped)
    else:
        joined = PurePosixPath(base_dir) / path
    norm: list[str] = []
    for p in joined.parts:
        if p in ("", "."):
            continue
        if p == "..":
            if not norm:
                return None, frag  # escapes repo: GitHub web route like ../../issues
            norm.pop()
        else:
            norm.append(p)
    return "/".join(norm), frag


_GH_ROUTES = ("blob", "tree", "raw", "wiki", "issues", "pulls", "pull", "actions", "releases", "discussions",
              "security", "projects", "graphs", "network", "compare", "commits", "tags", "branches", "settings",
              "milestones", "labels", "stargazers", "watchers", "forks", "fork", "packages", "sponsors")


@rule("FG201", "broken-relative-link", "accuracy", ERROR, 12,
      "Links or images point to files that do not exist",
      "Broken links and missing images are the fastest way to look abandoned.",
      "Fix the path or restore the file. Paths are relative to the README.", per_finding=4)
def _broken_links(ctx):
    docs = _docs(ctx)
    if not docs:
        return None
    out = []
    for path, doc, base in docs:
        seen = set()
        for link in doc.links:
            t = link.target.strip()
            if not t or t.startswith("#") or is_remote(t) or t.startswith(("{{", "$", "<", "%")):
                continue
            if site_route(ctx, path, t):
                continue
            rel, _ = _resolve_local(ctx, t, base)
            if rel is None or rel == "" or rel.split("/")[0] in _GH_ROUTES \
                    and rel.split("/")[0] not in ctx.repo.dir_set:
                continue
            if ctx.repo.exists(rel):
                continue
            if ctx.repo.case_insensitive_match(rel):
                continue  # reported by FG202
            key = (rel, link.line)
            if key in seen:
                continue
            seen.add(key)
            kind = "Image" if link.is_image else "Link"
            out.append(Finding("FG201", ERROR, f"{kind} target does not exist: {t}", path, link.line,
                               {"target": t}))
    return out


@rule("FG202", "link-case-mismatch", "accuracy", ERROR, 6,
      "Link works on Windows/macOS but breaks on GitHub (wrong letter case)",
      "GitHub paths are case-sensitive. 'Docs/Guide.md' is not 'docs/guide.md' - it 404s for every visitor.",
      "Match the exact case of the file or directory name.", per_finding=3)
def _case(ctx):
    docs = _docs(ctx)
    if not docs:
        return None
    out = []
    for path, doc, base in docs:
        for link in doc.links:
            t = link.target.strip()
            if not t or t.startswith("#") or is_remote(t):
                continue
            rel, _ = _resolve_local(ctx, t, base)
            if not rel or ctx.repo.exists(rel):
                continue
            real = ctx.repo.case_insensitive_match(rel)
            if real:
                out.append(Finding("FG202", ERROR, f"'{rel}' is really '{real}' (case differs).", path,
                                   link.line, {"target": t, "actual": real}))
    return out


def _md_anchors(ctx, rel: str) -> set[str] | None:
    if not rel.lower().endswith((".md", ".markdown")):
        return None
    from .markdown import parse

    txt = ctx.repo.text(rel)
    if txt is None:
        return None
    return _doc_anchors(ctx, rel, parse(txt))


@rule("FG203", "broken-anchor", "accuracy", WARNING, 6,
      "Links to headings that do not exist",
      "Table-of-contents and 'see section X' links silently stop working when headings are renamed.",
      "Update the #fragment to match the heading's GitHub anchor (lowercase, spaces become '-').", per_finding=2)
def _anchors(ctx):
    docs = _docs(ctx)
    if not docs:
        return None
    out = []
    for path, doc, base in docs:
        own = _doc_anchors(ctx, path, doc)
        for link in doc.links:
            t = link.target.strip()
            if "#" not in t or is_remote(t) or link.is_image:
                continue
            if site_route(ctx, path, t):
                continue
            rel, frag = _resolve_local(ctx, t, base)
            if not frag or frag.lower() in ("top", "readme") or re.match(r"^L\d+(?:C\d+)?(?:-L\d+(?:C\d+)?)?$", frag):
                continue
            frag_norm = frag[len("user-content-"):] if frag.startswith("user-content-") else frag
            anchors = own if rel == "" else (_md_anchors(ctx, rel) if rel and ctx.repo.exists(rel) else None)
            if anchors is None:
                continue
            if frag_norm in anchors or frag_norm.lower() in anchors or github_slug(frag_norm) in anchors:
                continue
            out.append(Finding("FG203", WARNING, f"Anchor '#{frag}' not found{' in ' + rel if rel else ''}.",
                               path, link.line, {"target": t}))
    return out


@rule("FG204", "install-name-mismatch", "accuracy", ERROR, 10,
      "Install command installs a different package than this project",
      "If `pip install foo` installs something else (or nothing), the very first command a visitor runs fails.",
      "Use the published name from your manifest, e.g. the [project].name in pyproject.toml or name in package.json.")
def _install_name(ctx):
    doc = _md(ctx)
    if doc is None:
        return None
    cmds = _install_cmds(ctx)
    out = []
    applicable = False
    for man in ctx.repo.manifests:
        if man.private or not man.names or man.ecosystem not in ("python", "node", "rust", "go", "php", "ruby", "dart"):
            continue
        # Inline code in prose ("unlike `pip install black`, ...") is not an instruction.
        eco_cmds = [c for c in cmds if c.ecosystem == man.ecosystem and c.command.in_code_block]
        if not eco_cmds:
            continue
        applicable = True
        if any(c.local for c in eco_cmds):
            continue
        if any(commands.names_match(man.ecosystem, p, man.names) for c in eco_cmds for p in c.packages):
            continue
        title = doc.headings[0].text if doc.headings else ""
        in_section = [c for c in eco_cmds
                      if re.search(r"install|getting started|get started|quick ?start|setup|usage|download",
                                   section_of(doc, c.command.line), re.I)
                      or section_of(doc, c.command.line) in ("", title)]
        # Only commands that present themselves as "how to install this project" count:
        # a dev-dependency added in some other section is not a claim about the package name.
        dev_flags = {"--dev", "-D", "--save-dev", "-d", "--group", "--dev-dependency"}
        # ... and only names that look like an attempt to name this project (csv-tidy vs csvtidy,
        # a typo, a renamed package). Prerequisites such as `pip install torch` are someone else's.
        candidates = [c for c in in_section if c.packages and not c.command.after_cd
                      and not dev_flags & set(c.command.argv)
                      and any(commands.looks_like(p, man.names) for p in c.packages)]
        if not candidates:
            continue
        c = candidates[0]
        shown = ", ".join(sorted(man.names)[:3])
        out.append(Finding("FG204", ERROR,
                           f"`{c.command.raw[:80]}` - but {man.path} publishes '{shown}'.",
                           ctx.repo.readme_path, c.command.line,
                           {"command": c.command.raw, "expected": sorted(man.names)}))
    return out if applicable else None


@rule("FG205", "license-mismatch", "accuracy", ERROR, 8,
      "LICENSE file and package manifest disagree",
      "Users and legal reviewers see one license on GitHub and another on the registry - neither can be trusted.",
      "Make the manifest's license field match the LICENSE file (use an SPDX id like MIT or Apache-2.0).")
def _license_mismatch(ctx):
    detected = {}
    for f in ctx.repo.find(*licenses.LICENSE_FILE_PATTERNS):
        txt = ctx.repo.text(f)
        if txt:
            spdx = licenses.identify(txt)
            if spdx:
                detected[f] = spdx
    if not detected:
        return None
    file_ids = set(detected.values())
    out = []
    applicable = False
    for man in ctx.repo.manifests:
        declared = licenses.parse_expression(man.license) if man.license else set()
        declared |= licenses.from_classifiers(man.classifiers)
        declared = {d for d in declared if d and not d.lower().startswith(("see ", "licenseref", "proprietary", "unlicensed"))
                    and "file" not in d.lower()}
        if not declared:
            continue
        applicable = True
        if any(licenses.compatible(d, f) for d in declared for f in file_ids):
            continue
        out.append(Finding("FG205", ERROR,
                           f"{man.path} says {', '.join(sorted(declared))} but "
                           f"{', '.join(f'{k} is {v}' for k, v in detected.items())}.",
                           man.path, None, {"declared": sorted(declared), "files": detected}))
    return out if applicable else None


def _make_targets(text: str) -> set[str] | None:
    if re.search(r"^\s*-?include\b", text, re.M) or re.search(r"^%\s*:", text, re.M):
        return None
    targets = set()
    for m in re.finditer(r"^([A-Za-z0-9_./%-][A-Za-z0-9_./%\s-]*?)\s*::?(?!=)", text, re.M):
        for t in m.group(1).split():
            targets.add(t)
    if re.search(r"\$\(", " ".join(targets)):
        return None
    return targets


def _just_recipes(text: str) -> set[str] | None:
    if re.search(r"^\s*(?:import|mod)\b", text, re.M):
        return None
    recipes = set()
    param = r"""[+*$]?[A-Za-z_][A-Za-z0-9_-]*(?:=(?:"[^"\n]*"|'[^'\n]*'|`[^`\n]*`|[^\s:]+))?"""
    for m in re.finditer(rf"^@?([A-Za-z_][A-Za-z0-9_-]*)(?:[ \t]+{param})*[ \t]*:(?!=)", text, re.M):
        recipes.add(m.group(1))
    for m in re.finditer(r"^alias\s+([A-Za-z0-9_-]+)\s*:=", text, re.M):
        recipes.add(m.group(1))
    return recipes


@rule("FG206", "unknown-script", "accuracy", WARNING, 6,
      "README runs scripts or targets that do not exist",
      "`npm run dev` or `make test` failing on the first try is a classic 'this project is broken' moment.",
      "Rename the command in the README or add the missing script/target.", per_finding=2)
def _scripts(ctx):
    doc = _md(ctx)
    if doc is None:
        return None
    node = ctx.repo.manifest("node")
    scripts = set(node.scripts) if node else None
    makefile = next((f for f in ("Makefile", "makefile", "GNUmakefile") if ctx.repo.exists(f)), None)
    make_targets = _make_targets(ctx.repo.text(makefile) or "") if makefile else None
    justfile = next((f for f in ("justfile", "Justfile", ".justfile") if ctx.repo.exists(f)), None)
    just = _just_recipes(ctx.repo.text(justfile) or "") if justfile else None
    if scripts is None and make_targets is None and just is None:
        return None
    out = []
    for c in commands.iter_commands(doc):
        if c.after_cd:
            continue
        a = list(c.argv)
        prog = a[0].lower()
        missing = None
        if scripts is not None and prog in ("npm", "pnpm", "yarn", "bun") and len(a) >= 3 and a[1] == "run":
            name = a[2]
            if not name.startswith("-") and name not in scripts and not any(x in a for x in ("-w", "--workspace", "--filter", "-F", "-r", "--recursive", "--workspaces")):
                missing = f"script '{name}' is not in package.json"
        elif scripts is not None and prog == "npm" and len(a) >= 2 and a[1] in ("test", "t") and "test" not in scripts:
            missing = "package.json has no 'test' script"
        elif make_targets is not None and prog == "make" and len(a) >= 2:
            if "-C" in a or "-f" in a or any(x.startswith(("-C", "--directory", "-f", "--file")) for x in a[1:]):
                continue
            for t in a[1:]:
                if t.startswith("-") or "=" in t:
                    continue
                if t not in make_targets:
                    missing = f"Makefile has no target '{t}'"
                break
        elif just is not None and prog == "just" and len(a) >= 2:
            t = a[1]
            if not t.startswith("-") and t not in just:
                missing = f"justfile has no recipe '{t}'"
        if missing:
            out.append(Finding("FG206", WARNING, f"`{c.raw[:60]}` - {missing}.", ctx.repo.readme_path, c.line))
    return out[:6]


@rule("FG207", "relative-image-on-registry", "accuracy", INFO, 3,
      "Relative images will break on PyPI / npm / crates.io",
      "Registries render your README outside the repo, so relative image paths show as broken icons there.",
      "Use absolute URLs (https://raw.githubusercontent.com/<owner>/<repo>/<branch>/path.png) for images.")
def _registry_images(ctx):
    doc = _md(ctx)
    if doc is None:
        return None
    # npm and crates.io rewrite relative URLs using the repository field; PyPI never does.
    publishing = [m for m in ctx.repo.manifests if m.publishes_readme and not m.private
                  and (m.ecosystem == "python" or (m.ecosystem in ("node", "rust") and not m.repository))
                  and (not m.readme or m.readme.removeprefix("./") == ctx.repo.readme_path)]
    if not publishing:
        return None
    rel_imgs = [l for l in doc.images if not is_remote(l.target) and not l.target.startswith(("#", "data:"))]
    if not rel_imgs:
        return []
    return [Finding("FG207", INFO, f"{len(rel_imgs)} relative image(s); {publishing[0].path} publishes this README.",
                    ctx.repo.readme_path, rel_imgs[0].line)]


_TEMPLATE_PHRASES = [
    ("todo: add a usage example", "firstglance starter README"),
    ("firstglance starter readme", "firstglance starter README"),
    ("one paragraph of project description goes here", "PurpleBooth README template"),
    ("a short description of your project", "README template"),
    ("what things you need to install the software", "PurpleBooth README template"),
    ("explain how to run the automated tests", "PurpleBooth README template"),
    ("this project was bootstrapped with [create react app]", "create-react-app default README"),
    ("this project was bootstrapped with create react app", "create-react-app default README"),
    ("getting started with create react app", "create-react-app default README"),
    ("bootstrapped with `create-next-app`", "create-next-app default README"),
    ("bootstrapped with create-next-app", "create-next-app default README"),
    ("this template provides a minimal setup to get react working in vite", "Vite template README"),
    ("this template should help get you started developing with vue 3 in vite", "Vite template README"),
    ("welcome to your new gem!", "bundle gem template README"),
    ("lorem ipsum", "placeholder text"),
    ("todo: write a description", "placeholder text"),
    ("todo: add description", "placeholder text"),
]
_PLACEHOLDER_URL = re.compile(
    r"github\.com/(?:your[-_]?(?:user(?:name)?|name|org(?:anization)?|account|handle|github[-_]?\w*)|<[^>/]+>|"
    r"\{[^}/]+\}|username|user|owner|my[-_]?(?:user(?:name)?|org))/", re.I)
_PLACEHOLDER_TITLES = {"project title", "project name", "your project name", "project-name", "my project",
                       "my awesome project", "title", "readme", "untitled", "repo name", "repository name"}


@rule("FG208", "placeholder-text", "accuracy", WARNING, 8,
      "Template or placeholder text left in the README",
      "Unedited template text tells visitors nobody has looked at this repository since it was generated.",
      "Replace the template sections with real content about this project.", per_finding=4)
def _placeholders(ctx):
    doc = _md(ctx)
    if doc is None:
        return None
    out = []
    low_lines = [l.lower() for l in doc.prose_lines]
    for phrase, kind in _TEMPLATE_PHRASES:
        for i, l in enumerate(low_lines):
            if phrase in re.sub(r"\s+", " ", l):
                out.append(Finding("FG208", WARNING, f"Looks like {kind}: “{phrase[:50]}…”", ctx.repo.readme_path, i + 1))
                break
    for l in doc.links:
        if _PLACEHOLDER_URL.search(l.target):
            out.append(Finding("FG208", WARNING, f"Placeholder URL: {l.target[:80]}", ctx.repo.readme_path, l.line))
            break
    for i, l in enumerate(doc.prose_lines):
        if re.search(r"\{\{\s*(?:cookiecutter\.|project[_ ]?name|copier\.|_copier)", l):
            out.append(Finding("FG208", WARNING, "Unrendered template variable ({{ ... }}).", ctx.repo.readme_path, i + 1))
            break
    h1 = next((h for h in doc.headings if h.level == 1), None)
    if h1 and h1.text.strip().lower().strip(".:!") in _PLACEHOLDER_TITLES:
        out.append(Finding("FG208", WARNING, f"Title is a placeholder: '{h1.text}'.", ctx.repo.readme_path, h1.line))
    return out


# --------------------------------------------------------------------------
# COMMUNITY

_COMMUNITY_DIRS = ("", ".github", "docs")


@rule("FG301", "no-license", "community", ERROR, 30,
      "No LICENSE file",
      "Without a license nobody may legally use, copy or contribute to the code - it is not open source.",
      "Add a LICENSE file. `firstglance fix --license MIT` writes one; choosealicense.com helps you pick.",
      fixable=True)
def _no_license(ctx):
    if ctx.repo.find(*licenses.LICENSE_FILE_PATTERNS):
        return []
    if any(m.license for m in ctx.repo.manifests) and ctx.repo.find(*licenses.LICENSE_FILE_PATTERNS, dirs=_COMMUNITY_DIRS):
        return []
    return [Finding("FG301", ERROR, "No LICENSE / COPYING file in the repository root.")]


@rule("FG302", "no-contributing", "community", WARNING, 12,
      "No contributing guide",
      "Would-be contributors need to know how to build, test and send a change. GitHub links CONTRIBUTING.md on every new issue and PR.",
      "Add CONTRIBUTING.md (setup, tests, style, how to propose changes).", fixable=True)
def _contrib(ctx):
    if ctx.repo.find("contributing", "contributing.*", dirs=_COMMUNITY_DIRS) or _org_default(ctx, "contributing"):
        return []
    doc = ctx.repo.readme
    if doc and any(re.search(r"contribut", h.text, re.I) for h in doc.headings):
        return []
    return [Finding("FG302", WARNING, "No CONTRIBUTING file and no 'Contributing' section in the README.")]


@rule("FG303", "no-code-of-conduct", "community", INFO, 5,
      "No code of conduct",
      "A code of conduct signals a welcoming, moderated community and completes GitHub's community profile.",
      "Add CODE_OF_CONDUCT.md (most projects adopt the Contributor Covenant).", fixable=True)
def _coc(ctx):
    if ctx.repo.find("code_of_conduct*", "code-of-conduct*", "conduct.md", dirs=_COMMUNITY_DIRS) or \
            _org_default(ctx, "code_of_conduct"):
        return []
    return [Finding("FG303", INFO, "No CODE_OF_CONDUCT file.")]


@rule("FG304", "no-security-policy", "community", WARNING, 8,
      "No security policy",
      "People who find a vulnerability need a private way to report it instead of a public issue.",
      "Add SECURITY.md explaining how to report privately (e.g. GitHub private vulnerability reporting).", fixable=True)
def _security(ctx):
    if ctx.repo.find("security", "security.*", dirs=_COMMUNITY_DIRS) or _org_default(ctx, "security"):
        return []
    doc = ctx.repo.readme
    if doc and any(re.search(r"security (issue|vulnerabilit|polic|report|disclosure)|reporting (a )?vulnerabilit|^security$",
                             h.text.strip(), re.I) for h in doc.headings):
        return []
    return [Finding("FG304", WARNING, "No SECURITY.md (and no 'Security' section in the README).")]


def _org_default(ctx, stem: str) -> bool:
    """With --online: the owner's .github repository provides a default community file."""
    files = getattr(ctx.online, "org_defaults", None) or set()
    return any(PurePosixPath(f).parent.as_posix() in (".", ".github", "docs")
               and PurePosixPath(f).stem.lower().replace("-", "_") == stem for f in files)


@rule("FG305", "no-issue-templates", "community", INFO, 6,
      "No issue templates",
      "Templates turn vague 'it doesn't work' issues into reports you can act on.",
      "Add .github/ISSUE_TEMPLATE/ with bug_report and feature_request forms.", fixable=True)
def _issue_tpl(ctx):
    if any(f.lower().startswith(".github/issue_template") for f in ctx.repo.files) or \
            ctx.repo.find("issue_template*", dirs=_COMMUNITY_DIRS):
        return []
    return [Finding("FG305", INFO, "No .github/ISSUE_TEMPLATE/.")]


@rule("FG306", "no-pr-template", "community", INFO, 4,
      "No pull request template",
      "A PR template reminds contributors to describe the change and run the tests.",
      "Add .github/pull_request_template.md.", fixable=True)
def _pr_tpl(ctx):
    if ctx.repo.find("pull_request_template*", dirs=_COMMUNITY_DIRS) or \
            any(f.lower().startswith(".github/pull_request_template/") for f in ctx.repo.files):
        return []
    return [Finding("FG306", INFO, "No pull request template.")]


# --------------------------------------------------------------------------
# HYGIENE


@rule("FG401", "no-gitignore", "hygiene", WARNING, 8,
      "No .gitignore",
      "Without one, build output, virtualenvs and editor junk end up in commits.",
      "Add a .gitignore for your stack (`firstglance fix` writes one).", fixable=True)
def _gitignore(ctx):
    if code_file_count(ctx.repo) == 0:
        return None
    if any(f == ".gitignore" or f.endswith("/.gitignore") for f in ctx.repo.files):
        return []
    return [Finding("FG401", WARNING, "No .gitignore.")]


_CI_PATHS = (".gitlab-ci.yml", ".travis.yml", "azure-pipelines.yml", "Jenkinsfile", "bitbucket-pipelines.yml",
             ".drone.yml", ".woodpecker.yml", "appveyor.yml", ".appveyor.yml", ".cirrus.yml", "codemagic.yaml",
             ".semaphore/semaphore.yml", ".circleci/config.yml", "cloudbuild.yaml", "buildkite.yml", ".buildkite/pipeline.yml")


@rule("FG402", "no-ci", "hygiene", WARNING, 12,
      "No continuous integration",
      "CI proves the project builds and tests pass on every change - and powers the build badge visitors look for.",
      "Add a workflow in .github/workflows/ that installs and runs the tests (`firstglance fix` writes one).",
      fixable=True)
def _ci(ctx):
    if code_file_count(ctx.repo) == 0:
        return None
    if any(f.startswith((".github/workflows/", ".woodpecker/", ".forgejo/workflows/", ".gitea/workflows/"))
           and f.endswith((".yml", ".yaml")) for f in ctx.repo.files):
        return []
    if any(ctx.repo.exists(p) for p in _CI_PATHS):
        return []
    return [Finding("FG402", WARNING, "No CI configuration found.")]


_TEST_FILE = re.compile(
    r"(^|/)(test_[^/]+\.py|[^/]+_test\.(?:py|go|rb|exs|dart|cpp|cc|c)|[^/]+\.(?:test|spec)\.[cm]?[jt]sx?|"
    r"[^/]+(?:Test|Tests|Spec)\.(?:java|kt|swift|cs|scala|php)|[^/]+_spec\.rb|conftest\.py|[^/]+\.bats|"
    r"tests?\.(?:[cm]?[jt]sx?|py|go|rb|sh)|[^/]+\.test-d\.tsx?)$")
_TEST_DIR = re.compile(r"(^|/)(tests?|__tests__|spec|specs|testing|test-suite|e2e|integration[-_]tests?)/")


@rule("FG403", "no-tests", "hygiene", WARNING, 12,
      "No tests found",
      "Tests are how users (and contributors) know a change did not break things. Many people check for them before adopting a project.",
      "Add a tests/ directory with at least a smoke test, and run it in CI.")
def _tests(ctx):
    if code_file_count(ctx.repo) == 0:
        return None
    for f in ctx.repo.files:
        if _TEST_DIR.search(f) or _TEST_FILE.search(f):
            return []
    rs = [f for f in ctx.repo.files if f.endswith(".rs")][:400]
    for f in rs:
        if "#[test]" in (ctx.repo.text(f) or "") or "#[cfg(test)]" in (ctx.repo.text(f) or ""):
            return []
    return [Finding("FG403", WARNING, "No test files or test directory.")]


@rule("FG404", "no-changelog", "hygiene", INFO, 4,
      "No changelog",
      "Users upgrading want to know what changed and whether it breaks them.",
      "Add CHANGELOG.md (keepachangelog.com format) or publish notes with each GitHub release.", fixable=True)
def _changelog(ctx):
    if code_file_count(ctx.repo) == 0:
        return None
    if ctx.repo.find("changelog*", "changes*", "history*", "news*", "releases*", "release-notes*", "release_notes*",
                     dirs=("", "docs", ".github")):
        return []
    if any(re.search(r"(^|/)(changelog|changes|history|news|release[-_]?notes)(\.[a-z]+)?$|(^|/)changelog/|\.changeset/",
                     f, re.I) for f in ctx.repo.files[:50000]):
        return []  # per-package changelogs in a monorepo, docs/release-notes.md, changesets ...
    return [Finding("FG404", INFO, "No CHANGELOG / HISTORY / NEWS file.")]


_JUNK = [
    (re.compile(r"(^|/)\.DS_Store$"), ".DS_Store"),
    (re.compile(r"(^|/)Thumbs\.db$"), "Thumbs.db"),
    (re.compile(r"(^|/)desktop\.ini$", re.I), "desktop.ini"),
    (re.compile(r"(^|/)__pycache__/"), "__pycache__/"),
    (re.compile(r"\.py[co]$"), "*.pyc"),
    (re.compile(r"(^|/)node_modules/"), "node_modules/"),
    (re.compile(r"(^|/)\.env$"), ".env (may contain secrets)"),
    (re.compile(r"(^|/)\.env\.(local|production|prod|development|dev)$"), ".env.* (may contain secrets)"),
    (re.compile(r"(^|/)npm-debug\.log"), "npm-debug.log"),
    (re.compile(r"(^|/)yarn-error\.log$"), "yarn-error.log"),
    (re.compile(r"\.sw[op]$"), "vim swap file"),
    (re.compile(r"(^|/)\.idea/workspace\.xml$"), ".idea/workspace.xml"),
    (re.compile(r"(^|/)\.venv/|(^|/)venv/(bin|Scripts|Lib|lib)/"), "virtualenv"),
    (re.compile(r"(^|/)[^/]+\.egg-info/"), "*.egg-info/"),
    (re.compile(r"(^|/)\.pytest_cache/"), ".pytest_cache/"),
    (re.compile(r"(^|/)\.coverage$"), ".coverage"),
]


_FIXTURE_DIR = re.compile(r"(^|/)(tests?|__tests__|specs?|fixtures?|__fixtures__|examples?|samples?|templates?|"
                          r"testdata|test-data|demos?|playgrounds?|e2e|integration)/", re.I)


@rule("FG405", "committed-junk", "hygiene", WARNING, 8,
      "Generated or private files are committed",
      "OS files, caches and dependency folders bloat the repo and look careless; a committed .env may leak secrets.",
      "`git rm -r --cached <path>` and add the pattern to .gitignore.", per_finding=3)
def _junk(ctx):
    tracked = ctx.repo.tracked_files
    if tracked is None:
        return None
    hits: dict[str, list[str]] = {}
    for f in tracked:
        for rx, label in _JUNK:
            if label not in (".DS_Store", "Thumbs.db", "desktop.ini", "vim swap file") and _FIXTURE_DIR.search(f):
                continue  # env files, node_modules, caches inside tests/fixtures/examples are intentional
            if rx.search(f):
                hits.setdefault(label, []).append(f)
                break
    return [Finding("FG405", WARNING, f"{label}: {len(files)} file(s), e.g. {files[0]}", files[0], None,
                    {"files": files[:20]}) for label, files in hits.items()]


@rule("FG406", "large-files", "hygiene", INFO, 4,
      "Very large files committed to git",
      "Big binaries make every clone slow forever, even after they are deleted.",
      "Move them to Git LFS or release assets.", per_finding=2)
def _large(ctx):
    tracked = ctx.repo.tracked_files
    if tracked is None:
        return None
    lfs = ctx.repo.text(".gitattributes") or ""
    lfs_patterns = [l.split()[0] for l in lfs.splitlines() if "filter=lfs" in l and l.split()]
    import fnmatch

    out = []
    for f in tracked:
        size = ctx.repo.size(f)
        if size > 10 * 1024 * 1024 and not any(fnmatch.fnmatch(f, p) or fnmatch.fnmatch(PurePosixPath(f).name, p) for p in lfs_patterns):
            out.append(Finding("FG406", INFO, f"{f} is {size / 1048576:.1f} MB.", f))
    return out[:5]


# --------------------------------------------------------------------------
# PACKAGE METADATA


def _publishable(ctx):
    return [m for m in ctx.repo.manifests if not m.private and m.name
            and m.ecosystem in ("python", "node", "rust", "php", "ruby", "dart")]


@rule("FG501", "manifest-no-description", "metadata", WARNING, 10,
      "Package has no description",
      "The description is what registries and search results show under the package name.",
      "Add a one-line description to the manifest.")
def _m_desc(ctx):
    ms = _publishable(ctx)
    if not ms:
        return None
    return [Finding("FG501", WARNING, f"{m.path} has no description.", m.path) for m in ms if not (m.description or "").strip()]


@rule("FG502", "manifest-no-repository", "metadata", WARNING, 8,
      "Package does not link back to the repository",
      "Without a repository URL, people who find the package on a registry cannot find the source, issues or stars.",
      "Add repository / project.urls.Source pointing at the GitHub repo.")
def _m_repo(ctx):
    ms = [m for m in _publishable(ctx) if m.ecosystem in ("python", "node", "rust", "php")]
    if not ms:
        return None
    return [Finding("FG502", WARNING, f"{m.path} has no repository URL.", m.path)
            for m in ms if not (m.repository or (m.homepage and "github.com" in m.homepage))]


@rule("FG503", "manifest-no-license", "metadata", WARNING, 8,
      "Package does not declare its license",
      "Registries show 'license: none', and automated license checks in companies will block the package.",
      "Set the license field to an SPDX id (MIT, Apache-2.0, ...).")
def _m_lic(ctx):
    ms = _publishable(ctx)
    if not ms:
        return None
    out = []
    for m in ms:
        if m.license or licenses.from_classifiers(m.classifiers):
            continue
        if m.ecosystem == "python" and m.path == "pyproject.toml":
            txt = ctx.repo.text("pyproject.toml") or ""
            if re.search(r"^\s*license(-files)?\s*=", txt, re.M):
                continue
        out.append(Finding("FG503", WARNING, f"{m.path} declares no license.", m.path))
    return out


@rule("FG504", "manifest-no-keywords", "metadata", INFO, 4,
      "Package has no keywords",
      "Keywords feed registry search; they are cheap discoverability.",
      "Add 3-8 keywords describing what the package does.")
def _m_kw(ctx):
    ms = [m for m in _publishable(ctx) if m.ecosystem in ("python", "node", "rust", "php")]
    if not ms:
        return None
    return [Finding("FG504", INFO, f"{m.path} has no keywords.", m.path) for m in ms if not m.keywords]


@rule("FG505", "pypi-no-readme", "metadata", WARNING, 6,
      "PyPI page will be empty (no readme in pyproject.toml)",
      "PyPI only shows a long description if the build is told which README to use.",
      "Add `readme = \"README.md\"` under [project].")
def _m_readme(ctx):
    m = ctx.repo.manifest("python")
    if not m or m.path != "pyproject.toml" or m.private or not m.name:
        return None
    txt = ctx.repo.text("pyproject.toml") or ""
    if m.readme or re.search(r"dynamic\s*=\s*\[[^\]]*readme", txt) or ("[tool.poetry]" in txt and ctx.repo.readme_path):
        return []
    return [Finding("FG505", WARNING, "[project] has no readme field.", "pyproject.toml")]


# --------------------------------------------------------------------------
# ONLINE (only with --online)


@rule("FG601", "dead-external-link", "discoverability", WARNING, 10,
      "External links in the README are dead",
      "Dead docs, demo or homepage links make the project look unmaintained.",
      "Update or remove the links (404/410 or unreachable host).", per_finding=3, online=True)
def _dead(ctx):
    on = ctx.online
    if on is None or not ctx.repo.readme_path or not ctx.repo.readme_is_markdown:
        return None
    if getattr(on, "checked_links", 0) <= 0 or any("network unavailable" in e for e in on.errors):
        return None
    return [Finding("FG601", WARNING, f"{r['status']}: {r['url'][:100]}", ctx.repo.readme_path, r.get("line"), r)
            for r in ctx.online.dead_links]


def _gh(ctx):
    if ctx.online is None or ctx.online.github is None:
        return None
    return ctx.online.github


@rule("FG602", "gh-no-description", "discoverability", WARNING, 10,
      "GitHub repository has no description",
      "The 'About' description is shown in search results, social previews and topic pages.",
      "Set it in the repo's About panel or with `gh repo edit --description \"...\"`.", online=True)
def _gh_desc(ctx):
    gh = _gh(ctx)
    if gh is None:
        return None
    return [] if (gh.get("description") or "").strip() else [Finding("FG602", WARNING, "Repository 'About' description is empty.")]


@rule("FG603", "gh-few-topics", "discoverability", WARNING, 8,
      "GitHub repository has fewer than 3 topics",
      "Topics put the repo on GitHub topic pages and in search filters - free, permanent traffic.",
      "Add 5-10 topics: `gh repo edit --add-topic cli,python,...`.", online=True)
def _gh_topics(ctx):
    gh = _gh(ctx)
    if gh is None:
        return None
    n = len(gh.get("topics") or [])
    return [] if n >= 3 else [Finding("FG603", WARNING, f"Only {n} topic(s).", data={"topics": gh.get("topics") or []})]


@rule("FG604", "gh-no-homepage", "discoverability", INFO, 3,
      "No website / docs link in the About panel",
      "A homepage link gives visitors a next step beyond the code.",
      "`gh repo edit --homepage https://...` (docs site, demo or package page).", online=True)
def _gh_home(ctx):
    gh = _gh(ctx)
    if gh is None:
        return None
    return [] if (gh.get("homepage") or "").strip() else [Finding("FG604", INFO, "About panel has no website link.")]


@rule("FG605", "gh-no-release", "discoverability", INFO, 5,
      "No GitHub release published",
      "Releases show up on the repo page, notify watchers and give users a stable version to download.",
      "Tag a version and publish a release: `gh release create v0.1.0 --generate-notes`.", online=True)
def _gh_release(ctx):
    gh = _gh(ctx)
    if gh is None or gh.get("has_release") is None:
        return None
    return [] if gh.get("has_release") else [Finding("FG605", INFO, "No published release.")]
