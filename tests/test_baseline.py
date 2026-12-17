import subprocess

import pytest
from conftest import git, write_tree

from firstglance import baseline
from firstglance.baseline import Delta, compare, render_delta_markdown, render_delta_text, scan_ref
from firstglance.engine import scan

pytestmark = pytest.mark.oz("OZ-013")

LICENSE = "MIT License\n\nPermission is hereby granted, free of charge, to any person obtaining a copy\n"
README_OK = "# Demo\n\nA demo project.\n\n## Install\n\nRun it.\n\nSee [guide](docs/guide.md).\n"
README_BAD = README_OK.replace("docs/guide.md", "docs/missing.md")


def commit(root, msg):
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", msg)


@pytest.fixture
def two_commits(make_repo):
    root = make_repo({"README.md": README_OK, "docs/guide.md": "# Guide\n", "LICENSE": LICENSE})
    (root / "LICENSE").unlink()
    write_tree(root, {"README.md": README_BAD})
    commit(root, "worse")
    # HEAD has no LICENSE and a broken link; HEAD~1 had a LICENSE and a good link
    return root


def ids(items):
    return {f[0] for f in items}


def test_ref_vs_worktree_delta(two_commits):
    root = two_commits
    old = scan_ref(str(root), "HEAD~1")
    new = scan(str(root))
    d = compare(old, new)
    assert d.score_delta == new.score - old.score < 0
    assert "FG201" in ids(d.new_findings)
    assert "FG301" in ids(d.new_findings)
    assert d.regressed
    back = compare(new, old)
    assert "FG301" in ids(back.fixed_findings)
    assert "FG201" in ids(back.fixed_findings)
    assert back.score_delta > 0 and not back.regressed


def test_scan_ref_ignores_worktree(two_commits):
    root = two_commits
    write_tree(root, {"LICENSE": LICENSE})  # untracked-in-HEAD change
    rep = scan_ref(str(root), "HEAD")
    assert "FG301" in ids((r.rule.id, "", "", None, None) for r in rep.results if r.findings)


def test_unknown_ref(two_commits):
    with pytest.raises(ValueError, match="unknown git ref: nope"):
        scan_ref(str(two_commits), "nope")
    with pytest.raises(ValueError, match="unknown git ref"):
        scan_ref(str(two_commits), "--output=x")


def test_subdirectory_scan(make_repo):
    root = make_repo({"pkg/README.md": README_OK, "pkg/docs/guide.md": "# G\n", "README.md": "# Top\n"})
    write_tree(root, {"pkg/README.md": README_BAD})
    commit(root, "break")
    old = scan_ref(str(root / "pkg"), "HEAD~1")
    new = scan(str(root / "pkg"))
    assert old.readme and new.readme
    d = compare(old, new)
    assert "FG201" in ids(d.new_findings)
    assert old.root.endswith("pkg")


def test_subdirectory_missing_at_ref(make_repo):
    root = make_repo({"README.md": "# Top\n"})
    write_tree(root, {"pkg/README.md": README_OK})
    commit(root, "add pkg")
    rep = scan_ref(str(root / "pkg"), "HEAD~1")
    assert rep.readme is None


def test_ref_without_readme(make_repo):
    root = make_repo({"main.py": "print(1)\n"})
    write_tree(root, {"README.md": README_OK, "LICENSE": LICENSE, "docs/guide.md": "# G\n"})
    commit(root, "add docs")
    old = scan_ref(str(root), "HEAD~1")
    assert old.readme is None
    d = compare(old, scan(str(root)))
    assert d.score_delta > 0
    assert "FG301" in ids(d.fixed_findings)
    assert "FG100" in ids(d.fixed_findings)


def test_line_shift_is_not_new(make_repo):
    root = make_repo({"README.md": README_BAD, "docs/guide.md": "# G\n", "LICENSE": LICENSE})
    write_tree(root, {"README.md": "# Demo\n\nextra\n\nlines\n\nhere\n" + README_BAD.split("\n", 1)[1]})
    commit(root, "shift")
    old = scan_ref(str(root), "HEAD~1")
    new = scan(str(root))
    lines_old = [f.line for _, f in old.findings if f.rule == "FG201"]
    lines_new = [f.line for _, f in new.findings if f.rule == "FG201"]
    assert lines_old and lines_new and lines_old != lines_new
    d = compare(old, new)
    assert "FG201" not in ids(d.new_findings)
    assert "FG201" not in ids(d.fixed_findings)


def test_tempdir_removed(two_commits, tmp_path, monkeypatch):
    base = tmp_path / "tmpbase"
    base.mkdir()
    monkeypatch.setattr(baseline.tempfile, "tempdir", str(base))
    scan_ref(str(two_commits), "HEAD~1")
    assert list(base.iterdir()) == []
    with pytest.raises(ValueError):
        scan_ref(str(two_commits), "missing")
    assert list(base.iterdir()) == []

    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(baseline, "scan", boom)
    with pytest.raises(RuntimeError):
        scan_ref(str(two_commits), "HEAD~1")
    assert list(base.iterdir()) == []


def test_unsafe_tree_paths_rejected():
    for bad in ("../evil.txt", "/abs/evil.txt", "a/../../evil.txt", "C:/evil.txt", "a//b.txt"):
        with pytest.raises(ValueError):
            baseline._safe_rel(bad)
    assert str(baseline._safe_rel("ok/file.txt")) == "ok/file.txt"


def test_number_normalized_in_finding_identity():
    from types import SimpleNamespace as NS

    def rep(msg, score):
        f = NS(rule="FG107", severity="warning", message=msg, path="README.md", line=3)
        return NS(findings=[(NS(id="FG107"), f)], score=score, root="/x")

    d = compare(rep("README is short (~15 characters)", 63), rep("README is short (~31 characters)", 75))
    assert not d.new_findings and not d.fixed_findings
    assert not d.regressed
    d2 = compare(rep("20 blocks without language", 80), rep("10 blocks without language", 80))
    assert not d2.new_findings and not d2.fixed_findings


def test_regression_definition_error_not_warning():
    warn = [("FG107", "warning", "w", "README.md", 1)]
    err = [("FG201", "error", "e", "README.md", 1)]
    assert not compare_with(80, 85, warn).regressed
    assert compare_with(80, 85, err).regressed
    assert compare_with(80, 70, []).regressed
    assert not compare_with(80, 80, [("FG900", "info", "i", None, None)]).regressed


def compare_with(old_score, new_score, added):
    from types import SimpleNamespace as NS

    def rep(score, items):
        return NS(findings=[(NS(id=i[0]), NS(rule=i[0], severity=i[1], message=i[2], path=i[3], line=i[4])) for i in items],
                  score=score, root="")

    return compare(rep(old_score, []), rep(new_score, added))


def test_export_ignore_does_not_change_baseline(make_repo):
    root = make_repo({"README.md": README_OK, "docs/guide.md": "# Guide\n", "LICENSE": LICENSE,
                      ".gitattributes": "LICENSE export-ignore\n"})
    old = scan_ref(str(root), "HEAD")
    d = compare(old, scan(str(root)))
    assert d.score_delta == 0 and not d.new_findings and not d.fixed_findings and not d.regressed


def test_scan_ref_skips_symlinks_and_submodules(make_repo, tmp_path):
    root = make_repo({"README.md": README_OK, "docs/guide.md": "# Guide\n", "LICENSE": LICENSE})
    try:
        (root / "link.md").symlink_to("/etc/passwd")
    except OSError:
        pytest.skip("no symlinks")
    git(root, "add", "-A")
    sha = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    git(root, "update-index", "--add", "--cacheinfo", f"160000,{sha},sub")
    commit(root, "link and submodule")
    seen = {}

    def fake_scan(path, **kw):
        seen["files"] = sorted(p.relative_to(path).as_posix() for p in __import__("pathlib").Path(path).rglob("*") if p.is_file() or p.is_symlink())
        return scan(path, **kw)

    import pytest as _p
    mp = _p.MonkeyPatch()
    mp.setattr(baseline, "scan", fake_scan)
    try:
        scan_ref(str(root), "HEAD")
    finally:
        mp.undo()
    assert "README.md" in seen["files"] and "link.md" not in seen["files"]
    assert not any(f.startswith("sub") for f in seen["files"])


def test_shallow_clone_hint(make_repo, tmp_path):
    root = make_repo({"README.md": README_OK})
    write_tree(root, {"a.txt": "1"})
    commit(root, "second")
    shallow = tmp_path / "shallow"
    subprocess.run(["git", "clone", "-q", "--depth", "1", root.as_uri(), str(shallow)], check=True, capture_output=True)
    with pytest.raises(ValueError, match=r"unknown git ref: HEAD~1 \(this is a shallow clone; fetch more history, e\.g\. actions/checkout with fetch-depth: 0\)"):
        scan_ref(str(shallow), "HEAD~1")
    with pytest.raises(ValueError) as e:
        scan_ref(str(root), "HEAD~9")
    assert "shallow" not in str(e.value)


def test_delta_markdown_escapes_repository_text():
    f = [("FG201", "error", "Link target does not exist: a![i](http://evil/p.png)b.md @octocat", "README.md", 3)]
    md = render_delta_markdown(Delta(80, 70, -10, f, f, True))
    assert "![" not in md and "@octocat" not in md and "[i]" not in md
    assert "&#64;octocat" in md and "&#33;&#91;i&#93;" in md


def test_delta_text_escapes_control_characters():
    f = [("FG201", "error", "bad \x1b]0;PWNED\x07 target", "R\x1bE.md", 1)]
    txt = render_delta_text(Delta(80, 70, -10, f, [], True))
    assert "\x1b" not in txt.replace("\\x1b", "") and "\x07" not in txt
    assert "\\x1b]0;PWNED\\x07" in txt


def test_render(two_commits):
    root = two_commits
    d = compare(scan_ref(str(root), "HEAD~1"), scan(str(root)))
    txt = render_delta_text(d)
    assert txt.startswith(f"Score {d.old_score} \u2192 {d.new_score} ({d.score_delta:+d})")
    assert "FG301" in txt
    md = render_delta_markdown(d)
    assert md.startswith("**Score") and "FG201" in md


def test_render_truncates_and_empty():
    many = [("FG201", "error", f"broken {i}", "README.md", i) for i in range(30)]
    d = Delta(80, 70, -10, many, [], True)
    txt = render_delta_text(d)
    assert "... and 10 more" in txt
    assert len(txt.splitlines()) <= 25
    assert "... and 10 more" in render_delta_markdown(d)
    same = Delta(80, 80, 0)
    assert not same.regressed
    assert "No change" in render_delta_text(same)
