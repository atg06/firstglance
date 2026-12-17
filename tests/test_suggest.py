"""OZ-014: confident README fix suggestions and the unified diff that applies them."""
import os
import subprocess

import pytest
from conftest import GOOD_FILES, findings, git

from firstglance.engine import scan
from firstglance.repo import Repo
from firstglance.suggest import Suggestion, suggest, to_patch

pytestmark = pytest.mark.oz("OZ-014")

NO_FENCE_LANG = "```\n"


def readme_with(extra: str, base: str | None = None) -> str:
    base = base if base is not None else GOOD_FILES["README.md"]
    return base + "\n" + extra


def snapshot(root):
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d != ".git"]
        for f in filenames:
            p = os.path.join(dirpath, f)
            out[os.path.relpath(p, root)] = open(p, "rb").read()
    return out


def build(make_repo, readme: str, extra: dict | None = None, readme_bytes: bytes | None = None):
    files = dict(GOOD_FILES)
    files["README.md"] = readme
    files.update(extra or {})
    root = make_repo(files)
    if readme_bytes is not None:
        (root / "README.md").write_bytes(readme_bytes)
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "crlf")
    return root


def run(root):
    report = scan(root)
    repo = Repo(root)
    return report, repo, suggest(report, repo)


def apply_patch(root, patch: str):
    """git apply --check, then apply for real; returns after applying."""
    pf = root.parent / (root.name + ".patch")
    pf.write_bytes(patch.encode("utf-8"))
    chk = subprocess.run(["git", "-C", str(root), "apply", "--check", str(pf)], capture_output=True, text=True)
    assert chk.returncode == 0, chk.stderr
    subprocess.run(["git", "-C", str(root), "apply", str(pf)], check=True, capture_output=True)


def fixed_ok(root, rule_id, expect_rule_ids=None):
    report, repo, sugg = run(root)
    assert findings(report, rule_id), f"fixture has no {rule_id} finding"
    assert sugg, "no suggestion produced"
    patch = to_patch(sugg, repo)
    assert patch.startswith("--- a/README.md\n+++ b/README.md\n")
    apply_patch(root, patch)
    after = scan(root)
    from conftest import status
    assert status(after, rule_id) in ("pass", "n/a")
    return sugg


def test_fg202_case_fix_keeps_fragment_and_applies(make_repo):
    root = build(make_repo, readme_with("See [guide](Docs/Guide.md#intro) now.\n"),
                 {"docs/guide.md": "# Intro\n"})
    report, repo, sugg = run(root)
    assert [s.rule for s in sugg] == ["FG202"]
    s = sugg[0]
    assert s.path == "README.md" and s.old.endswith("(Docs/Guide.md#intro) now.")
    assert s.new == "See [guide](docs/guide.md#intro) now." and s.reason
    fixed_ok(root, "FG202")
    assert "docs/guide.md#intro" in (root / "README.md").read_text()


def test_fg201_rename_history(make_repo):
    root = build(make_repo, readme_with("![shot](docs/old-shot.png)\n"), {"docs/old-shot.png": b"\x89PNG\r\n\x1a\n1"})
    git(root, "mv", "docs/old-shot.png", "assets/pictures-final.png") if (root / "assets").exists() else None
    (root / "assets").mkdir(exist_ok=True)
    git(root, "mv", "docs/old-shot.png", "assets/pictures-final.png")
    git(root, "commit", "-q", "-m", "rename")
    report, repo, sugg = run(root)
    assert findings(report, "FG201")
    assert len(sugg) == 1 and sugg[0].rule == "FG201"
    assert sugg[0].new == "![shot](assets/pictures-final.png)"
    assert "renamed" in sugg[0].reason
    fixed_ok(root, "FG201")


def test_fg201_rename_chain_and_dot_slash(make_repo):
    root = build(make_repo, readme_with("[x](./docs/a.md)\n"), {"docs/a.md": "# A\n"})
    git(root, "mv", "docs/a.md", "docs/b.md")
    git(root, "commit", "-q", "-m", "r1")
    git(root, "mv", "docs/b.md", "docs/reference-manual.md")
    git(root, "commit", "-q", "-m", "r2")
    _, _, sugg = run(root)
    assert sugg and sugg[0].new == "[x](./docs/reference-manual.md)"


def test_fg201_single_close_candidate(make_repo):
    root = build(make_repo, readme_with("[arch](docs/architecure.md)\n"), {"docs/architecture.md": "# Arch\n"})
    _, _, sugg = run(root)
    assert len(sugg) == 1 and sugg[0].new == "[arch](docs/architecture.md)"
    fixed_ok(root, "FG201")


def test_fg201_two_close_candidates_no_suggestion(make_repo):
    root = build(make_repo, readme_with("[g](docs/guide.md)\n"),
                 {"docs/guide1.md": "# 1\n", "docs/guide2.md": "# 2\n"})
    report, _, sugg = run(root)
    assert findings(report, "FG201")
    assert sugg == []


def test_fg201_nothing_similar_no_suggestion(make_repo):
    root = build(make_repo, readme_with("[g](zzz/qqq.md)\n"))
    report, _, sugg = run(root)
    assert findings(report, "FG201") and sugg == []


def test_fg203_closest_anchor(make_repo):
    root = build(make_repo, readme_with("Jump to [install](#instalation).\n\n## Installation\n"))
    report, repo, sugg = run(root)
    assert findings(report, "FG203")
    assert len(sugg) == 1 and sugg[0].rule == "FG203" and sugg[0].new == "Jump to [install](#installation)."
    fixed_ok(root, "FG203")


def test_fg203_anchor_in_other_file_and_ambiguous(make_repo):
    root = build(make_repo, readme_with("[a](docs/guide.md#getting-startd) [b](#usage-x)\n"),
                 {"docs/guide.md": "# Getting started\n\n## Other\n"})
    report, repo, sugg = run(root)
    assert [s.new.count("#getting-started") for s in sugg] == [1]
    assert len(sugg) == 1 and sugg[0].new.endswith("[b](#usage)")  # two fixes on one line, one change


def test_fg203_ambiguous_no_suggestion(make_repo):
    root = build(make_repo, readme_with("[t](#topic-c)\n\n## Topic a\n\n## Topic b\n"))
    report, _, sugg = run(root)
    assert findings(report, "FG203") and sugg == []


def test_fg204_install_name(make_repo):
    root = build(make_repo, GOOD_FILES["README.md"].replace("pip install goodtool", "pip install good-tool"))
    report, repo, sugg = run(root)
    assert findings(report, "FG204")
    assert len(sugg) == 1 and sugg[0].rule == "FG204"
    assert sugg[0].old == "pip install good-tool" and sugg[0].new == "pip install goodtool"
    fixed_ok(root, "FG204")


def test_fg204_keeps_version_specifier(make_repo):
    root = build(make_repo, GOOD_FILES["README.md"].replace("pip install goodtool", "python -m pip install good_tool==1.0"))
    _, _, sugg = run(root)
    assert sugg and sugg[0].new == "python -m pip install goodtool==1.0"


def test_fg204_multiple_manifest_names_no_suggestion(make_repo):
    pkg = '{"name": "a", "version": "1.0.0", "workspaces": ["packages/*"]}'
    root = make_repo({"README.md": "# a\n\nShort tool for things.\n\n```bash\nnpm install a-tool\n```\n",
                      "package.json": pkg,
                      "packages/x/package.json": '{"name": "a-tool-x", "version": "1.0.0"}',
                      "packages/y/package.json": '{"name": "a-tool-y", "version": "1.0.0"}'})
    report = scan(root)
    assert suggest(report, Repo(root)) == [] or all(s.rule != "FG204" for s in suggest(report, Repo(root)))


@pytest.mark.parametrize("link,existing", [
    ("docs/v1/guide.md", "docs/v2/guide.md"),
    ("example1.py", "example2.py"),
    ("docs/api-v1.md", "docs/api-v2.md"),
    ("docs/guide10.md", "docs/guide1.md"),
])
def test_fg201_digit_only_sibling_is_not_suggested(make_repo, link, existing):
    root = build(make_repo, readme_with(f"[x]({link})\n"), {existing: "# x\n"})
    report, _, sugg = run(root)
    assert findings(report, "FG201") and sugg == []


def test_fg201_typo_with_digits_in_name_still_suggested(make_repo):
    root = build(make_repo, readme_with("[x](docs/api-v2-refrence.md)\n"), {"docs/api-v2-reference.md": "# x\n"})
    _, _, sugg = run(root)
    assert [s.new for s in sugg] == ["[x](docs/api-v2-reference.md)"]


def test_fg203_digit_only_anchor_sibling_is_not_suggested(make_repo):
    root = build(make_repo, readme_with("See [s](#step-1).\n\n## Step 2\n"))
    report, _, sugg = run(root)
    assert findings(report, "FG203") and sugg == []


SITE_DOC = "# Guide\n\nSee [a](/config/x.md), [b](#setup-iid), [c](../api/intro), [d](x.html).\n\n## Setup {#setup-id}\n"


def test_docs_site_produces_no_suggestions_for_site_links_and_uses_custom_ids(make_repo):
    root = build(make_repo, readme_with("ok\n"),
                 {"mkdocs.yml": "site_name: x\n", "docs/guide.md": SITE_DOC, "docs/config/x.md": "# x\n"})
    report = scan(root, all_docs=True)
    repo = Repo(root)
    sugg = suggest(report, repo)
    assert [(s.path, s.new) for s in sugg if s.path == "docs/guide.md"] == [
        ("docs/guide.md", "See [a](/config/x.md), [b](#setup-id), [c](../api/intro), [d](x.html).")]
    assert not [f for f in findings(report, "FG201") if f.path == "docs/guide.md"]


def test_without_docs_site_root_links_are_still_suggested_as_before(make_repo):
    root = build(make_repo, readme_with("ok\n"), {"docs/guide.md": "[a](/config/x.md)\n", "docs/config/x.md": "# x\n"})
    report = scan(root, all_docs=True)
    assert findings(report, "FG201")


@pytest.mark.parametrize("body", [
    "go to the settings and click save", "make sure you have git installed", "python is required",
    "cd to the project folder", "git is great", "install the dependencies first", "export your data",
    "node-1: ready\nnode-2: ready", "error: file not found\nwarning: disk full", "status: all good here now",
])
def test_fg108_prose_and_logs_are_not_guessed(make_repo, body):
    from firstglance.suggest import guess_language
    assert guess_language(body) is None


@pytest.mark.parametrize("body,lang", [
    ("git clone https://x.example/y.git\ncd y && npm install", "bash"),
    ("sudo apt-get install -y foo", "bash"),
    ("python app.py --port 80", "bash"),
    ("make install", "bash"),
    ("export FOO=bar", "bash"),
    ("name: x\nversion: 1", "yaml"),
    ("services:\n  web:\n    image: nginx", "yaml"),
])
def test_fg108_real_commands_and_yaml_are_guessed(body, lang):
    from firstglance.suggest import guess_language
    assert guess_language(body) == lang


def test_fg108_fence_in_list_and_blockquote_gets_tag(make_repo):
    root = build(make_repo, readme_with("* step\n\n    ```\n    pip install goodtool\n    ```\n\n> ```\n> npm install x\n> ```\n"))
    _, _, sugg = run(root)
    assert sorted(s.new.strip() for s in sugg if s.rule == "FG108") == ["> ```bash", "```bash"]
    fixed_ok(root, "FG108")


@pytest.mark.parametrize("body,lang", [
    ("$ pip install goodtool\n$ goodtool --help", "bash"),
    ("git clone x\ncd x\nmake", "bash"),
    ('{"a": 1, "b": [1, 2]}', "json"),
    ("name: ci\non: push\njobs:\n  build:\n    runs-on: x", "yaml"),
    ('[tool.x]\nname = "a"\nlevel = 3', "toml"),
    ("import os\n\ndef main():\n    pass", "python"),
    ("const x = 1;\nfunction f() { return x; }", "js"),
])
def test_fg108_language_guess(make_repo, body, lang):
    root = build(make_repo, readme_with("```\n" + body + "\n```\n"))
    report, repo, sugg = run(root)
    assert findings(report, "FG108")
    fences = [s for s in sugg if s.rule == "FG108"]
    assert len(fences) == 1 and fences[0].old == "```" and fences[0].new == "```" + lang
    fixed_ok(root, "FG108")


@pytest.mark.parametrize("body", ["hello there\nsome output", "x = 1\n$y", "Error: failed", '{"a": 1,}', "a b c: d e"])
def test_fg108_unknown_language_no_suggestion(make_repo, body):
    root = build(make_repo, readme_with("```\n" + body + "\n```\n"))
    report, _, sugg = run(root)
    assert findings(report, "FG108")
    assert sugg == []


def test_fg108_only_opening_fence_changes(make_repo):
    root = build(make_repo, readme_with("~~~\n$ ls\n~~~\n"))
    _, repo, sugg = run(root)
    assert sugg[0].new == "~~~bash"
    patch = to_patch(sugg, repo)
    changed = [ln for ln in patch.splitlines() if ln[:1] in "+-" and not ln.startswith(("+++", "---"))]
    assert changed == ["-~~~", "+~~~bash"]


def test_combined_single_change_on_one_line(make_repo):
    root = build(make_repo, readme_with("[a](Docs/Guide.md) and [b](docs/missing-page.md#x) [c](docs/guide.md#intro-x)\n"),
                 {"docs/guide.md": "# Intro\n", "docs/missing-pages.md": "# x\n"})
    report, repo, sugg = run(root)
    on_line = [s for s in sugg if s.line == len(open(root / "README.md").read().splitlines())]
    assert len(on_line) == 1
    assert on_line[0].rule == "FG201,FG202" or set(on_line[0].rule.split(",")) >= {"FG202"}
    apply_patch(root, to_patch(sugg, repo))
    after = scan(root)
    assert not findings(after, "FG202")


def test_crlf_endings_preserved(make_repo):
    text = readme_with("[g](Docs/Guide.md)\n\n```\n$ ls\n```\n").replace("\n", "\r\n")
    root = build(make_repo, "# placeholder\n", {"docs/guide.md": "# G\n"}, readme_bytes=text.encode())
    report, repo, sugg = run(root)
    assert {s.rule for s in sugg} == {"FG202", "FG108"}
    assert all("\r" not in s.old and "\r" not in s.new for s in sugg)
    patch = to_patch(sugg, repo)
    assert "\r\n" in patch
    apply_patch(root, patch)
    data = (root / "README.md").read_bytes()
    assert data.count(b"\r\n") == data.count(b"\n")
    assert b"docs/guide.md" in data and b"```bash\r\n" in data


def test_no_trailing_newline(make_repo):
    text = "# t\n\nSome tool that does things for people everywhere.\n\n[g](Docs/G.md)"
    root = build(make_repo, "x\n", {"docs/g.md": "# G\n"}, readme_bytes=text.encode())
    _, repo, sugg = run(root)
    patch = to_patch(sugg, repo)
    assert "\\ No newline at end of file" in patch
    apply_patch(root, patch)
    assert (root / "README.md").read_text().endswith("(docs/g.md)")


def test_suggest_and_patch_never_modify_files(make_repo):
    base = GOOD_FILES["README.md"].replace("pip install goodtool", "pip install good-tool")
    root = build(make_repo, readme_with("[g](Docs/Guide.md) [h](docs/architecure.md) [i](#instalation)\n\n```\n$ ls\n```\n"
                                        "\n## Installation\n", base),
                 {"docs/guide.md": "# G\n", "docs/architecture.md": "# A\n"})
    before = snapshot(root)
    report, repo, sugg = run(root)
    assert sugg
    patch = to_patch(sugg, repo)
    assert patch
    assert snapshot(root) == before
    assert isinstance(sugg[0], Suggestion)
    # the whole patch applies in one go and the three link rules clear
    apply_patch(root, patch)
    after = scan(root)
    for rid in ("FG201", "FG202", "FG203", "FG204", "FG108"):
        assert not findings(after, rid)


def test_no_findings_no_suggestions(make_repo):
    root = make_repo(dict(GOOD_FILES))
    report, repo, sugg = run(root)
    assert sugg == [] and to_patch(sugg, repo) == ""


def test_stale_suggestion_is_skipped(make_repo):
    root = build(make_repo, readme_with("[g](Docs/Guide.md)\n"), {"docs/guide.md": "# G\n"})
    _, repo, sugg = run(root)
    stale = [Suggestion(s.rule, s.path, s.line, "something else", s.new, s.reason) for s in sugg]
    assert to_patch(stale, repo) == ""
