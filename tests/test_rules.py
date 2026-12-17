import json

import pytest
from conftest import GOOD_FILES, GOOD_README, findings, status

from firstglance.engine import scan

pytestmark = pytest.mark.oz("OZ-002", "OZ-003", "OZ-004", "OZ-005", "OZ-006")


def with_(**changes):
    files = dict(GOOD_FILES)
    for k, v in changes.items():
        key = k.replace("__", "/").replace("_DOT_", ".")
        if v is None:
            files.pop(key, None)
        else:
            files[key] = v
    return files


def test_good_repo_scores_100(make_repo):
    r = scan(make_repo(GOOD_FILES))
    failing = [(x.rule.id, [f.message for f in x.findings]) for x in r.results if x.status == "fail"]
    assert failing == []
    assert r.score == 100 and r.grade == "A"


def test_no_readme_caps_score(make_repo):
    r = scan(make_repo(with_(README_DOT_md=None)))
    assert status(r, "FG100") == "fail"
    assert status(r, "FG102") == "n/a"
    assert r.score <= 39


def test_readme_found_in_dot_github(make_repo):
    files = with_(README_DOT_md=None)
    files[".github/README.md"] = GOOD_README.replace("](CONTRIBUTING.md)", "](../CONTRIBUTING.md)").replace("](LICENSE)", "](../LICENSE)")
    r = scan(make_repo(files))
    assert r.readme == ".github/README.md"
    assert status(r, "FG201") == "pass"


def test_no_title_and_no_pitch(make_repo):
    readme = "[![b](https://img.shields.io/x)](https://x)\n\n![logo](logo.png)\n\n## Install\n\n```bash\npip install goodtool\n```\n" * 1
    r = scan(make_repo(with_(README_DOT_md=readme, **{"logo.png": b"x"})))
    assert status(r, "FG102") == "fail"
    assert status(r, "FG103") == "fail"
    assert "logo" in findings(r, "FG103")[0].message.lower()


def test_pitch_in_centered_html_header(make_repo):
    readme = ('<p align="center"><img src="logo.svg" alt="logo"></p>\n<h1 align="center">goodtool</h1>\n'
              '<p align="center">Turn messy CSV exports into clean, typed tables in seconds.</p>\n\n' + GOOD_README.split("\n", 3)[3])
    r = scan(make_repo(with_(README_DOT_md=readme, **{"logo.svg": "<svg/>"})))
    assert status(r, "FG101") == "pass"
    assert status(r, "FG102") == "pass"


def test_visual_via_video_link(make_repo):
    readme = GOOD_README.replace("![goodtool converting a CSV](https://raw.githubusercontent.com/example/goodtool/main/docs/demo.png)",
                                 "https://github.com/user-attachments/assets/0f1e2d3c-aaaa-bbbb-cccc-1234567890ab")
    r = scan(make_repo(with_(README_DOT_md=readme)))
    assert status(r, "FG103") == "pass"


def test_no_install_no_usage(make_repo):
    readme = "# goodtool\n\ngoodtool turns messy CSV exports into clean typed tables quickly.\n\nIt is great.\n"
    r = scan(make_repo(with_(README_DOT_md=readme)))
    assert status(r, "FG104") == "fail"
    assert status(r, "FG105") == "fail"
    assert status(r, "FG107") == "fail"


def test_docs_only_repo_skips_code_rules(make_repo):
    r = scan(make_repo({"README.md": "# Awesome list\n\nA curated list of delightful things for everyone.\n", "LICENSE": "x"}))
    for rid in ("FG103", "FG104", "FG105", "FG402", "FG403"):
        assert status(r, rid) == "n/a", rid


def test_install_buried(make_repo):
    readme = GOOD_README.replace("## Install", "\n".join(f"Paragraph {i} with words." for i in range(160)) + "\n\n## Install")
    r = scan(make_repo(with_(README_DOT_md=readme)))
    assert status(r, "FG106") == "fail"


def test_code_lang_alt_heading_skip_badges(make_repo):
    badges = " ".join(f"![b{i}](https://img.shields.io/b{i})" for i in range(16))
    readme = GOOD_README.replace("## Install", "#### Install").replace("```bash", "```") + "\n![](https://example.com/x.png)\n" + badges
    r = scan(make_repo(with_(README_DOT_md=readme)))
    assert status(r, "FG108") == "fail"
    assert status(r, "FG109") == "fail"
    assert status(r, "FG110") == "fail"
    assert status(r, "FG111") == "fail"


def test_broken_and_case_links(make_repo):
    readme = GOOD_README + "\n[g](Docs/Guide.md) [m](missing.md) ![i](img/none.png) [ok](docs/guide.md)\n" \
                           "[issues](../../issues) [web](/wiki) [abs](/docs/guide.md) [q](docs/guide.md?plain=1#L3)\n"
    r = scan(make_repo(with_(README_DOT_md=readme, docs__guide_DOT_md="# Guide\n")))
    broken = {f.data["target"] for f in findings(r, "FG201")}
    assert broken == {"missing.md", "img/none.png"}
    case = findings(r, "FG202")
    assert len(case) == 1 and case[0].data["actual"] == "docs/guide.md"


def test_link_with_spaces_encoded(make_repo):
    readme = GOOD_README + "\n[s](docs/My%20File.md)\n"
    r = scan(make_repo(with_(README_DOT_md=readme, **{"docs/My File.md": "x"})))
    assert status(r, "FG201") == "pass"


def test_anchors(make_repo):
    readme = GOOD_README + "\n[a](#install) [b](#nope) [c](docs/guide.md#deep-dive) [d](docs/guide.md#missing) [e](#user-content-usage)\n"
    r = scan(make_repo(with_(README_DOT_md=readme, docs__guide_DOT_md="# Guide\n\n## Deep dive\n")))
    msgs = sorted(f.data["target"] for f in findings(r, "FG203"))
    assert msgs == ["#nope", "docs/guide.md#missing"]


def test_install_name_mismatch(make_repo):
    r = scan(make_repo(with_(README_DOT_md=GOOD_README.replace("pip install goodtool", "pip install good-tool-cli"))))
    f = findings(r, "FG204")
    assert len(f) == 1 and "goodtool" in f[0].message


def test_install_name_normalised_and_local_ok(make_repo):
    r = scan(make_repo(with_(README_DOT_md=GOOD_README.replace("pip install goodtool", "pip install GoodTool[all]"))))
    assert status(r, "FG204") == "pass"
    r = scan(make_repo(with_(README_DOT_md=GOOD_README.replace("pip install goodtool", "git clone x\ncd x\npip install -e ."))))
    assert status(r, "FG204") == "pass"


def test_install_name_npm_workspace(make_repo):
    files = {
        "README.md": "# mono\n\nA monorepo of small helpers for building things quickly.\n\n## Install\n\n```bash\nnpm i @mono/core\n```\n",
        "package.json": json.dumps({"name": "mono-root", "private": True, "workspaces": ["packages/*"]}),
        "packages/core/package.json": json.dumps({"name": "@mono/core"}),
        "packages/core/index.js": "module.exports = 1\n",
    }
    r = scan(make_repo(files))
    assert status(r, "FG204") in ("pass", "n/a")


def test_install_mismatch_not_applicable_without_manifest(make_repo):
    r = scan(make_repo(with_(pyproject_DOT_toml=None)))
    assert status(r, "FG204") == "n/a"


def test_license_mismatch(make_repo):
    files = with_(pyproject_DOT_toml=GOOD_FILES["pyproject.toml"].replace('license = "MIT"', 'license = "Apache-2.0"'))
    r = scan(make_repo(files))
    assert status(r, "FG205") == "fail"


def test_license_dual_and_classifier(make_repo):
    files = with_(LICENSE=None, **{"LICENSE-MIT": GOOD_FILES["LICENSE"], "LICENSE-APACHE": "Apache License\nVersion 2.0, January 2004\n"})
    files["pyproject.toml"] = files["pyproject.toml"].replace('license = "MIT"', 'license = "MIT OR Apache-2.0"')
    r = scan(make_repo(files))
    assert status(r, "FG205") == "pass"
    assert status(r, "FG301") == "pass"


def test_unknown_scripts(make_repo):
    readme = GOOD_README + "\n```bash\nnpm run dev\nnpm run build\nmake test\nmake nope\njust deploy\nnpm run lint --workspace a\n```\n"
    files = with_(README_DOT_md=readme, **{
        "package.json": json.dumps({"name": "goodtool-web", "private": True, "scripts": {"build": "x"}}),
        "Makefile": "test:\n\techo\n.PHONY: test\n",
        "justfile": "build:\n    echo\n",
    })
    r = scan(make_repo(files))
    msgs = " | ".join(f.message for f in findings(r, "FG206"))
    assert "'dev'" in msgs and "'nope'" in msgs and "'deploy'" in msgs
    assert "'build'" not in msgs and "lint" not in msgs and "target 'test'" not in msgs


def test_makefile_with_include_is_not_checked(make_repo):
    readme = GOOD_README + "\n```bash\nmake anything\n```\n"
    r = scan(make_repo(with_(README_DOT_md=readme, Makefile="include other.mk\n")))
    assert status(r, "FG206") in ("pass", "n/a")


def test_relative_image_on_pypi(make_repo):
    readme = GOOD_README.replace("https://raw.githubusercontent.com/example/goodtool/main/docs/demo.png", "docs/demo.png")
    r = scan(make_repo(with_(README_DOT_md=readme)))
    assert status(r, "FG207") == "fail"


@pytest.mark.parametrize("readme, expected", [
    ("# Project Title\n\nok text here for the description of things.\n", "Title is a placeholder"),
    ("# x\n\nOne Paragraph of project description goes here\n", "PurpleBooth"),
    ("# x\n\nThis project was bootstrapped with [Create React App](https://github.com/facebook/create-react-app).\n", "create-react-app"),
    ("# x\n\n[repo](https://github.com/your-username/x)\n", "Placeholder URL"),
    ("# {{ cookiecutter.project_name }}\n", "Unrendered"),
])
def test_placeholders(make_repo, readme, expected):
    r = scan(make_repo(with_(README_DOT_md=readme)))
    assert any(expected in f.message for f in findings(r, "FG208")), [f.message for f in findings(r, "FG208")]


def test_placeholder_in_code_block_is_fine(make_repo):
    readme = GOOD_README + "\n```bash\ngit clone https://github.com/your-username/goodtool\n```\n"
    r = scan(make_repo(with_(README_DOT_md=readme)))
    assert status(r, "FG208") == "pass"


@pytest.mark.parametrize("rid, key", [
    ("FG301", "LICENSE"), ("FG302", "CONTRIBUTING.md"), ("FG303", "CODE_OF_CONDUCT.md"), ("FG304", "SECURITY.md"),
    ("FG305", ".github/ISSUE_TEMPLATE/bug.yml"), ("FG306", ".github/pull_request_template.md"),
    ("FG401", ".gitignore"), ("FG402", ".github/workflows/ci.yml"), ("FG403", "tests/test_basic.py"), ("FG404", "CHANGELOG.md"),
])
def test_missing_files(make_repo, rid, key):
    files = dict(GOOD_FILES)
    files.pop(key)
    if rid == "FG302":
        files["README.md"] = files["README.md"].replace("## Contributing", "## Notes")
    r = scan(make_repo(files))
    assert status(r, rid) == "fail"


def test_community_files_in_docs_and_github(make_repo):
    files = dict(GOOD_FILES)
    files[".github/CONTRIBUTING.md"] = files.pop("CONTRIBUTING.md")
    files["docs/SECURITY.md"] = files.pop("SECURITY.md")
    files["README.md"] = files["README.md"].replace("(CONTRIBUTING.md)", "(.github/CONTRIBUTING.md)")
    r = scan(make_repo(files))
    assert status(r, "FG302") == "pass" and status(r, "FG304") == "pass"


def test_committed_junk_and_fixture_env(make_repo):
    files = dict(GOOD_FILES)
    files.update({".DS_Store": b"x", "src/__pycache__/a.pyc": b"x", ".env": "SECRET=1",
                  "tests/fixtures/.env": "X=1", ".env.example": "X=", ".gitignore": "*.log\n"})
    r = scan(make_repo(files))
    labels = sorted(f.message.split(":")[0] for f in findings(r, "FG405"))
    assert labels == [".DS_Store", ".env (may contain secrets)", "__pycache__/"]


def test_junk_rule_needs_git(make_repo):
    r = scan(make_repo(GOOD_FILES, use_git=False))
    assert status(r, "FG405") == "n/a"
    assert r.score == 100


def test_large_files(make_repo):
    r = scan(make_repo(with_(**{"data/big.bin": b"\0" * (11 * 1024 * 1024)})))
    assert status(r, "FG406") == "fail"


def test_metadata_rules(make_repo):
    r = scan(make_repo(with_(pyproject_DOT_toml='[project]\nname = "goodtool"\nversion = "1"\n')))
    for rid in ("FG501", "FG502", "FG503", "FG504", "FG505"):
        assert status(r, rid) == "fail", rid


def test_package_json_metadata(make_repo):
    files = with_(pyproject_DOT_toml=None, **{"package.json": json.dumps({
        "name": "goodtool", "description": "x", "license": "MIT", "keywords": ["a"],
        "repository": "github:example/goodtool"})})
    files["README.md"] = files["README.md"].replace("pip install goodtool", "npm install goodtool")
    r = scan(make_repo(files))
    for rid in ("FG501", "FG502", "FG503", "FG504", "FG204", "FG205"):
        assert status(r, rid) == "pass", rid


def test_cargo_workspace_inheritance(make_repo):
    files = with_(pyproject_DOT_toml=None, **{
        "Cargo.toml": '[workspace]\nmembers = ["crates/*"]\n[workspace.package]\nlicense = "MIT"\n'
                      'repository = "https://github.com/example/goodtool"\ndescription = "d"\n',
        "crates/goodtool/Cargo.toml": '[package]\nname = "goodtool"\nlicense.workspace = true\n',
        "crates/goodtool/src/lib.rs": "#[cfg(test)]\nmod t {}\n",
    })
    files["README.md"] = files["README.md"].replace("pip install goodtool", "cargo install goodtool")
    r = scan(make_repo(files))
    assert status(r, "FG204") == "pass"


def test_broken_manifest_does_not_crash(make_repo):
    r = scan(make_repo(with_(pyproject_DOT_toml="[project\nname=", **{"package.json": "{not json"})))
    assert all(x.error is None for x in r.results)


def test_disable_via_config_and_comment(make_repo):
    files = with_(SECURITY_DOT_md=None, **{".firstglance.toml": 'disable = ["FG304"]\n'})
    r = scan(make_repo(files))
    assert status(r, "FG304") == "disabled"
    files = with_(SECURITY_DOT_md=None, README_DOT_md=GOOD_README + "\n<!-- firstglance-disable FG304 -->\n")
    r = scan(make_repo(files))
    assert status(r, "FG304") == "disabled"


def test_disable_by_category_and_prefix(make_repo):
    r = scan(make_repo(GOOD_FILES), extra_disable=["community", "FG4x"])
    assert all(x.status == "disabled" for x in r.results if x.rule.category in ("community", "hygiene"))


def test_severity_override(make_repo):
    files = with_(SECURITY_DOT_md=None, **{".firstglance.toml": '[severity]\nFG304 = "info"\n'})
    r = scan(make_repo(files))
    assert findings(r, "FG304")[0].severity == "info"


def test_bad_config_raises(make_repo):
    with pytest.raises(ValueError):
        scan(make_repo(with_(**{".firstglance.toml": "disable = 'FG100'\n"})))


def test_scan_subdirectory_of_git_repo(make_repo):
    root = make_repo({"pkg/" + k: v for k, v in GOOD_FILES.items()})
    r = scan(root / "pkg")
    assert r.readme == "README.md"
    assert r.score == 100


def test_untracked_but_not_ignored_files_count(make_repo):
    root = make_repo(GOOD_FILES, commit=False)
    r = scan(root)
    assert status(r, "FG301") == "pass"


def test_gitignored_files_are_invisible(make_repo):
    files = with_(**{".gitignore": "LICENSE\n"})
    r = scan(make_repo(files, commit=False))
    assert status(r, "FG301") == "fail"


def test_rst_readme(make_repo):
    files = with_(README_DOT_md=None, **{"README.rst": "goodtool\n========\n\nClean CSVs.\n"})
    r = scan(make_repo(files))
    assert status(r, "FG100") == "n/a"  # OZ-005: non-Markdown README is not scored
    assert status(r, "FG102") == "n/a"
    fi = next(c for c in r.categories if c.key == "first-impression")
    assert fi.possible == 0


# ---------------------------------------------------------------- GRV-03


def _ctx(root, online=None):
    from firstglance.repo import Repo
    from firstglance.rules import Context

    return Context(repo=Repo(root), config={}, online=online)


def test_oz005_rst_only_first_impression_not_scored(make_repo):
    """OZ-005: README.rst-only repo -> first-impression possible == 0."""
    r = scan(make_repo({"README.rst": "t\n=\n\nx\n", "LICENSE": "MIT"}))
    assert next(c for c in r.categories if c.key == "first-impression").possible == 0


def test_oz005_binary_readme_fails_fg100(make_repo):
    """OZ-005: unreadable (binary) README.md -> FG100 fails."""
    r = scan(make_repo({"README.md": b"\x00\x01\xff\xfe\x00" * 50}))
    assert status(r, "FG100") == "fail"
    assert "could not be read as text" in findings(r, "FG100")[0].message


def test_oz006_dead_links_none_without_checked_links(make_repo):
    """OZ-006: FG601 is n/a unless a link was really checked, and when the network is down."""
    from firstglance.online import OnlineData
    from firstglance.rules import _dead

    root = make_repo(GOOD_FILES)
    assert _dead(_ctx(root, OnlineData())) is None
    assert _dead(_ctx(root, OnlineData(checked_links=3, errors=["network unavailable - link liveness not checked"]))) is None
    assert _dead(_ctx(root, OnlineData(checked_links=3))) == []
    assert _dead(_ctx(make_repo({"LICENSE": "MIT"}), OnlineData(checked_links=3))) is None


def test_oz009_org_defaults_satisfy_community_rules(make_repo):
    """OZ-009: with org defaults from the owner's .github repo FG302/FG304 pass."""
    from firstglance.online import OnlineData
    from firstglance.rules import _contrib, _security

    files = dict(GOOD_FILES)
    for k in ("CONTRIBUTING.md", "SECURITY.md"):
        files.pop(k)
    files["README.md"] = files["README.md"].replace("## Contributing", "## Notes")
    root = make_repo(files)
    assert _security(_ctx(root, OnlineData()))
    assert _contrib(_ctx(root, OnlineData()))
    od = OnlineData(org_defaults={"CONTRIBUTING.md", ".github/SECURITY.md"})
    assert _security(_ctx(root, od)) == []
    assert _contrib(_ctx(root, od)) == []


def test_oz005_slash_links_in_monorepo_subdir(make_repo):
    """GRV-03: '/LICENSE' in packages/a/README.md resolves from the git root, no false alarm."""
    files = {"LICENSE": "MIT", "packages/a/README.md": "# a\n\nA tool for things.\n\nSee [root](/LICENSE) and [self](/packages/a/x.md).\n",
             "packages/a/x.md": "# x\n"}
    root = make_repo(files)
    r = scan(root / "packages" / "a")
    assert status(r, "FG201") == "pass"
    assert status(r, "FG202") == "pass"
    from firstglance.rules import _resolve_local

    ctx = _ctx(root / "packages" / "a")
    assert _resolve_local(ctx, "/LICENSE", "") == (None, "")
    assert _resolve_local(ctx, "/packages/a/x.md", "")[0] == "x.md"


def test_oz005_slash_link_in_repo_root_still_checked(make_repo):
    readme = GOOD_README + "\n[gone](/nope.md)\n"
    r = scan(make_repo(with_(README_DOT_md=readme)))
    assert status(r, "FG201") == "fail"


def test_just_recipes_with_default_params():
    """GRV-03: justfile recipes with default parameters are recognised; assignments are not recipes."""
    from firstglance.rules import _just_recipes

    text = ('x := 1\nname := "a:b"\nbuild target="release":\n  cargo build\n'
            "serve port='8080' host=\"0.0.0.0\":\n  run\n@test +args:\n  t\nlint: build\n")
    assert _just_recipes(text) == {"build", "serve", "test", "lint"}


def test_fg203_top_and_readme_anchors_always_valid(make_repo):
    """GRV-03: #top and #readme never produce a broken-anchor warning."""
    readme = GOOD_README + "\n[up](#top) [me](#readme) [bad](#nothing-here)\n"
    r = scan(make_repo(with_(README_DOT_md=readme)))
    msgs = [f.message for f in findings(r, "FG203")]
    assert len(msgs) == 1 and "nothing-here" in msgs[0]


def test_oz006_disable_directive_in_code_is_ignored(make_repo):
    readme = GOOD_README + "\nWrite `<!-- firstglance-disable FG103 -->` to silence.\n\n" \
                           "```md\n<!-- firstglance-disable FG201 -->\n```\n"
    r = scan(make_repo(with_(README_DOT_md=readme)))
    assert not [x for x in r.results if x.status == "disabled"]


def test_oz006_real_disable_directive_still_works(make_repo):
    readme = GOOD_README + "\n<!-- firstglance-disable FG201 -->\n[m](missing.md)\n"
    r = scan(make_repo(with_(README_DOT_md=readme)))
    assert not findings(r, "FG201")


def test_oz001_monorepo_gh_route_dir_checked(make_repo):
    readme = GOOD_README + "\n[core](packages/core/README.md) [ok](packages/ok/README.md) [p](../../packages)\n"
    r = scan(make_repo(with_(README_DOT_md=readme, packages__ok__README_DOT_md="# ok\n")))
    assert {f.data["target"] for f in findings(r, "FG201")} == {"packages/core/README.md"}


def test_oz001_gh_route_without_dir_still_skipped(make_repo):
    readme = GOOD_README + "\n[w](wiki/Home) [s](security/policy)\n"
    r = scan(make_repo(with_(README_DOT_md=readme)))
    assert not findings(r, "FG201")


def test_oz001_starter_phrase_flags_placeholder(make_repo):
    readme = GOOD_README + "\nTODO: add a usage example\n"
    r = scan(make_repo(with_(README_DOT_md=readme)))
    assert findings(r, "FG208")
    r2 = scan(make_repo(with_(README_DOT_md=GOOD_README + "\nFirstGlance starter README\n")))
    assert findings(r2, "FG208")
