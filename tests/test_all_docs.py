import pytest
from conftest import GOOD_FILES, findings, status

from firstglance.engine import scan

pytestmark = pytest.mark.oz("OZ-017")

GUIDE = """# Guide

See [missing](nope.md), [case](../license), [anchor](../README.md#no-such) and [ok](../README.md#usage).

![img](img/none.png)
"""


def files(**extra):
    return {**GOOD_FILES, "docs/guide.md": GUIDE, **extra}


def test_off_by_default(make_repo):
    """OZ-017: other Markdown files are ignored unless all_docs is set."""
    rep = scan(str(make_repo(files())))
    for rid in ("FG201", "FG202", "FG203"):
        assert status(rep, rid) == "pass"


def test_on_reports_per_file_path_and_line(make_repo):
    """OZ-017: findings carry the doc's own path and line; links resolve from its directory."""
    rep = scan(str(make_repo(files())), all_docs=True)
    f201 = {(f.path, f.line) for f in findings(rep, "FG201")}
    assert f201 == {("docs/guide.md", 3), ("docs/guide.md", 5)}
    assert [(f.path, f.line) for f in findings(rep, "FG202")] == [("docs/guide.md", 3)]
    assert [(f.path, f.line) for f in findings(rep, "FG203")] == [("docs/guide.md", 3)]


def test_skips_vendored_changelog_and_templates(make_repo):
    """OZ-017: node_modules, vendor, CHANGELOG* and issue templates are not scanned."""
    bad = "# x\n[a](gone.md)\n"
    root = make_repo(files(**{"node_modules/p/README.md": bad, "vendor/v/doc.md": bad, "CHANGELOG-old.md": bad,
                              ".github/ISSUE_TEMPLATE/x.md": bad, "docs/guide.md": "# ok\n"}))
    assert status(scan(str(root), all_docs=True), "FG201") == "pass"


def test_readme_still_checked_once(make_repo):
    """OZ-017: the README is not scanned twice."""
    readme = GOOD_FILES["README.md"] + "\n[x](gone.md)\n"
    rep = scan(str(make_repo({**GOOD_FILES, "README.md": readme})), all_docs=True)
    assert len(findings(rep, "FG201")) == 1


def test_config_all_docs(make_repo):
    """OZ-017: `all_docs = true` in the config works; the argument overrides it."""
    root = make_repo(files(**{".firstglance.toml": "all_docs = true\n"}))
    assert status(scan(str(root)), "FG201") == "fail"
    assert status(scan(str(root), all_docs=False), "FG201") == "pass"
    assert status(scan(str(make_repo(files(**{".firstglance.toml": "all_docs = false\n"}))), all_docs=True),
                  "FG201") == "fail"


def test_oversized_doc_skipped(make_repo):
    """OZ-017: documents above 2 MB are skipped."""
    big = "[a](gone.md)\n" + "x" * 2_100_000
    root = make_repo(files(**{"docs/big.md": big, "docs/guide.md": "# ok\n"}))
    assert status(scan(str(root), all_docs=True), "FG201") == "pass"


SITE_MARKERS = ["mkdocs.yml", "mkdocs.yaml", "docusaurus.config.js", "docusaurus.config.ts", "astro.config.mjs",
                "_config.yml", "book.toml", "docs/.vitepress/config.ts", "docs/.vuepress/config.js"]
SITE_GUIDE = """# Guide {#top-guide}

## Setup { #setup-id }

See [root](/config/x.md), [route](../api/intro), [html](other.html), [html anchor](other.html#a),
[custom](#setup-id), [custom2](#top-guide), [other file](page.md#page-id), [real](gone.md), [bad](#nope).
"""
SITE_PAGE = "# Page {#page-id}\n"


@pytest.mark.parametrize("marker", SITE_MARKERS)
def test_docs_site_relaxes_site_routes_and_custom_anchors(make_repo, marker):
    """OZ-017: in a doc-site repo, root-relative, extensionless, .html links and {#id} anchors are not findings."""
    root = make_repo({**GOOD_FILES, "docs/guide.md": SITE_GUIDE, "docs/page.md": SITE_PAGE, marker: "x\n"})
    rep = scan(str(root), all_docs=True)
    assert [f.message.split(": ")[-1] for f in findings(rep, "FG201")] == ["gone.md"]
    assert [f.message for f in findings(rep, "FG203")] == ["Anchor '#nope' not found."]


def test_without_site_marker_everything_is_checked(make_repo):
    root = make_repo({**GOOD_FILES, "docs/guide.md": SITE_GUIDE, "docs/page.md": SITE_PAGE})
    rep = scan(str(root), all_docs=True)
    assert len(findings(rep, "FG201")) == 4
    assert len(findings(rep, "FG203")) >= 3  # custom ids are not GitHub anchors


def test_docs_site_does_not_change_readme_behaviour(make_repo):
    readme = GOOD_FILES["README.md"] + "\n[root](/config/x.md) [h](a.html) [r](guide/intro)\n"
    root = make_repo({**GOOD_FILES, "README.md": readme, "mkdocs.yml": "site_name: x\n"})
    assert len(findings(scan(str(root)), "FG201")) == 3
