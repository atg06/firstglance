import json

import pytest
from conftest import GOOD_FILES

from firstglance import batch, remote
from firstglance.batch import BatchItem, render_batch_html, render_batch_json, render_batch_markdown, render_batch_text, scan_many

pytestmark = pytest.mark.oz("OZ-015")

EVIL = "# <script>alert(1)</script> & x|y\n"


@pytest.fixture
def items(make_repo):
    good = make_repo(GOOD_FILES)
    evil = make_repo({"README.md": EVIL})
    return scan_many([str(evil), "/nonexistent/path/xyz", str(good)])


def test_scan_many_isolates_errors(items):
    assert len(items) == 3
    assert [bool(i.report) for i in items] == [True, False, True]
    assert items[1].error


def test_remote_target_is_cloned_and_scanned(make_repo, monkeypatch):
    from contextlib import contextmanager
    local = make_repo(GOOD_FILES)
    seen = []

    @contextmanager
    def fake_clone(url, timeout=120):
        seen.append(url)
        yield local

    monkeypatch.setattr(batch.remote, "clone", fake_clone)
    res = scan_many(["https://github.com/o/r", "http://github.com/o/r"])
    assert seen == ["https://github.com/o/r"]
    assert res[0].report and res[0].report.root == "https://github.com/o/r"
    assert res[1].error and not res[1].report
    assert remote.is_remote("https://github.com/o/r")


def test_ordering_by_score(items):
    data = json.loads(render_batch_json(items))
    scores = [d["score"] for d in data]
    assert scores[0] > scores[1] and scores[2] is None
    assert data[2]["error"]


def test_html_escapes_and_is_offline(items):
    out = render_batch_html(items)
    assert "<script>alert(1)" not in out
    assert "http://" not in out and "https://" not in out
    assert "<script" not in out.lower()
    assert "/nonexistent/path/xyz" in out and "First impression" in out


def test_html_escapes_target_names():
    out = render_batch_html([BatchItem('<img src=x onerror=1>', error="<b>bad</b>")])
    assert "<img" not in out and "<b>" not in out and "&lt;b&gt;" in out


def test_json_schema(items):
    data = json.loads(render_batch_json(items))
    assert isinstance(data, list) and len(data) == 3
    first = data[0]
    assert set(first) >= {"target", "score", "grade", "error", "counts", "errors", "warnings", "categories"}
    assert isinstance(first["score"], int) and first["categories"][0].keys() >= {"id", "title", "score"}


def test_markdown_table(items):
    lines = render_batch_markdown(items).splitlines()
    table = [x for x in lines if x.startswith("|")]
    assert len(table) == 2 + 3
    assert table[1].startswith("|---")
    assert all(x.count("|") - x.count("\\|") == table[0].count("|") for x in table)


def test_text_render(items):
    plain = render_batch_text(items)
    assert "\x1b[" not in plain and "ERROR" in plain and "average score" in plain
    assert "\x1b[" in render_batch_text(items, color=True)


def test_batch_url_reasons_and_redaction(make_repo):
    good = make_repo(GOOD_FILES)
    res = scan_many(["https://user:s3cret@github.com/o/r", "git@github.com:o/r.git", "ssh://h/x",
                     "/no/such/dir", str(good)])
    assert "credentials in URLs are not allowed" in res[0].error
    assert "unsupported URL: only https://github.com" in res[1].error
    assert "unsupported URL" in res[2].error
    assert res[3].error == "no such directory: /no/such/dir"
    assert res[4].report
    for render in (render_batch_text, render_batch_markdown, render_batch_json, render_batch_html):
        out = render(res)
        assert "s3cret" not in out and ("***" in out or "&#42;&#42;&#42;" in out)


def test_batch_remote_scan_ignores_repo_config(make_repo, monkeypatch):
    from contextlib import contextmanager

    local = make_repo(GOOD_FILES)
    seen = []

    @contextmanager
    def fake_clone(url, timeout=120):
        yield local

    def fake_scan(path, **kw):
        seen.append(kw)
        return scan_real(path)

    scan_real = batch.scan
    monkeypatch.setattr(batch.remote, "clone", fake_clone)
    monkeypatch.setattr(batch, "scan", fake_scan)
    scan_many(["https://github.com/o/r", str(local)])
    assert seen[0].get("use_repo_config") is False
    assert "use_repo_config" not in seen[1]
