"""A small, dependency-free Markdown scanner tuned for README auditing.

It is not a renderer. It extracts the things a first-time visitor (and the
rules) care about: headings, links, images, code blocks, inline code and
prose, each with a 1-based line number. It understands the GitHub-flavoured
constructs that show up in real READMEs: fenced code, setext headings,
reference links, raw HTML (<img>, <a>, <h1>, <p align="center">), HTML
comments and GitHub's heading-anchor slug algorithm.
"""
# Feature: OZ-001

from __future__ import annotations

import html
import re
import unicodedata
from dataclasses import dataclass, field

__all__ = [
    "CodeBlock",
    "Heading",
    "Link",
    "MarkdownDoc",
    "github_slug",
    "parse",
]


@dataclass(frozen=True)
class Heading:
    level: int
    text: str
    line: int
    slug: str = ""


@dataclass(frozen=True)
class Link:
    target: str
    text: str
    line: int
    is_image: bool
    source: str  # "md", "ref", "html", "auto"


@dataclass(frozen=True)
class CodeBlock:
    lang: str
    body: str
    line: int  # line of the opening fence (or first indented line)
    fenced: bool


@dataclass
class MarkdownDoc:
    text: str
    lines: list[str]
    headings: list[Heading] = field(default_factory=list)
    links: list[Link] = field(default_factory=list)
    code_blocks: list[CodeBlock] = field(default_factory=list)
    inline_code: list[tuple[str, int]] = field(default_factory=list)
    html_anchors: set[str] = field(default_factory=set)
    # Each element is the line with code, comments and inline code blanked
    # out, so prose rules never see code.
    prose_lines: list[str] = field(default_factory=list)
    # Generator-specific heading ids such as "## Title {#custom-id}" / "{ #id }" (doc sites only).
    custom_anchors: set[str] = field(default_factory=set)
    comments: list[tuple[str, int]] = field(default_factory=list)

    @property
    def images(self) -> list[Link]:
        return [link for link in self.links if link.is_image]

    @property
    def anchors(self) -> set[str]:
        return {h.slug for h in self.headings if h.slug} | self.html_anchors


_FENCE_RE = re.compile(r"^( {0,3})(`{3,}|~{3,})(.*)$")
_LIST_FENCE_RE = re.compile(r"^([ \t]*)(`{3,}|~{3,})(.*)$")
_CLOSE_FENCE_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})[ \t]*$")
_BQ_RE = re.compile(r"^(?: {0,3}>[ \t]?)+")
_LIST_MARKER_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
_CUSTOM_ID_RE = re.compile(r"\{[ \t]{0,3}#([A-Za-z0-9_.:\-]{1,100})[^{}\n]{0,200}\}")
_ATX_RE = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$")
_SETEXT_RE = re.compile(r"^ {0,3}(=+|-+)[ \t]*$")
_REF_DEF_RE = re.compile(r"^ {0,3}\[([^\]]+)\]:[ \t]*(?:<([^<>\n]*)>|([^\s<>]+))(?:[ \t]+.*)?$")
# All HTML patterns are bounded ([^<>] classes, {0,N} bodies) so a hostile README full of
# unclosed tags is scanned in linear time instead of quadratic.
_HTML_HEADING_RE = re.compile(r"<h([1-6])\b[^<>]{0,500}>([^<]{0,500}(?:<(?!/h\1)[^<]{0,500}){0,20})</h\1\s*>",
                              re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<[^<>]{1,2000}>")
_HTML_IMG_RE = re.compile(r"<img\b([^<>]{0,4000})>", re.IGNORECASE)
_HTML_A_RE = re.compile(r"<a\b([^<>]{0,4000})>([^<]{0,1000}(?:<(?!/a\b)[^<]{0,1000}){0,20})</a\s*>", re.IGNORECASE)
_HTML_SOURCE_RE = re.compile(r"<(?:source|video)\b([^<>]{0,4000})>", re.IGNORECASE)
_HTML_ID_RE = re.compile(r"""<[a-z][a-z0-9]{0,20}\b[^<>]{0,1000}?\b(?:id|name)\s*=\s*["']([^"'<>]{1,200})["']""",
                         re.IGNORECASE)
_PRE_RE = re.compile(r"<pre\b[^<>]{0,500}>", re.IGNORECASE)
_ATTR_RE = re.compile(r"""([a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+))""")
_AUTOLINK_RE = re.compile(r"<((?:https?|ftp)://[^\s>]+)>")
_BARE_URL_RE = re.compile(r"(?<![\w(\[<\"'=/])(https?://[^\s<>()\[\]\"'`]+[^\s<>()\[\]\"'`.,;:!?])")
_INLINE_CODE_RE = re.compile(r"(`{1,10})([^`].{0,2000}?|.{0,2000}?[^`])(?<!`)\1(?!`)")


def _attrs(raw: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in _ATTR_RE.finditer(raw):
        value = m.group(2) if m.group(2) is not None else (m.group(3) if m.group(3) is not None else m.group(4))
        out[m.group(1).lower()] = html.unescape(value or "")
    return out


def strip_inline_markup(text: str) -> str:
    """Return the visible text of an inline Markdown/HTML fragment."""
    text = _HTML_TAG_RE.sub("", text)
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]*)\]\[[^\]]*\]", r"\1", text)
    text = re.sub(r"`+([^`]*)`+", r"\1", text)
    text = re.sub(r"(\*\*|\*|~~)(?=\S)(.+?)(?<=\S)\1", r"\2", text)
    text = re.sub(r"(?<!\w)(__|_)(?=\S)(.+?)(?<=\S)\1(?!\w)", r"\2", text)  # no intraword emphasis
    return html.unescape(text).strip()


def github_slug(text: str) -> str:
    """GitHub's heading anchor algorithm (github-slugger compatible).

    Lowercase, drop every character that is not a letter, number, mark,
    connector punctuation, space or hyphen, then turn spaces into hyphens.
    """
    # GitHub slugs the heading's text content: images contribute nothing,
    # links contribute their text, and surrounding whitespace is kept.
    text = re.sub(r"<img\b[^>]*>", "", text, flags=re.IGNORECASE)
    text = re.sub(r"!\[[^\]]*\](?:\([^)]*\)|\[[^\]]*\])", "", text)
    text = re.sub(r"\[([^\]]*)\](?:\([^)]*\)|\[[^\]]*\])", r"\1", text)
    text = _HTML_TAG_RE.sub("", text)
    text = re.sub(r"`+([^`]*)`+", r"\1", text)
    text = re.sub(r"(\*\*|\*|~~)(?=\S)(.+?)(?<=\S)\1", r"\2", text)
    text = re.sub(r"(?<!\w)(__|_)(?=\S)(.+?)(?<=\S)\1(?!\w)", r"\2", text)
    text = html.unescape(text).lower()
    out = []
    for ch in text:
        if ch == " ":
            out.append("-")
        elif ch == "-" or ch == "_":
            out.append(ch)
        else:
            cat = unicodedata.category(ch)
            if cat[0] in ("L", "N", "M") or cat == "Pc":
                out.append(ch)
    return "".join(out)


def _fence_view(line: str, in_list: bool) -> tuple[re.Match | None, bool, int]:
    """Opening-fence match for a line, looking through blockquote markers and list indentation.

    Returns (match or None, inside_blockquote, columns removed from the front).
    """
    q = _BQ_RE.match(line)
    rest = line[q.end():] if q else line
    cut = q.end() if q else 0
    m = _LIST_FENCE_RE.match(rest) if (in_list or q) else _FENCE_RE.match(rest)
    if m is None:
        return None, bool(q), cut
    indent = len(m.group(1).expandtabs(4))
    if not in_list and indent > 3:
        return None, bool(q), cut
    if m.group(2)[0] == "`" and "`" in m.group(3):
        return None, bool(q), cut
    return m, bool(q), cut


def _list_state(line: str, in_list: bool) -> bool:
    """Whether a list item is still open after this line (cheap approximation of CommonMark)."""
    if not line.strip():
        return in_list
    q = _BQ_RE.match(line)
    body = line[q.end():] if q else line
    if _LIST_MARKER_RE.match(body.expandtabs(4)):
        return True
    expanded = body.expandtabs(4)
    return in_list if len(expanded) - len(expanded.lstrip(" ")) > 0 else False


def _blank_keep_newlines(s: str) -> str:
    return re.sub(r"[^\n]", " ", s)


class _LineIndex:
    """O(log n) offset -> line lookups (text.count per match would be quadratic)."""

    def __init__(self, text: str):
        self.starts = [0] + [i + 1 for i, ch in enumerate(text) if ch == "\n"]

    def __call__(self, offset: int) -> int:
        import bisect

        return bisect.bisect_right(self.starts, offset)


def _code_span_starts(line: str) -> list[tuple[int, int]]:
    if "`" not in line:
        return []
    return [(m.start(), m.end()) for m in _INLINE_CODE_RE.finditer(line)]


def _strip_comments(text: str) -> tuple[str, list[tuple[str, int]]]:
    """Blank out HTML comments in one linear pass (OZ-001/OZ-005 safe).

    Fenced code and inline code spans are skipped. An unclosed ``<!--`` only
    swallows the rest of the document when it opens an HTML block (line start,
    optional whitespace); mid-line it needs a later ``-->`` or it is plain text.
    """
    import bisect

    out: list[str] = []
    comments: list[tuple[str, int]] = []
    n = len(text)
    last_close = text.rfind("-->")
    pos = 0  # start of text not yet emitted
    ls = 0  # start of the current line
    col = 0  # scan column inside the current line
    line_no = 1
    fence: tuple[str, int, bool] | None = None
    in_list = False
    spans: list[tuple[int, int]] | None = None
    span_starts: list[int] = []
    while ls <= n:
        eol = text.find("\n", ls)
        if eol < 0:
            eol = n
        line = text[ls:eol]
        if col == 0:
            if fence is not None:
                q = _BQ_RE.match(line)
                if fence[2] and not q:
                    fence = None  # the blockquote ended, and the fence with it
                else:
                    close = _CLOSE_FENCE_RE.match(line[q.end():] if q else line)
                    if close and close.group(1)[0] == fence[0] and len(close.group(1)) >= fence[1]:
                        fence = None
                    ls, line_no = eol + 1, line_no + 1
                    spans = None
                    continue
            fm, in_bq, _cut = _fence_view(line, in_list)
            in_list = _list_state(line, in_list)
            if fm:
                fence = (fm.group(2)[0], len(fm.group(2)), in_bq)
                ls, line_no = eol + 1, line_no + 1
                continue
        jumped = False
        while True:
            c = line.find("<!--", col)
            if c < 0:
                break
            if spans is None:
                spans = _code_span_starts(line)
                span_starts = [a for a, _ in spans]
            k = bisect.bisect_right(span_starts, c) - 1
            if k >= 0 and c < spans[k][1]:
                col = c + 4
                continue
            start = ls + c
            if line[:c].strip() and last_close < start + 4:
                col = c + 4  # mid-line and never closed: plain text
                continue
            end = text.find("-->", start + 4)
            stop = n if end < 0 else end + 3
            out.append(text[pos:start])
            out.append(_blank_keep_newlines(text[start:stop]))
            comments.append((text[start + 4: end if end >= 0 else n].strip(), line_no))
            line_no += text.count("\n", start, stop)
            pos = stop
            if stop >= n:
                out.append("")
                return "".join(out), comments
            ls = text.rfind("\n", 0, stop) + 1
            col = stop - ls
            spans = None
            jumped = True
            break
        if jumped:
            continue
        ls, col, spans = eol + 1, 0, None
        line_no += 1
    out.append(text[pos:])
    return "".join(out), comments


def parse(text: str) -> MarkdownDoc:
    text = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    doc = MarkdownDoc(text=text, lines=text.split("\n"))

    # 1. HTML comments: remember them (for suppressions) and blank them out.
    work, doc.comments = _strip_comments(text)
    # YAML front matter is metadata, not content.
    fm = re.match(r"---[ \t]*\n(?:[^\n]*\n){0,60}?(?:---|\.\.\.)[ \t]*\n", work)
    if fm and re.search(r"^\w[\w-]*:", fm.group(0)[4:], re.M):
        work = _blank_keep_newlines(fm.group(0)) + work[fm.end():]
    # <pre> blocks are rendered verbatim: no Markdown inside.
    pieces = []
    pos = 0
    lowered = work.lower()
    for m in _PRE_RE.finditer(work):
        if m.start() < pos:
            continue
        close = lowered.find("</pre>", m.end())
        stop = len(work) if close < 0 else close + 6
        pieces.append(work[pos:m.start()])
        pieces.append(_blank_keep_newlines(work[m.start():stop]))
        pos = stop
    pieces.append(work[pos:])
    work = "".join(pieces)
    lines = work.split("\n")

    # 2. Code blocks (fenced + indented). Blank them out of the prose view.
    prose = list(lines)
    i = 0
    prev_blank = True
    in_list = False
    content_indent = 0
    while i < len(lines):
        line = lines[i]
        m, in_bq, cut = _fence_view(line, in_list)
        if m:
            fence = m.group(2)
            info = m.group(3).strip()
            lang = info.split()[0].strip("{}.") if info else ""
            fence_indent = len(m.group(1).expandtabs(4))
            start = i
            body: list[str] = []
            i += 1
            quote_ended = False
            while i < len(lines):
                cur = lines[i]
                if in_bq:
                    q = _BQ_RE.match(cur)
                    if not q:
                        quote_ended = True  # the blockquote ended, and the fence with it
                        break
                    cur = cur[q.end():]
                close = _CLOSE_FENCE_RE.match(cur)
                if close and close.group(1)[0] == fence[0] and len(close.group(1)) >= len(fence):
                    break
                body.append(cur[min(fence_indent, len(cur) - len(cur.lstrip(" \t"))):])
                i += 1
            doc.code_blocks.append(CodeBlock(lang=lang.lower(), body="\n".join(body), line=start + 1, fenced=True))
            for j in range(start, min(i if quote_ended else i + 1, len(lines))):
                prose[j] = ""
            if not quote_ended:
                i += 1  # skip the closing fence; after a quote the next line is parsed normally
            prev_blank = True
            continue
        stripped = line.strip()
        expanded = line.expandtabs(4)
        indent = len(expanded) - len(expanded.lstrip(" "))
        marker = re.match(r"^\s*(?:[-*+]|\d+[.)])\s+", expanded)
        if marker:
            in_list = True
            content_indent = len(marker.group(0))
        elif not stripped:
            pass
        elif indent == 0:
            in_list = False
        # Indented code block: 4+ columns beyond the current block's content, after a blank line.
        need = (content_indent + 4) if in_list else 4
        if prev_blank and not marker and indent >= need and stripped:
            start = i
            body = []
            while i < len(lines):
                exp = lines[i].expandtabs(4)
                if exp.strip() and len(exp) - len(exp.lstrip(" ")) < need:
                    break
                body.append(exp[need:])
                i += 1
            while body and not body[-1].strip():
                body.pop()
            doc.code_blocks.append(CodeBlock(lang="", body="\n".join(body), line=start + 1, fenced=False))
            for j in range(start, start + len(body)):
                prose[j] = ""
            prev_blank = False
            continue
        prev_blank = not stripped
        i += 1

    # Headings keep their inline code (`--flag` mode), so take a copy first.
    no_code = list(prose)

    # 3. Inline code spans: record, then blank.
    for idx, line in enumerate(prose):
        if "`" in line:
            for m in _INLINE_CODE_RE.finditer(line):
                doc.inline_code.append((m.group(2).strip(), idx + 1))
            prose[idx] = _INLINE_CODE_RE.sub(lambda m: " " * len(m.group(0)), line)
    doc.prose_lines = prose

    # 4. Headings (ATX, setext, HTML).
    raw_headings: list[tuple[int, str, int]] = []
    for idx, line in enumerate(no_code):
        m = _ATX_RE.match(line)
        if m:
            content = (m.group(2) or "").strip()
            raw_headings.append((len(m.group(1)), content, idx + 1))
            continue
        sm = _SETEXT_RE.match(line)
        if sm and idx > 0 and no_code[idx - 1].strip():
            prev = no_code[idx - 1]
            if (
                not _ATX_RE.match(prev)
                and not re.match(r"^\s*(?:[-*+>]|\d+[.)])\s", prev)
                and not _SETEXT_RE.match(prev)
                and not prev.strip().startswith(("|", "<"))
            ):
                # "---" under a paragraph is a setext h2, unless the previous
                # line is blank (then it is a thematic break) - handled above.
                raw_headings.append((1 if sm.group(1)[0] == "=" else 2, prev.strip(), idx))
    prose_text = "\n".join(no_code)
    prose_at = _LineIndex(prose_text)
    for m in _HTML_HEADING_RE.finditer(prose_text):
        raw_headings.append((int(m.group(1)), m.group(2), prose_at(m.start())))
    raw_headings.sort(key=lambda h: h[2])
    seen: dict[str, int] = {}
    for level, content, line_no in raw_headings:
        visible = strip_inline_markup(content)
        base = github_slug(content)
        if base in seen:
            seen[base] += 1
            slug = f"{base}-{seen[base]}"
        else:
            seen[base] = 0
            slug = base
        doc.headings.append(Heading(level=level, text=visible, line=line_no, slug=slug))

    for m in _HTML_ID_RE.finditer(prose_text):
        doc.html_anchors.add(m.group(1).lower())
        doc.html_anchors.add(m.group(1))

    if "{" in prose_text:
        for m in _CUSTOM_ID_RE.finditer(prose_text):
            doc.custom_anchors.add(m.group(1))

    # 5. Links and images.
    ref_defs: dict[str, tuple[str, int]] = {}
    for idx, line in enumerate(prose):
        m = _REF_DEF_RE.match(line)
        if m and not m.group(1).startswith("^"):
            ref_defs[m.group(1).strip().lower()] = (m.group(2) if m.group(2) is not None else m.group(3), idx + 1)
            prose[idx] = ""

    for idx, line in enumerate(prose):
        if not line.strip():
            continue
        _scan_inline_links(line, idx + 1, ref_defs, doc)

    # HTML that spans lines (<img\n src=...>) - scan the joined prose once.
    joined = "\n".join(prose)
    line_at = _LineIndex(joined)
    for m in _HTML_IMG_RE.finditer(joined):
        a = _attrs(m.group(1))
        if "src" in a:
            doc.links.append(Link(a["src"].strip(), a.get("alt", ""), line_at(m.start()), True, "html"))
        elif "srcset" in a:
            doc.links.append(Link(a["srcset"].split()[0], a.get("alt", ""), line_at(m.start()), True, "html"))
    for m in _HTML_SOURCE_RE.finditer(joined):
        a = _attrs(m.group(1))
        src = a.get("src") or (a.get("srcset", "").split() or [""])[0]
        if src:
            doc.links.append(Link(src.strip(), "", line_at(m.start()), True, "source"))
    for m in _HTML_A_RE.finditer(joined):
        a = _attrs(m.group(1))
        if "href" in a:
            doc.links.append(Link(a["href"].strip(), strip_inline_markup(m.group(2)), line_at(m.start()), False, "html"))

    doc.links.sort(key=lambda link: link.line)
    return doc


_MD_LINK_RE = re.compile(
    r"(!?)\[((?:[^\[\]]|\[[^\[\]]*\])*)\]"  # [text] allowing one level of nesting (badges)
    r"(?:\(\s*(?:<([^<>\n]*)>|((?:[^\s()<>\\]|\\.|\([^\s()]*\))*))"  # (<url with spaces>) or (url with (balanced) parens)
    r"(?:\s+(?:\"[^\"]*\"|'[^']*'|\([^)]*\)))?\s*\)"  # optional "title"
    r"|\[([^\]]*)\])?"  # or [ref]
)


def _scan_inline_links(line: str, line_no: int, ref_defs: dict[str, tuple[str, int]], doc: MarkdownDoc) -> None:
    consumed = [False] * len(line)

    def mark(a: int, b: int) -> None:
        for k in range(a, b):
            consumed[k] = True

    # Escaped brackets (\[not a link\]) are literal text.
    scan = re.sub(r"\\[\[\]]", "  ", line)
    for m in _MD_LINK_RE.finditer(scan):
        is_image = m.group(1) == "!"
        text = m.group(2)
        url = m.group(3) if m.group(3) is not None else m.group(4)
        ref = m.group(5)
        if url is not None:
            doc.links.append(Link(url, strip_inline_markup(text), line_no, is_image, "md"))
            # A linked badge: [![alt](img)](href) - the inner image too.
            inner = re.match(r"^\s*!\[([^\]]*)\]\(\s*<?([^\s)>]+)>?[^)]*\)\s*$", text)
            if inner:
                doc.links.append(Link(inner.group(2), inner.group(1), line_no, True, "md"))
            mark(m.start(), m.end())
            continue
        key = (ref if ref else text).strip().lower()
        if key in ref_defs and (ref is not None or line[m.end():m.end() + 1] != ":"):
            doc.links.append(Link(ref_defs[key][0], strip_inline_markup(text), line_no, is_image, "ref"))
            inner = re.match(r"^\s*!\[([^\]]*)\]\(\s*<?([^\s)>]+)>?[^)]*\)\s*$", text)
            if inner:
                doc.links.append(Link(inner.group(2), inner.group(1), line_no, True, "md"))
            else:
                inner_ref = re.match(r"^\s*!\[([^\]]*)\]\[([^\]]*)\]\s*$", text)
                if inner_ref:
                    k2 = (inner_ref.group(2) or inner_ref.group(1)).strip().lower()
                    if k2 in ref_defs:
                        doc.links.append(Link(ref_defs[k2][0], inner_ref.group(1), line_no, True, "ref"))
            mark(m.start(), m.end())

    rest = "".join(" " if consumed[i] else ch for i, ch in enumerate(line))
    rest_no_html = _HTML_TAG_RE.sub(lambda m: " " * len(m.group(0)), rest)
    for m in _AUTOLINK_RE.finditer(rest):
        doc.links.append(Link(m.group(1), m.group(1), line_no, False, "auto"))
    for m in _BARE_URL_RE.finditer(rest_no_html):
        url = m.group(1)
        if not any(link.target == url and link.line == line_no for link in doc.links):
            doc.links.append(Link(url, url, line_no, False, "auto"))
