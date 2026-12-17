import json
import subprocess
import xml.etree.ElementTree as ET

import pytest
from conftest import GOOD_FILES

from firstglance.engine import scan
from firstglance.reporters import render_badge, render_card, render_html, render_json, render_markdown, render_sarif, render_text

pytestmark = pytest.mark.oz("OZ-002", "OZ-007", "OZ-018")

EVIL = '# <script>alert(1)</script> & "x"\n\n![<img src=x onerror=alert(1)>](missing.png)\n\n| a | b |\n'


def evil_report(make_repo):
    return scan(make_repo(dict(GOOD_FILES, **{"README.md": EVIL})))


def test_html_escapes_repository_content(make_repo):
    out = render_html(evil_report(make_repo))
    assert "<script>alert(1)" not in out
    assert "onerror=alert" not in out.replace("onerror=alert(1)&gt;", "")
    assert "&lt;script&gt;" in out or "missing.png" in out


def test_markdown_escapes_pipes_and_html(make_repo):
    out = render_markdown(evil_report(make_repo))
    for line in out.splitlines():
        if line.startswith("| 🔴") or line.startswith("| 🟠") or line.startswith("| 🔵"):
            assert line.count(" | ") + line.count("\\|") >= 3
    assert "<script>" not in out


def test_json_shape(make_repo):
    data = json.loads(render_json(scan(make_repo(GOOD_FILES))))
    assert set(data) >= {"tool", "score", "grade", "categories", "rules", "findings", "counts"}
    assert all({"id", "status", "points", "earned"} <= set(r) for r in data["rules"])


def test_sarif_shape(make_repo):
    data = json.loads(render_sarif(evil_report(make_repo)))
    run = data["runs"][0]
    ids = {r["id"] for r in run["tool"]["driver"]["rules"]}
    assert all(res["ruleId"] in ids for res in run["results"])
    assert all(res["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] for res in run["results"])


def test_svgs_are_well_formed(make_repo):
    for r in (scan(make_repo(GOOD_FILES)), evil_report(make_repo)):
        for svg in (render_badge(r), render_card(r)):
            assert ET.fromstring(svg).tag.endswith("svg")


def test_text_report_mentions_quick_wins(make_repo):
    out = render_text(evil_report(make_repo), color=False, verbose=True)
    assert "Quick wins" in out and "→" in out


def test_scan_never_runs_repository_git_config(make_repo, tmp_path):
    marker = tmp_path / "pwned"
    root = make_repo(GOOD_FILES)
    subprocess.run(["git", "-C", str(root), "config", "core.fsmonitor", f"touch {marker}; false"], check=True)
    subprocess.run(["git", "-C", str(root), "config", "core.pager", f"touch {marker}"], check=True)
    hooks = root / ".git" / "hooks"
    hooks.mkdir(exist_ok=True)
    for h in ("post-checkout", "pre-commit", "post-index-change"):
        (hooks / h).write_text(f"#!/bin/sh\ntouch {marker}\n")
        (hooks / h).chmod(0o755)
    r = scan(root)
    assert r.score == 100
    assert not marker.exists()


def test_scan_does_not_modify_repository(make_repo):
    root = make_repo(GOOD_FILES)
    before = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--ignored"], capture_output=True, text=True).stdout
    scan(root)
    after = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--ignored"], capture_output=True, text=True).stdout
    assert before == after


def test_binary_and_huge_readme_do_not_crash(make_repo):
    r = scan(make_repo(dict(GOOD_FILES, **{"README.md": b"\x00\x01\x02" * 1000})))
    assert r.readme == "README.md"
    big = "# T\n\n" + ("word " * 50 + "\n") * 40000
    r = scan(make_repo(dict(GOOD_FILES, **{"README.md": big})))
    assert r.score >= 0


def test_symlink_loop_and_unreadable(make_repo):
    root = make_repo(GOOD_FILES, use_git=False)
    try:
        (root / "loop").symlink_to(root, target_is_directory=True)
        (root / "dangling.md").symlink_to(root / "nowhere")
    except OSError:
        return
    r = scan(root)
    assert r.score == 100


def test_oz007_markdown_backticks_cannot_escape_code_span(make_repo):
    from firstglance.reporters import _md_escape

    out = _md_escape("run `npm i` then ` **bold** | x")
    assert "<code>npm i</code>" in out
    assert out.count("`") == 0 and "&#96;" in out and "\\|" in out
    r = scan(make_repo(dict(GOOD_FILES, **{"README.md": EVIL + "\n```bash\nnope-cmd --x\n```\n"})))
    md = render_markdown(r)
    for line in md.splitlines():
        if line.startswith(("| \U0001F534", "| \U0001F7E0", "| \U0001F535")):
            assert line.replace("\\|", "").count("|") == 5


def test_oz007_sarif_uri_relative_to_repo_root(make_repo):
    root = make_repo({"proj/README.md": EVIL, "proj/a b.txt": "x", "top.txt": "y"})
    r = scan(root / "proj")
    assert r.prefix == "proj/"
    data = json.loads(render_sarif(r))
    uris = [x["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] for x in data["runs"][0]["results"]]
    assert uris and all(u.startswith("proj/") or u == "proj" for u in uris)
    flat = json.loads(render_sarif(scan(root)))
    assert all(not x["locations"][0]["physicalLocation"]["artifactLocation"]["uri"].startswith("proj/proj")
               for x in flat["runs"][0]["results"])


def test_oz007_sarif_no_readme_falls_back_to_dot(make_repo):
    data = json.loads(render_sarif(scan(make_repo({"x.txt": "hi"}))))
    uris = {x["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] for x in data["runs"][0]["results"]}
    assert "README.md" not in uris and "." in uris


def test_oz011_use_color_enables_windows_vt(monkeypatch):
    import io

    from firstglance import reporters

    class TTY(io.StringIO):
        def isatty(self):
            return True

    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    monkeypatch.setattr(reporters.os, "name", "nt")
    monkeypatch.setattr(reporters, "_enable_windows_vt", lambda: False)
    assert reporters._use_color(TTY()) is False
    monkeypatch.setattr(reporters, "_enable_windows_vt", lambda: True)
    assert reporters._use_color(TTY()) is True


def test_oz018_shields_endpoint_schema(make_repo):
    from firstglance.reporters import FORMATS, GRADE_COLOR, render_shields

    report = scan(str(make_repo(GOOD_FILES)))
    data = json.loads(render_shields(report))
    assert data == {"schemaVersion": 1, "label": "first glance", "message": f"{report.score} {report.grade}",
                    "color": GRADE_COLOR[report.grade].lstrip("#")}
    assert FORMATS["shields"] is render_shields


def test_oz007_markdown_blocks_images_and_mentions(make_repo):
    readme = EVIL.split("\n\n")[0] + "\n\nSee [x](a![i](http://evil/p.png)b.md) and [y](@octocat/x.md) and [z](_u*v~w\\q.md).\n"
    r = scan(make_repo(dict(GOOD_FILES, **{"README.md": readme})))
    md = render_markdown(r)
    assert "FG201" in md or "FG2" in md
    assert "![" not in md and "@octocat" not in md
    assert "&#64;octocat" in md and "&#33;&#91;i&#93;" in md


def test_oz007_md_escape_entities():
    from firstglance.reporters import _md_escape

    out = _md_escape("[a](b) ![c] @d \\ * _ ~ `x@y` |")
    for raw in ("[", "]", "!", "@", "*", "_", "~"):
        assert raw not in out.replace("<code>", "").replace("</code>", "")
    assert "&#91;" in out and "&#93;" in out and "&#33;" in out and "&#64;" in out
    assert "<code>x&#64;y</code>" in out and "\\|" in out


def test_oz007_text_report_neutralizes_control_characters(make_repo):
    readme = "# T\n\nSee [x](a\x1b]0;PWNED\x07b.md)\n"
    r = scan(make_repo(dict(GOOD_FILES, **{"README.md": readme})))
    out = render_text(r, color=False, verbose=True)
    assert "\x1b" not in out and "\x07" not in out
    assert "\\x1b]0;PWNED\\x07" in out
    from firstglance.reporters import _term_safe

    assert _term_safe("a\nb\x9bc\x7f") == "a\nb\\x9bc\\x7f"
