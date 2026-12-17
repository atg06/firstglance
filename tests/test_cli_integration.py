"""OZ-013..OZ-018 wired into the CLI: baseline gate, suggest, batch/remote scan, shields output, --all-docs."""
import json
import os

import pytest
from conftest import GOOD_FILES, git, write_tree

from firstglance import cli
from firstglance.cli import main

pytestmark = pytest.mark.oz("OZ-013", "OZ-014", "OZ-015", "OZ-018", "OZ-017")

README_OK = "# Demo\n\nA demo project.\n\n## Install\n\nRun it.\n\nSee [guide](docs/guide.md).\n"


@pytest.fixture
def regressed(make_repo):
    root = make_repo({"README.md": README_OK, "docs/guide.md": "# Guide\n", "LICENSE": "MIT License\n\nPermission is hereby granted\n"})
    write_tree(root, {"README.md": README_OK.replace("docs/guide.md", "docs/missing.md")})
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "break link")
    return root


def test_baseline_text_json_and_gate(regressed, capsys):
    assert main([str(regressed), "--baseline", "HEAD~1"]) == 0
    out = capsys.readouterr().out
    assert "Since HEAD~1" in out and "regression" in out
    assert main([str(regressed), "--baseline", "HEAD~1", "-f", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    b = data["baseline"]
    assert b["delta"] == b["new_score"] - b["old_score"] == data["score"] - b["old_score"]
    assert b["regressed"] and any(f["rule"] == "FG201" for f in b["new_findings"])
    assert main([str(regressed), "--baseline", "HEAD~1", "-f", "markdown"]) == 0
    assert "\u0394 vs `HEAD~1`" in capsys.readouterr().out
    assert main([str(regressed), "--baseline", "HEAD~1", "--fail-on-regression", "-q"]) == 1
    assert main([str(regressed), "--baseline", "HEAD", "--fail-on-regression", "-q"]) == 0


def test_baseline_errors_exit_2(regressed, capsys):
    assert main([str(regressed), "--baseline", "no-such-ref"]) == 2
    assert main([str(regressed), str(regressed), "--baseline", "HEAD"]) == 2
    assert main([str(regressed), "--fail-on-regression"]) == 2
    assert main(["https://github.com/o/r", "--baseline", "HEAD"]) == 2
    capsys.readouterr()


def test_baseline_step_summary(regressed, tmp_path, monkeypatch):
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert main([str(regressed), "--baseline", "HEAD~1", "-q"]) == 0
    assert "\u0394 vs `HEAD~1`" in summary.read_text(encoding="utf-8")


def test_batch_table_outputs_and_gates(make_repo, tmp_path, capsys):
    a = make_repo(GOOD_FILES)
    b = tmp_path / "empty"
    b.mkdir()
    assert main([str(a), str(b)]) == 0
    out = capsys.readouterr().out
    assert "repo" in out and "average score" in out
    for name, needle in (("l.html", "<table"), ("s.md", "| # |"), ("l.json", '"target"')):
        assert main([str(a), str(b), "-q", "-o", str(tmp_path / name)]) == 0
        assert needle in (tmp_path / name).read_text(encoding="utf-8")
    assert main([str(a), str(b), "-q", "-o", str(tmp_path / "x.sarif")]) == 2
    assert main([str(a), str(b), "-f", "html"]) == 2
    assert main([str(a), str(b), "-q", "--fail-under", "101"]) == 1
    assert main([str(a), str(tmp_path / "missing"), "-q"]) == 1  # a failed target fails the gate
    capsys.readouterr()


def test_single_remote_target_uses_clone(make_repo, monkeypatch, capsys):
    from contextlib import contextmanager

    root = make_repo(GOOD_FILES)
    seen = []

    @contextmanager
    def fake_clone(url, timeout=120):
        seen.append(url)
        yield root

    monkeypatch.setattr(cli.remote, "clone", fake_clone)
    assert main(["https://github.com/owner/repo", "-f", "json"]) == 0
    assert seen == ["https://github.com/owner/repo"]
    assert json.loads(capsys.readouterr().out)["root"] == "https://github.com/owner/repo"


def test_all_docs_flag(make_repo, capsys):
    root = make_repo({**GOOD_FILES, "docs/other.md": "# Other\n\nSee [x](nope.md).\n"})
    assert main([str(root), "-f", "json"]) == 0
    base = json.loads(capsys.readouterr().out)
    assert main([str(root), "-f", "json", "--all-docs"]) == 0
    more = json.loads(capsys.readouterr().out)
    assert len(more["findings"]) > len(base["findings"])


def test_suggest_lists_patches_and_never_writes(make_repo, tmp_path, capsys):
    readme = GOOD_FILES["README.md"] + "\n```\nnpm install goodtool\n```\n"
    root = make_repo({**GOOD_FILES, "README.md": readme})
    before = (root / "README.md").read_bytes()
    assert main(["suggest", str(root)]) == 0
    out = capsys.readouterr().out
    assert "README.md:" in out and "FG108" in out and "--- a/README.md" in out
    patch = tmp_path / "fixes.patch"
    assert main(["suggest", str(root), "-o", str(patch)]) == 0
    text = patch.read_text(encoding="utf-8")
    assert text.startswith("--- a/README.md") and "+```" in text
    assert "--- a/README.md" not in capsys.readouterr().out
    assert (root / "README.md").read_bytes() == before
    assert not (root / "fixes.patch").exists()


def test_suggest_nothing(make_repo, capsys):
    assert main(["suggest", str(make_repo(GOOD_FILES))]) == 0
    assert capsys.readouterr().out.strip() == "No safe suggestions."


def test_shields_stdout_and_badge_json_output(make_repo, tmp_path, capsys):
    root = make_repo(GOOD_FILES)
    assert main([str(root), "-f", "shields"]) == 0
    assert json.loads(capsys.readouterr().out)["schemaVersion"] == 1
    badge, plain = tmp_path / "firstglance-badge.json", tmp_path / "report.json"
    assert main([str(root), "-q", "-o", str(badge), "-o", str(plain)]) == 0
    assert json.loads(badge.read_text())["label"] == "first glance"
    assert "findings" in json.loads(plain.read_text())


def test_rules_hides_empty_custom_category(capsys):
    assert main(["rules"]) == 0
    assert "Custom rules" not in capsys.readouterr().out
    assert os.path.exists(os.path.join(os.path.dirname(__file__), "..", "docs", "rules.md"))


# ---- GRV-17C: URL errors, -o safety, suggest, rules/explain, --all-docs limit ----

def test_bad_url_targets_report_reason_and_mask_credentials(capsys):
    cases = {
        "http://github.com/o/r": "unsupported URL: only https://github.com",
        "git@github.com:o/r.git": "unsupported URL",
        "ssh://git@github.com/o/r": "unsupported URL",
        "https://user:s3cret@github.com/o/r": "credentials in URLs are not allowed",
        "https://example.com/o/r": "unsupported URL",
    }
    for target, reason in cases.items():
        assert main([target, "-q"]) == 2
        err = capsys.readouterr().err
        assert reason in err and "no such directory" not in err and "s3cret" not in err
    assert main(["https://user:s3cret@github.com/o/r"]) == 2
    assert "https://***@github.com/o/r" in capsys.readouterr().err


def test_batch_bad_url_masked_in_all_outputs(make_repo, tmp_path, capsys):
    good = make_repo(GOOD_FILES)
    outs = [tmp_path / n for n in ("b.html", "b.json", "b.md")]
    args = [str(good), "https://user:s3cret@github.com/o/r", "/no/such/dir"]
    assert main([*args, *sum((["-o", str(o)] for o in outs), [])]) == 1
    cap = capsys.readouterr()
    assert "s3cret" not in cap.out + cap.err
    assert "no such directory: /no/such/dir" in cap.out + cap.err
    for o in outs:
        assert "s3cret" not in o.read_text(encoding="utf-8")


def test_remote_scan_ignores_repo_config(make_repo, monkeypatch, capsys):
    from contextlib import contextmanager

    root = make_repo(GOOD_FILES)
    seen = []

    @contextmanager
    def fake_clone(url, timeout=120):
        yield root

    real = cli.scan

    def spy(path, **kw):
        seen.append(kw)
        return real(path, **{k: v for k, v in kw.items() if k != "use_repo_config"})

    monkeypatch.setattr(cli.remote, "clone", fake_clone)
    monkeypatch.setattr(cli, "scan", spy)
    assert main(["https://github.com/o/r", "-q"]) == 0
    assert seen[0].get("use_repo_config") is False
    assert main([str(root), "-q"]) == 0
    assert "use_repo_config" not in seen[1]


def test_output_refuses_tracked_file_and_readme(make_repo, tmp_path, capsys):
    root = make_repo({**GOOD_FILES, "notes.json": "{}"})
    before = (root / "README.md").read_bytes()
    assert main([str(root), "-q", "-o", str(root / "README.md")]) == 2
    assert "--force" in capsys.readouterr().err
    assert (root / "README.md").read_bytes() == before
    assert main([str(root), "-q", "-o", str(root / "notes.json")]) == 2
    assert (root / "notes.json").read_text() == "{}"
    # a new file inside the repo, or any file outside it, is fine
    assert main([str(root), "-q", "-o", str(root / "new-report.json")]) == 0
    assert main([str(root), "-q", "-o", str(tmp_path / "ok.json")]) == 0
    assert main([str(root), "-q", "-o", str(root / "notes.json"), "--force"]) == 0
    assert json.loads((root / "notes.json").read_text())["score"] == 100


def test_suggest_output_refuses_readme(make_repo, tmp_path, capsys):
    readme = GOOD_FILES["README.md"] + "\n```\nnpm install goodtool\n```\n"
    root = make_repo({**GOOD_FILES, "README.md": readme})
    before = (root / "README.md").read_bytes()
    assert main(["suggest", str(root), "-o", str(root / "README.md")]) == 2
    assert (root / "README.md").read_bytes() == before
    assert main(["suggest", str(root), "-o", str(tmp_path / "fixes.patch")]) == 0


def test_suggest_missing_path_exits_2(tmp_path, capsys):
    assert main(["suggest", str(tmp_path / "nope")]) == 2
    assert "no such directory" in capsys.readouterr().err


def test_suggest_subdirectory_patch_paths_are_git_root_relative(make_repo, tmp_path, capsys):
    import subprocess

    readme = GOOD_FILES["README.md"] + "\n```\nnpm install goodtool\n```\n"
    root = make_repo({f"pkg/{k}": v for k, v in {**GOOD_FILES, "README.md": readme}.items()})
    patch = tmp_path / "fixes.patch"
    assert main(["suggest", str(root / "pkg"), "-o", str(patch)]) == 0
    text = patch.read_text(encoding="utf-8")
    assert text.startswith("--- a/pkg/README.md\n+++ b/pkg/README.md\n")
    subprocess.run(["git", "-C", str(root), "apply", "--check", str(patch)], check=True, capture_output=True)


def test_rules_and_explain_know_custom_rules(make_repo, monkeypatch, capsys):
    files = {**GOOD_FILES, ".firstglance.toml": '[[custom]]\nid = "CUS001"\ntitle = "Need a NOTICE file"\nrequire_files = ["NOTICE"]\n'}
    monkeypatch.chdir(make_repo(files))
    assert main(["rules"]) == 0
    out = capsys.readouterr().out
    assert "CUS001" in out and "Need a NOTICE file" in out
    assert main(["explain", "cus001"]) == 0
    assert "CUS001" in capsys.readouterr().out
    assert main(["explain", "CUS001"]) == 0
    capsys.readouterr()


def test_rules_with_broken_config_lists_builtins_only(make_repo, monkeypatch, capsys):
    monkeypatch.chdir(make_repo({**GOOD_FILES, ".firstglance.toml": "this is = = not toml"}))
    assert main(["rules"]) == 0
    out = capsys.readouterr().out
    assert "FG100" in out and "CUS" not in out
    assert main(["explain", "FG204"]) == 0
    capsys.readouterr()
    assert main(["explain", "CUS001"]) == 2


def test_all_docs_limit_warning(make_repo, monkeypatch, capsys):
    from firstglance import rules

    monkeypatch.setattr(rules, "MAX_ALL_DOCS", 2)
    root = make_repo({**GOOD_FILES, **{f"docs/d{i}.md": f"# D{i}\n" for i in range(4)}})
    assert main([str(root), "--all-docs"]) == 0
    assert "--all-docs checked only the first 2 Markdown files" in capsys.readouterr().out
    assert main([str(root)]) == 0
    assert "--all-docs checked only" not in capsys.readouterr().out
    assert main([str(root), "--all-docs", "-f", "json"]) == 0
    assert "--all-docs checked only" not in capsys.readouterr().out
