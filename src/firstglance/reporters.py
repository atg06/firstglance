"""Output formats: text, json, markdown, html, sarif, badge (svg), card (svg)."""
# Feature: OZ-007

from __future__ import annotations

import html
import json
import os
import posixpath
import re
import sys
import urllib.parse
from pathlib import Path

from .engine import Report
from .rules import ERROR, INFO, WARNING

ICON = {ERROR: "✖", WARNING: "▲", INFO: "●"}
GRADE_COLOR = {"A": "#2ea043", "B": "#7cb342", "C": "#d29922", "D": "#f0883e", "F": "#da3633"}


def _color(score: int | None) -> str:
    if score is None:
        return "#8b949e"
    if score >= 90:
        return "#2ea043"
    if score >= 80:
        return "#7cb342"
    if score >= 70:
        return "#d29922"
    if score >= 60:
        return "#f0883e"
    return "#da3633"


_CTRL = re.compile("[\x00-\x09\x0b-\x1f\x7f-\x9f]")


def _term_safe(s: str) -> str:
    """Make repository-controlled text safe for a terminal: C0/C1 control
    characters (ESC included, newline excepted) become visible ``\\x1b`` text."""
    return _CTRL.sub(lambda m: f"\\x{ord(m.group()):02x}", str(s))


def _loc(f) -> str:
    if f.path and f.line:
        return f"{f.path}:{f.line}"
    return f.path or ""


# ------------------------------------------------------------------- text


def _enable_windows_vt() -> bool:
    """Turn on ANSI escape processing in a classic Windows console (OZ-011)."""
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_ulong()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        if mode.value & 0x0004:
            return True
        return bool(kernel32.SetConsoleMode(handle, mode.value | 0x0004))
    except Exception:
        return False


def _use_color(stream) -> bool:
    if os.environ.get("NO_COLOR"):
        return False
    tty = hasattr(stream, "isatty") and stream.isatty()
    if os.environ.get("FORCE_COLOR"):
        if os.name == "nt" and tty:
            _enable_windows_vt()
        return True
    if not tty:
        return False
    if os.name == "nt":
        return _enable_windows_vt()
    return True


def render_text(report: Report, color: bool | None = None, verbose: bool = False) -> str:
    color = _use_color(sys.stdout) if color is None else color

    def c(code: str, s: str) -> str:
        return f"\033[{code}m{s}\033[0m" if color else s

    sev_color = {ERROR: "31", WARNING: "33", INFO: "36"}
    lines = []
    name = _term_safe(Path(report.root).name)
    gcol = {"A": "32", "B": "32", "C": "33", "D": "33", "F": "31"}[report.grade]
    lines.append("")
    lines.append(f"  {c('1', 'firstglance')} {c('2', 'v' + report.version)}  ·  {c('1', name)}")
    lines.append("")
    lines.append(f"  Score  {c('1;' + gcol, f'{report.score}/100')}  grade {c('1;' + gcol, report.grade)}")
    lines.append("")
    for cat in report.categories:
        pct = cat.percent
        if pct is None:
            lines.append(f"  {cat.title:<26} {c('2', '  n/a')}")
            continue
        filled = round(pct / 5)
        bar = "█" * filled + "░" * (20 - filled)
        col = "32" if pct >= 90 else "33" if pct >= 60 else "31"
        lines.append(f"  {cat.title:<26} {c(col, bar)} {pct:>3}%")
    findings = report.findings
    if findings:
        lines.append("")
        for rule, f in findings:
            icon = c(sev_color[f.severity], ICON[f.severity])
            loc = _term_safe(_loc(f))
            msg = _term_safe(f.message)
            lines.append(f"  {icon} {c('1', _term_safe(rule.id))} {msg}" + (f"  {c('2', loc)}" if loc and loc not in msg else ""))
            if verbose:
                lines.append(f"      {c('2', '→ ' + _term_safe(rule.fix))}")
    wins = report.quick_wins()
    if wins:
        lines.append("")
        lines.append(f"  {c('1', 'Quick wins')}")
        for r in wins:
            gain = report.gain(r)
            fix_hint = " (auto-fixable: firstglance fix)" if r.rule.fixable else ""
            lines.append(f"    +{gain:<3} {_term_safe(r.rule.title)}{c('2', fix_hint)}")
    n = report.counts()
    lines.append("")
    lines.append(f"  {n[ERROR]} error(s), {n[WARNING]} warning(s), {n[INFO]} suggestion(s)"
                 + ("" if verbose else c("2", "  ·  --verbose for how to fix each one")))
    errors = [r for r in report.results if r.error]
    for r in errors:
        lines.append(c("2", _term_safe(f"  (rule {r.rule.id} skipped after an internal error: {r.error})")))
    lines.append("")
    return "\n".join(lines)


# ------------------------------------------------------------------- json


def render_json(report: Report) -> str:
    out = {
        "schema": "https://github.com/atg06/firstglance/schema/report-v1",
        "tool": {"name": "firstglance", "version": report.version},
        "root": report.root,
        "readme": report.readme,
        "score": report.score,
        "grade": report.grade,
        "online": report.online,
        "categories": [
            {"id": c.key, "title": c.title, "weight": c.weight, "score": c.percent} for c in report.categories
        ],
        "rules": [
            {
                "id": r.rule.id, "name": r.rule.name, "category": r.rule.category, "status": r.status,
                "points": r.rule.points, "earned": round(r.earned, 2),
                **({"error": r.error} if r.error else {}),
            }
            for r in report.results
        ],
        "findings": [
            {"rule": rule.id, "name": rule.name, "severity": f.severity, "message": f.message, "path": f.path,
             "line": f.line, "fix": rule.fix, **({"data": f.data} if f.data else {})}
            for rule, f in report.findings
        ],
        "counts": report.counts(),
    }
    return json.dumps(out, indent=2, ensure_ascii=False, default=str)


# --------------------------------------------------------------- markdown


_CODE_SPAN = re.compile(r"`([^`\n]+)`")
# Characters that can trigger links, images, mentions or emphasis in GitHub markdown.
_MD_ENTITIES = {
    "&": "&amp;", "<": "&lt;", ">": "&gt;", "[": "&#91;", "]": "&#93;", "!": "&#33;", "@": "&#64;",
    "\\": "&#92;", "*": "&#42;", "_": "&#95;", "~": "&#126;",
}
_MD_TRANS = str.maketrans(_MD_ENTITIES)


def _md_escape(s: str) -> str:
    """Escape repository-controlled text for markdown (table cells, lists).
    Backticks never survive as markdown (OZ-007): paired spans become <code>,
    stray ones become &#96;. Link/image/mention/emphasis triggers
    (``[ ] ! @ \\ * _ ~``) become HTML entities."""
    def clean(t: str) -> str:
        return t.translate(_MD_TRANS).replace("|", "\\|").replace("\n", " ").replace("\r", " ")

    s = str(s)
    out, pos = [], 0
    for m in _CODE_SPAN.finditer(s):
        out.append(clean(s[pos:m.start()]).replace("`", "&#96;"))
        out.append("<code>" + clean(m.group(1)) + "</code>")
        pos = m.end()
    out.append(clean(s[pos:]).replace("`", "&#96;"))
    return "".join(out)


def render_markdown(report: Report) -> str:
    emoji = {ERROR: "🔴", WARNING: "🟠", INFO: "🔵"}
    lines = [f"## firstglance: {report.score}/100 (grade {report.grade})", ""]
    lines.append("| Category | Score |")
    lines.append("|---|---:|")
    for c in report.categories:
        lines.append(f"| {c.title} | {'n/a' if c.percent is None else str(c.percent) + '%'} |")
    lines.append("")
    if report.findings:
        lines.append("| | Rule | Finding | Where |")
        lines.append("|---|---|---|---|")
        for rule, f in report.findings:
            lines.append(f"| {emoji[f.severity]} | `{_md_escape(rule.id)}` {_md_escape(rule.name)} | {_md_escape(f.message)} | {_md_escape(_loc(f))} |")
        lines.append("")
        wins = report.quick_wins()
        if wins:
            lines.append("**Quick wins**")
            lines.append("")
            for r in wins:
                lines.append(f"- **+{report.gain(r)}** {_md_escape(r.rule.title)} — {_md_escape(r.rule.fix)}")
            lines.append("")
    else:
        lines.append("Nothing to fix. ✨")
        lines.append("")
    lines.append(f"<sub>firstglance v{report.version}</sub>")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ sarif


def render_sarif(report: Report) -> str:
    level = {ERROR: "error", WARNING: "warning", INFO: "note"}
    used = {rule.id: rule for rule, _ in report.findings}
    results = []
    for rule, f in report.findings:
        res = {"ruleId": rule.id, "level": level[f.severity], "message": {"text": f.message}}
        loc_path = f.path or report.readme or "."
        loc_path = posixpath.join(report.prefix, loc_path) if loc_path != "." else (report.prefix.rstrip("/") or ".")
        loc_path = urllib.parse.quote(loc_path)
        region = {"startLine": f.line} if f.line else None
        res["locations"] = [{"physicalLocation": {"artifactLocation": {"uri": loc_path, "uriBaseId": "%SRCROOT%"},
                                                  **({"region": region} if region else {})}}]
        results.append(res)
    sarif = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [{
            "tool": {"driver": {
                "name": "firstglance", "version": report.version,
                "informationUri": "https://github.com/atg06/firstglance",
                "rules": [{
                    "id": r.id, "name": r.name, "shortDescription": {"text": r.title},
                    "fullDescription": {"text": r.why}, "help": {"text": r.fix},
                    "defaultConfiguration": {"level": level[r.severity]},
                    "properties": {"category": r.category},
                } for r in used.values()],
            }},
            "results": results,
        }],
    }
    return json.dumps(sarif, indent=2, ensure_ascii=False)


# ------------------------------------------------------------------ badge


def _text_width(s: str) -> int:
    # Verdana 11px approximation, good enough for shields-style badges.
    wide = sum(1 for ch in s if ch in "mwMW@%")
    narrow = sum(1 for ch in s if ch in "il.,:;|!'I ")
    return int(len(s) * 6.6 + wide * 3 - narrow * 2.6) + 10


def render_badge(report: Report, label: str = "first glance") -> str:
    value = f"{report.score} {report.grade}"
    lw, vw = _text_width(label), _text_width(value)
    w = lw + vw
    col = GRADE_COLOR[report.grade]
    e = html.escape
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="20" role="img" aria-label="{e(label)}: {e(value)}">'
        f"<title>{e(label)}: {e(value)}</title>"
        f'<linearGradient id="s" x2="0" y2="100%"><stop offset="0" stop-color="#bbb" stop-opacity=".1"/>'
        f'<stop offset="1" stop-opacity=".1"/></linearGradient>'
        f'<clipPath id="r"><rect width="{w}" height="20" rx="3" fill="#fff"/></clipPath>'
        f'<g clip-path="url(#r)"><rect width="{lw}" height="20" fill="#555"/>'
        f'<rect x="{lw}" width="{vw}" height="20" fill="{col}"/><rect width="{w}" height="20" fill="url(#s)"/></g>'
        f'<g fill="#fff" text-anchor="middle" font-family="Verdana,Geneva,DejaVu Sans,sans-serif" font-size="11">'
        f'<text x="{lw / 2}" y="15" fill="#010101" fill-opacity=".3">{e(label)}</text>'
        f'<text x="{lw / 2}" y="14">{e(label)}</text>'
        f'<text x="{lw + vw / 2}" y="15" fill="#010101" fill-opacity=".3">{e(value)}</text>'
        f'<text x="{lw + vw / 2}" y="14">{e(value)}</text></g></svg>\n'
    )


# ------------------------------------------------------------------- shields


def render_shields(report: Report) -> str:
    """shields.io endpoint JSON (https://shields.io/badges/endpoint-badge) for a dynamic badge."""
    return json.dumps({
        "schemaVersion": 1,
        "label": "first glance",
        "message": f"{report.score} {report.grade}",
        "color": GRADE_COLOR[report.grade].lstrip("#"),
    }, ensure_ascii=False)


# ------------------------------------------------------------------- card


def _gauge(cx: float, cy: float, r: float, pct: int | None, label: str, big: bool = False) -> str:
    import math

    col = _color(pct)
    circ = 2 * math.pi * r
    dash = 0 if pct is None else circ * pct / 100
    sw = 10 if big else 6
    txt = "–" if pct is None else str(pct)
    fs = 34 if big else 17
    return (
        f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{col}" stroke-opacity=".15" stroke-width="{sw}"/>'
        f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{col}" stroke-width="{sw}" stroke-linecap="round" '
        f'stroke-dasharray="{dash:.1f} {circ:.1f}" transform="rotate(-90 {cx} {cy})"/>'
        f'<text x="{cx}" y="{cy + fs * 0.35:.1f}" text-anchor="middle" font-size="{fs}" font-weight="700" fill="{col}">{txt}</text>'
        f'<text x="{cx}" y="{cy + r + (26 if big else 22):.1f}" text-anchor="middle" font-size="{13 if big else 11}" fill="currentColor" opacity=".8">{html.escape(label)}</text>'
    )


def render_card(report: Report) -> str:
    cats = [c for c in report.categories]
    width = 140 + 110 * len(cats) + 40
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="190" viewBox="0 0 {width} 190" '
        f'font-family="-apple-system,BlinkMacSystemFont,Segoe UI,Helvetica,Arial,sans-serif" role="img" '
        f'aria-label="firstglance score {report.score} of 100">',
        "<style>svg{color:#1f2328}@media (prefers-color-scheme:dark){svg{color:#e6edf3}}</style>",
        f'<rect x="0.5" y="0.5" width="{width - 1}" height="189" rx="12" fill="none" stroke="currentColor" stroke-opacity=".15"/>',
        _gauge(80, 82, 46, report.score, f"overall · {report.grade}", big=True),
    ]
    for i, c in enumerate(cats):
        parts.append(_gauge(180 + 110 * i, 78, 28, c.percent, c.title.replace(" (online)", "")))
    parts.append(f'<text x="{width - 14}" y="180" text-anchor="end" font-size="9" fill="currentColor" opacity=".45">firstglance v{report.version}</text>')
    parts.append("</svg>\n")
    return "".join(parts)


# ------------------------------------------------------------------- html


def render_html(report: Report) -> str:
    e = html.escape
    name = Path(report.root).name
    gauges = render_card(report)
    rows = []
    for rule, f in report.findings:
        rows.append(
            f'<tr data-sev="{f.severity}"><td><span class="sev {f.severity}">{e(f.severity)}</span></td>'
            f'<td><code>{e(rule.id)}</code><br><small>{e(rule.name)}</small></td>'
            f"<td><strong>{e(rule.title)}</strong><br>{e(f.message)}<details><summary>Why &amp; how to fix</summary>"
            f"<p>{e(rule.why)}</p><p><b>Fix:</b> {e(rule.fix)}</p></details></td>"
            f"<td><code>{e(_loc(f))}</code></td></tr>"
        )
    passed = [r for r in report.results if r.status == "pass"]
    na = [r for r in report.results if r.status in ("n/a", "disabled")]
    wins = "".join(
        f"<li><b>+{report.gain(r)}</b> {e(r.rule.title)} <small>{'(auto-fixable)' if r.rule.fixable else ''}</small></li>"
        for r in report.quick_wins(5)
    )
    passed_html = "".join(f"<li><code>{e(r.rule.id)}</code> {e(r.rule.title)}</li>" for r in passed)
    na_html = "".join(f"<li><code>{e(r.rule.id)}</code> {e(r.rule.title)} <small>({e(r.status)})</small></li>" for r in na)
    counts = report.counts()
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>firstglance · {e(name)} · {report.score}/100</title>
<style>
:root{{--bg:#fff;--fg:#1f2328;--mut:#59636e;--line:#d1d9e0;--card:#f6f8fa;color-scheme:light dark}}
@media (prefers-color-scheme:dark){{:root{{--bg:#0d1117;--fg:#e6edf3;--mut:#9198a1;--line:#30363d;--card:#151b23}}}}
*{{box-sizing:border-box}}body{{margin:0;font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif;background:var(--bg);color:var(--fg)}}
main{{max-width:1080px;margin:0 auto;padding:32px 20px 64px}}h1{{font-size:26px;margin:0 0 4px}}.mut{{color:var(--mut)}}
.gauges{{overflow-x:auto;margin:24px 0;color:var(--fg)}}.gauges svg{{max-width:100%;height:auto;color:var(--fg)}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-bottom:24px}}@media(max-width:760px){{.grid{{grid-template-columns:1fr}}}}
.box{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 18px}}.box h2{{font-size:15px;margin:0 0 8px}}
.box ul{{margin:0;padding-left:18px}}table{{width:100%;border-collapse:collapse}}th,td{{text-align:left;vertical-align:top;padding:10px 8px;border-bottom:1px solid var(--line)}}
th{{font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:var(--mut)}}code{{font:12.5px ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;word-break:break-all}}
.sev{{display:inline-block;border-radius:999px;padding:1px 9px;font-size:12px;font-weight:600;color:#fff}}.sev.error{{background:#da3633}}.sev.warning{{background:#bf8700}}.sev.info{{background:#0969da}}
.filters button{{font:inherit;font-size:13px;border:1px solid var(--line);background:var(--card);color:var(--fg);border-radius:999px;padding:3px 12px;margin-right:6px;cursor:pointer}}
.filters button[aria-pressed=true]{{background:var(--fg);color:var(--bg)}}details summary{{cursor:pointer;color:var(--mut);font-size:13px;margin-top:4px}}
footer{{margin-top:40px;font-size:12px;color:var(--mut)}}a{{color:#0969da}}
</style></head><body><main>
<h1>{e(name)}</h1><div class="mut">firstglance v{e(report.version)} · README: <code>{e(report.readme or "none")}</code>{" · online checks" if report.online else ""}</div>
<div class="gauges">{gauges}</div>
<div class="grid"><div class="box"><h2>Quick wins</h2><ul>{wins or "<li>Nothing left - well done.</li>"}</ul></div>
<div class="box"><h2>Summary</h2><ul><li>{counts[ERROR]} error(s)</li><li>{counts[WARNING]} warning(s)</li><li>{counts[INFO]} suggestion(s)</li><li>{len(passed)} check(s) passed</li></ul></div></div>
<div class="filters" role="group" aria-label="Filter by severity"><button aria-pressed="true" data-f="all">All</button><button aria-pressed="false" data-f="error">Errors</button><button aria-pressed="false" data-f="warning">Warnings</button><button aria-pressed="false" data-f="info">Suggestions</button></div>
<table><thead><tr><th>Severity</th><th>Rule</th><th>Finding</th><th>Where</th></tr></thead><tbody>
{"".join(rows) or '<tr><td colspan="4">No findings. ✨</td></tr>'}
</tbody></table>
<div class="grid" style="margin-top:24px"><div class="box"><h2>Passed</h2><ul>{passed_html or "<li>-</li>"}</ul></div>
<div class="box"><h2>Not applicable / disabled</h2><ul>{na_html or "<li>-</li>"}</ul></div></div>
<footer>Generated offline by <a href="https://github.com/atg06/firstglance">firstglance</a>. This file contains no scripts from your repository and makes no network requests.</footer>
</main><script>
document.querySelectorAll('.filters button').forEach(b=>b.addEventListener('click',()=>{{
document.querySelectorAll('.filters button').forEach(x=>x.setAttribute('aria-pressed',x===b));
const f=b.dataset.f;document.querySelectorAll('tbody tr[data-sev]').forEach(r=>{{r.hidden=!(f==='all'||r.dataset.sev===f)}});}}));
</script></body></html>
"""


FORMATS = {
    "text": render_text,
    "json": render_json,
    "markdown": render_markdown,
    "md": render_markdown,
    "html": render_html,
    "sarif": render_sarif,
    "badge": render_badge,
    "card": render_card,
    "shields": render_shields,
}
