"""Scan many local paths and/or remote URLs and summarise them as a leaderboard."""
# Feature: OZ-015

from __future__ import annotations

import html
import json
from dataclasses import dataclass

from . import remote
from .engine import Report, scan
from .reporters import GRADE_COLOR, _color, _md_escape
from .rules import ERROR, WARNING


@dataclass
class BatchItem:
    target: str
    report: Report | None = None
    error: str | None = None

    @property
    def score(self) -> int:
        return self.report.score if self.report else -1


def scan_many(targets: list[str], **scan_kwargs) -> list[BatchItem]:
    items: list[BatchItem] = []
    for t in targets:
        shown = remote.redact_url(t)  # never echo user:password from a URL
        try:
            if remote.is_remote(t):
                with remote.clone(t) as path:
                    report = scan(str(path), **scan_kwargs, **remote.scan_extra(scan))
                report.root = t
            else:
                if remote.looks_like_url(t):
                    raise ValueError(remote.target_error(t))
                report = scan(t, **scan_kwargs)
            items.append(BatchItem(shown, report=report))
        except (NotADirectoryError, FileNotFoundError):
            items.append(BatchItem(shown, error=f"no such directory: {shown}"))
        except Exception as exc:  # one bad target must not stop the others
            items.append(BatchItem(shown, error=remote.redact_url(str(exc) or type(exc).__name__)))
    return items


def _sorted(items: list[BatchItem]) -> list[BatchItem]:
    return sorted(items, key=lambda i: (i.report is None, -(i.report.score if i.report else 0), i.target))


def _cats(r: Report) -> str:
    return " ".join(f"{c.key}={'-' if c.percent is None else str(c.percent) + '%'}" for c in r.categories)


def _ew(r: Report) -> tuple[int, int]:
    c = r.counts()
    return c[ERROR], c[WARNING]


def render_batch_text(items: list[BatchItem], color: bool = False) -> str:
    def paint(s: str, code: str) -> str:
        return f"\x1b[{code}m{s}\x1b[0m" if color else s

    rows = _sorted(items)
    width = max([len(i.target) for i in rows] + [6])
    lines = [paint(f"{'#':>2}  {'repo':<{width}}  {'score':>5}  grade  err  warn", "1")]
    for n, i in enumerate(rows, 1):
        if i.report is None:
            lines.append(f"{n:>2}  {i.target:<{width}}  " + paint(f"ERROR: {i.error}", "31"))
            continue
        e, w = _ew(i.report)
        code = "32" if i.report.score >= 80 else "33" if i.report.score >= 60 else "31"
        lines.append(f"{n:>2}  {i.target:<{width}}  {paint(f'{i.report.score:>5}', code)}  {i.report.grade:^5}  {e:>3}  {w:>4}")
        lines.append(" " * (width + 6) + _cats(i.report))
    ok = [i for i in rows if i.report]
    if ok:
        avg = sum(i.report.score for i in ok) / len(ok)
        lines.append(f"\n{len(ok)} scanned, {len(rows) - len(ok)} failed, average score {avg:.0f}")
    return "\n".join(lines) + "\n"


def render_batch_markdown(items: list[BatchItem]) -> str:
    lines = ["# firstglance batch summary", "",
             "| # | Repository | Score | Grade | Errors | Warnings | Categories |",
             "|---|---|---|---|---|---|---|"]
    for n, i in enumerate(_sorted(items), 1):
        t = _md_escape(i.target)
        if i.report is None:
            lines.append(f"| {n} | {t} | - | - | - | - | {_md_escape('ERROR: ' + str(i.error))} |")
            continue
        e, w = _ew(i.report)
        lines.append(f"| {n} | {t} | {i.report.score} | {i.report.grade} | {e} | {w} | {_md_escape(_cats(i.report))} |")
    return "\n".join(lines) + "\n"


def render_batch_json(items: list[BatchItem]) -> str:
    out = []
    for i in _sorted(items):
        if i.report is None:
            out.append({"target": i.target, "score": None, "grade": None, "error": i.error})
            continue
        e, w = _ew(i.report)
        out.append({
            "target": i.target, "score": i.report.score, "grade": i.report.grade, "error": None,
            "counts": i.report.counts(), "errors": e, "warnings": w,
            "categories": [{"id": c.key, "title": c.title, "score": c.percent} for c in i.report.categories],
        })
    return json.dumps(out, indent=2, ensure_ascii=False)


def render_batch_html(items: list[BatchItem]) -> str:
    esc = html.escape
    rows = []
    for n, i in enumerate(_sorted(items), 1):
        if i.report is None:
            rows.append(f'<tr class="fail"><td>{n}</td><td>{esc(i.target)}</td><td colspan="4">'
                        f'ERROR: {esc(str(i.error))}</td></tr>')
            continue
        r = i.report
        e, w = _ew(r)
        chips = "".join(
            f'<span class="chip" style="border-color:{_color(c.percent)}">{esc(c.title)} '
            f'{"-" if c.percent is None else str(c.percent) + "%"}</span>'
            for c in r.categories
        )
        gc = GRADE_COLOR.get(r.grade, "#8b949e")
        rows.append(
            f'<tr><td>{n}</td><td>{esc(i.target)}</td>'
            f'<td><b style="color:{_color(r.score)}">{r.score}</b></td>'
            f'<td><b style="color:{gc}">{esc(r.grade)}</b></td>'
            f'<td>{e} / {w}</td><td>{chips}</td></tr>'
        )
    body = "\n".join(rows)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>firstglance leaderboard</title>
<style>
body{{font:15px/1.5 system-ui,sans-serif;background:#0d1117;color:#e6edf3;margin:2rem auto;max-width:1100px;padding:0 1rem}}
table{{border-collapse:collapse;width:100%}}th,td{{padding:.5rem .6rem;border-bottom:1px solid #30363d;text-align:left;vertical-align:top}}
th{{color:#8b949e;font-weight:600}}.fail td{{color:#f85149}}
.chip{{display:inline-block;border:1px solid;border-radius:999px;padding:0 .5rem;margin:0 .25rem .25rem 0;font-size:12px}}
</style></head><body>
<h1>firstglance leaderboard</h1>
<table><thead><tr><th>#</th><th>Repository</th><th>Score</th><th>Grade</th><th>Errors / Warnings</th><th>Categories</th></tr></thead>
<tbody>
{body}
</tbody></table>
</body></html>
"""
