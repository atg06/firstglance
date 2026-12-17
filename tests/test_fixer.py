import json
import os

import pytest
from conftest import GOOD_FILES

from firstglance.cli import main
from firstglance.engine import scan
from firstglance.fixer import write_atomic

pytestmark = pytest.mark.oz("OZ-008")


def bare_python(make_repo):
    return make_repo({"pyproject.toml": '[project]\nname = "tiny"\nversion = "0.1.0"\nlicense = "BSD-3-Clause"\n',
                      "src/tiny/__init__.py": "x = 1\n"})


def snapshot(root):
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d != ".git"]
        for f in filenames:
            p = os.path.join(dirpath, f)
            out[os.path.relpath(p, root)] = open(p, "rb").read()
    return out


def test_dry_run_writes_nothing(make_repo, capsys):
    root = bare_python(make_repo)
    before = snapshot(root)
    assert main(["fix", str(root), "--dry-run", "--show"]) == 0
    assert snapshot(root) == before
    out = capsys.readouterr().out
    assert "Would create" in out and "LICENSE" in out and "│" in out


def test_fix_creates_files_and_is_idempotent(make_repo, capsys):
    root = bare_python(make_repo)
    before_score = scan(root).score
    assert main(["fix", str(root)]) == 0
    first = snapshot(root)
    for f in ("README.md", "LICENSE", "CONTRIBUTING.md", "CODE_OF_CONDUCT.md", "SECURITY.md", ".gitignore",
              ".github/workflows/ci.yml", ".github/ISSUE_TEMPLATE/bug_report.yml", ".github/pull_request_template.md",
              "CHANGELOG.md"):
        assert f in first, f
    assert scan(root).score > before_score
    capsys.readouterr()
    assert main(["fix", str(root)]) == 0
    assert "Nothing to create" in capsys.readouterr().out
    assert snapshot(root) == first


def test_license_follows_manifest_and_git_user(make_repo):
    root = bare_python(make_repo)
    main(["fix", str(root), "--only", "license"])
    text = (root / "LICENSE").read_text()
    assert text.startswith("BSD 3-Clause License") and "Test User" in text
    assert scan(root).results  # still scannable
    from firstglance.licenses import identify
    assert identify(text) == "BSD-3-Clause"


def test_explicit_license_and_author(make_repo):
    root = make_repo({"main.go": "package main\n", "go.mod": "module github.com/a/b\n"})
    main(["fix", str(root), "--only", "license,ci", "--license", "ISC", "--author", "Jane Doe"])
    assert "Jane Doe" in (root / "LICENSE").read_text()
    wf = (root / ".github/workflows/ci.yml").read_text()
    assert "go test ./..." in wf and "setup-go" in wf
    assert not (root / "README.md").exists()


def test_generated_readme_is_flagged_until_edited(make_repo):
    root = bare_python(make_repo)
    main(["fix", str(root), "--only", "readme"])
    r = scan(root)
    fg208 = next(x for x in r.results if x.rule.id == "FG208")
    assert fg208.status == "fail"
    # links in the generated README only point at files that exist or are being created
    assert "CONTRIBUTING.md" not in (root / "README.md").read_text()


def test_never_overwrites(make_repo):
    files = dict(GOOD_FILES)
    files.pop("SECURITY.md")
    root = make_repo(files)
    license_before = (root / "LICENSE").read_bytes()
    main(["fix", str(root)])
    assert (root / "LICENSE").read_bytes() == license_before
    assert (root / "SECURITY.md").exists()
    assert "github.com" not in (root / "SECURITY.md").read_text() or "advisories" in (root / "SECURITY.md").read_text()


def test_existing_differently_named_file_counts(make_repo):
    root = make_repo({"COPYING": "GNU GENERAL PUBLIC LICENSE\nVersion 3\n", "a.py": "x=1\n", "docs/CONTRIBUTING.rst": "x"})
    main(["fix", str(root)])
    assert not (root / "LICENSE").exists()
    assert not (root / "CONTRIBUTING.md").exists()


def test_node_ci_uses_lockfile_and_scripts(make_repo):
    root = make_repo({"package.json": json.dumps({"name": "x", "scripts": {"test": "vitest", "build": "tsc"}}),
                      "pnpm-lock.yaml": "", "index.ts": "export {}\n"})
    main(["fix", str(root), "--only", "ci"])
    wf = (root / ".github/workflows/ci.yml").read_text()
    assert "pnpm install --frozen-lockfile" in wf and "pnpm run build" in wf and "pnpm run test" in wf


def test_write_atomic_guards(tmp_path):
    assert write_atomic(tmp_path, "a/b.txt", "x") is True
    assert write_atomic(tmp_path, "a/b.txt", "y") is False
    assert (tmp_path / "a/b.txt").read_text() == "x"
    with pytest.raises(ValueError):
        write_atomic(tmp_path, "../escape.txt", "x")
    assert not [p for p in (tmp_path / "a").iterdir() if p.name.startswith(".firstglance-")]


def test_write_atomic_does_not_follow_dangling_symlink(tmp_path):
    target = tmp_path / "outside.txt"
    (tmp_path / "repo").mkdir()
    link = tmp_path / "repo" / "LICENSE"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("symlinks not supported")
    assert write_atomic(tmp_path / "repo", "LICENSE", "x") is False
    assert not target.exists()


def test_unknown_only_target(make_repo, capsys):
    assert main(["fix", str(bare_python(make_repo)), "--only", "nonsense"]) == 2


# ---------------------------------------------------------------- OZ-008

def _ci(make_repo, files, tmp=None):
    root = make_repo(files)
    assert main(["fix", str(root), "--only", "ci"]) == 0
    return (root / ".github/workflows/ci.yml").read_text()


PYPROJECT = '[project]\nname = "tiny"\nversion = "0.1.0"\n{extra}'


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions")
def test_oz008_file_mode_follows_umask(tmp_path):
    """OZ-008: generated files are 0o666 & ~umask, not mkstemp's 0600."""
    old = os.umask(0o022)
    try:
        assert write_atomic(tmp_path, "f.txt", "x") is True
    finally:
        os.umask(old)
    assert (tmp_path / "f.txt").stat().st_mode & 0o777 == 0o644


def test_oz008_link_failure_falls_back_to_create_if_absent(tmp_path, monkeypatch):
    """OZ-008: no os.link -> O_EXCL create; never os.replace."""
    def no_link(*a, **k):
        raise OSError("hard links unsupported")

    def no_replace(*a, **k):
        raise AssertionError("os.replace must not be used")
    monkeypatch.setattr(os, "link", no_link)
    monkeypatch.setattr(os, "replace", no_replace)
    assert write_atomic(tmp_path, "a/new.txt", "hello\n") is True
    assert (tmp_path / "a/new.txt").read_text() == "hello\n"
    assert write_atomic(tmp_path, "a/new.txt", "other") is False
    assert (tmp_path / "a/new.txt").read_text() == "hello\n"
    assert not [p for p in (tmp_path / "a").iterdir() if p.name.startswith(".firstglance-")]


def test_oz008_fallback_does_not_overwrite_file_created_meanwhile(tmp_path, monkeypatch):
    """OZ-008: target appears between the exists-check and the create -> False, content untouched."""
    real_open = os.open

    def racing_open(path, flags, *a, **k):
        if str(path).endswith("race.txt") and flags & os.O_EXCL:
            with open(path, "w") as fh:
                fh.write("theirs")
        return real_open(path, flags, *a, **k)

    def no_link(*a, **k):
        raise OSError("no links")
    monkeypatch.setattr(os, "link", no_link)
    monkeypatch.setattr(os, "open", racing_open)
    assert write_atomic(tmp_path, "race.txt", "mine") is False
    assert (tmp_path / "race.txt").read_text() == "theirs"


def test_oz008_ci_python_without_tests_or_install(make_repo):
    """OZ-008: no tests -> no pytest step; no manifest/requirements -> no install step."""
    wf = _ci(make_repo, {"tool.py": "x = 1\n"})
    assert "pytest" not in wf and "pip install -e" not in wf and "requirements" not in wf


def test_oz008_ci_python_requirements_and_tests(make_repo):
    """OZ-008: requirements.txt without pyproject is installed; tests -> pytest."""
    wf = _ci(make_repo, {"tool.py": "x = 1\n", "requirements.txt": "requests\n", "tests/test_a.py": "def test_a(): pass\n"})
    assert "pip install -r requirements.txt" in wf and "python -m pytest" in wf and "pip install -e" not in wf
    wf2 = _ci(make_repo, {"pyproject.toml": PYPROJECT.format(extra=""), "tool.py": "x = 1\n"})
    assert "pip install -e ." in wf2 and "pytest" not in wf2


@pytest.mark.parametrize("extra,expected", [
    ("", '["3.11", "3.12", "3.13"]'),
    ('requires-python = ">=3.9"\n', '["3.12", "3.13", "3.14"]'),
    ('requires-python = ">=3.13"\n', '["3.13", "3.14"]'),
    ('requires-python = ">=3.8,<3.12"\n', '["3.9", "3.10", "3.11"]'),
    ('requires-python = "~=3.10"\n', '["3.12", "3.13", "3.14"]'),
    ('requires-python = "garbage"\n', '["3.11", "3.12", "3.13"]'),
])
def test_oz008_ci_python_matrix_follows_requires_python(make_repo, extra, expected):
    """OZ-008: matrix = last three of 3.9-3.14 satisfying requires-python; default 3.11-3.13."""
    wf = _ci(make_repo, {"pyproject.toml": PYPROJECT.format(extra=extra), "tool.py": "x = 1\n"})
    assert f"python-version: {expected}" in wf


def test_oz008_ci_pnpm_version_pinned_unless_package_manager(make_repo):
    """OZ-008: pnpm/action-setup needs `version` unless package.json has packageManager."""
    base = {"name": "x", "scripts": {"test": "vitest"}}
    wf = _ci(make_repo, {"package.json": json.dumps(base), "pnpm-lock.yaml": "", "index.js": ""})
    assert "pnpm/action-setup@v4\n        with:\n          version: 10" in wf
    wf = _ci(make_repo, {"package.json": json.dumps({**base, "packageManager": "pnpm@9.1.0"}), "pnpm-lock.yaml": "",
                          "index.js": ""})
    assert "pnpm/action-setup@v4" in wf and "version: 10" not in wf


def test_oz008_ci_node_runs_only_existing_scripts(make_repo):
    """OZ-008: never call a missing script; with none, only install remains."""
    wf = _ci(make_repo, {"package.json": json.dumps({"name": "x", "scripts": {"build": "tsc"}}), "index.js": ""})
    assert "npm run build" in wf and "npm test" not in wf and "run test" not in wf and "run lint" not in wf
    wf = _ci(make_repo, {"package.json": json.dumps({"name": "x"}), "index.js": ""})
    assert "npm install" in wf and "npm test" not in wf and "npm run" not in wf


@pytest.mark.parametrize("files", [
    {"tool.py": "x=1\n"},
    {"pyproject.toml": PYPROJECT.format(extra='requires-python = ">=3.10"\n'), "tests/test_a.py": "def test_a(): pass\n",
     "package.json": json.dumps({"name": "x", "scripts": {"test": "t"}}), "pnpm-lock.yaml": "", "index.js": ""},
    {"package.json": json.dumps({"name": "x"}), "yarn.lock": "", "index.js": ""},
    {"Cargo.toml": '[package]\nname = "x"\nversion = "0.1.0"\n', "go.mod": "module x\n", "src/main.rs": "", "main.go": ""},
])
def test_oz008_generated_ci_is_valid_yaml(make_repo, files):
    """OZ-008: the generated workflow parses and has the expected shape."""
    yaml = pytest.importorskip("yaml")
    data = yaml.safe_load(_ci(make_repo, files))
    assert data["name"] == "CI" and data["jobs"]
    for job in data["jobs"].values():
        assert job["steps"] and all(isinstance(st, dict) for st in job["steps"])


def test_oz008_contributing_matches_ci(make_repo):
    """OZ-008: CONTRIBUTING does not mention requirements.txt or pytest the repo lacks."""
    root = make_repo({"pyproject.toml": PYPROJECT.format(extra=""), "tool.py": "x = 1\n"})
    main(["fix", str(root), "--only", "contributing"])
    text = (root / "CONTRIBUTING.md").read_text()
    assert "requirements.txt" not in text and "pytest" not in text and "pip install -e ." in text
    root = make_repo({"tool.py": "x = 1\n", "requirements.txt": "a\n", "tests/test_a.py": "def test_a(): pass\n"})
    main(["fix", str(root), "--only", "contributing"])
    text = (root / "CONTRIBUTING.md").read_text()
    assert "pip install -r requirements.txt" in text and "python -m pytest" in text
    root = make_repo({"tool.py": "x = 1\n"})
    main(["fix", str(root), "--only", "contributing"])
    assert "requirements.txt" not in (root / "CONTRIBUTING.md").read_text()


def test_oz008_symlinked_github_dir_outside_repo_raises(tmp_path):
    """OZ-008: a .github symlink pointing outside the repo -> ValueError, nothing written outside."""
    outside = tmp_path / "outside"
    outside.mkdir()
    repo = tmp_path / "repo"
    repo.mkdir()
    try:
        (repo / ".github").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks not supported")
    with pytest.raises(ValueError):
        write_atomic(repo, ".github/workflows/ci.yml", "x")
    assert not list(outside.iterdir())


def _lic_repo(make_repo, lic):
    return make_repo({"pyproject.toml": f'[project]\nname = "tiny"\nversion = "0.1.0"\nlicense = "{lic}"\n',
                      "src/tiny/__init__.py": "x = 1\n"})


def test_oz010_unsupported_declared_license_not_generated(make_repo, capsys):
    root = _lic_repo(make_repo, "Apache-2.0")
    assert main(["fix", str(root), "--only", "license"]) == 0
    out = capsys.readouterr().out
    assert not (root / "LICENSE").exists()
    assert "LICENSE skipped: manifest declares Apache-2.0; add the official text" in out
    assert "choosealicense.com" in out and "--license" in out


def test_oz010_unsupported_license_explicit_flag_still_works(make_repo):
    root = _lic_repo(make_repo, "Apache-2.0")
    main(["fix", str(root), "--only", "license", "--license", "ISC"])
    assert (root / "LICENSE").read_text().startswith("ISC License")


def test_oz010_choice_is_deterministic_in_supported_order(make_repo):
    from firstglance.engine import scan as _scan
    from firstglance.fixer import plan
    from firstglance.repo import Repo
    root = _lic_repo(make_repo, "ISC OR MIT")
    for _ in range(5):
        pf = plan(_scan(root), Repo(root), only={"FG301"})
        assert pf[0].content.startswith("MIT License")


def test_oz010_no_manifest_license_defaults_to_mit_with_note(make_repo):
    root = make_repo({"src/tiny/__init__.py": "x = 1\n", "pyproject.toml": '[project]\nname = "tiny"\nversion = "0.1.0"\n'})
    from firstglance.fixer import plan
    from firstglance.repo import Repo
    pf = plan(scan(root), Repo(root), only={"FG301"})
    assert pf[0].content.startswith("MIT License") and "default" in pf[0].note
    assert not pf.skipped


def test_oz010_starter_readme_has_todo_usage_line(make_repo):
    root = bare_python(make_repo)
    main(["fix", str(root), "--only", "readme"])
    text = (root / "README.md").read_text()
    assert "## Usage\n\nTODO: add a usage example.\n\n```" in text


def test_oz008_ci_without_origin_has_no_push_branch_filter(make_repo):
    wf = _ci(make_repo, {"pyproject.toml": PYPROJECT.format(extra=""), "src/tiny/__init__.py": "x = 1\n"})
    assert "on:\n  push:\n  pull_request:" in wf
    assert "branches" not in wf


def test_oz008_ci_with_origin_head_pins_branch(make_repo):
    import subprocess
    root = make_repo({"pyproject.toml": PYPROJECT.format(extra=""), "src/tiny/__init__.py": "x = 1\n"})
    subprocess.run(["git", "-C", str(root), "update-ref", "refs/remotes/origin/trunk", "HEAD"], check=True)
    subprocess.run(["git", "-C", str(root), "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk"],
                   check=True)
    assert main(["fix", str(root), "--only", "ci"]) == 0
    assert "branches: [trunk]" in (root / ".github/workflows/ci.yml").read_text()
