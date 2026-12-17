import json
import xml.etree.ElementTree as ET

import pytest
from conftest import GOOD_FILES

from firstglance.cli import main

pytestmark = pytest.mark.oz("OZ-003", "OZ-010")


def test_default_command_is_scan(make_repo, capsys, monkeypatch):
    root = make_repo(GOOD_FILES)
    monkeypatch.chdir(root)
    assert main([]) == 0
    out = capsys.readouterr().out
    assert "100/100" in out and "grade A" in out


def test_fail_under_and_fail_on(make_repo, capsys):
    files = dict(GOOD_FILES)
    files.pop("SECURITY.md")
    root = make_repo(files)
    assert main([str(root), "--fail-under", "100", "-q"]) == 1
    assert main([str(root), "--fail-under", "50", "-q"]) == 0
    assert main([str(root), "--fail-on", "warning", "-q"]) == 1
    assert main([str(root), "--fail-on", "error", "-q"]) == 0


def test_fail_under_from_config(make_repo):
    files = dict(GOOD_FILES)
    files.pop("SECURITY.md")
    files[".firstglance.toml"] = "fail_under = 100\n"
    assert main([str(make_repo(files)), "-q"]) == 1


def test_outputs_by_extension(make_repo, tmp_path, capsys):
    root = make_repo(GOOD_FILES)
    outs = {name: tmp_path / name for name in ("r.html", "r.json", "r.md", "r.sarif", "badge.svg", "score-card.svg")}
    assert main([str(root), "-q", *sum((["-o", str(p)] for p in outs.values()), [])]) == 0
    assert json.loads(outs["r.json"].read_text())["score"] == 100
    assert outs["r.html"].read_text().startswith("<!doctype html>")
    assert outs["r.md"].read_text().startswith("## firstglance: 100/100")
    assert json.loads(outs["r.sarif"].read_text())["version"] == "2.1.0"
    assert ET.fromstring(outs["badge.svg"].read_text()).tag.endswith("svg")
    card = ET.fromstring(outs["score-card.svg"].read_text())
    assert "circle" in ET.tostring(card).decode()


def test_stdout_formats(make_repo, capsys):
    root = make_repo(GOOD_FILES)
    for fmt in ("json", "markdown", "sarif", "html", "badge", "card", "text"):
        assert main([str(root), "-f", fmt]) == 0
        assert capsys.readouterr().out.strip()


def test_step_summary(make_repo, tmp_path, monkeypatch):
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    main([str(make_repo(GOOD_FILES)), "-q"])
    assert "firstglance: 100/100" in summary.read_text()


def test_missing_dir_and_bad_config(tmp_path, capsys, make_repo):
    assert main([str(tmp_path / "nope")]) == 2
    root = make_repo({".firstglance.toml": "disable = [\n"})
    assert main([str(root)]) == 2
    assert "firstglance" in capsys.readouterr().err


def test_rules_and_explain(capsys):
    assert main(["rules"]) == 0
    out = capsys.readouterr().out
    assert "FG204" in out and "install-name-mismatch" in out
    assert main(["explain", "fg204"]) == 0
    assert "Why:" in capsys.readouterr().out
    assert main(["explain", "broken-relative-link"]) == 0
    assert main(["explain", "FG999"]) == 2


def test_no_color_env(make_repo, capsys, monkeypatch):
    monkeypatch.setenv("FORCE_COLOR", "1")
    main([str(make_repo(GOOD_FILES))])
    assert "\033[" in capsys.readouterr().out
    monkeypatch.setenv("NO_COLOR", "1")
    main([str(make_repo(GOOD_FILES))])
    assert "\033[" not in capsys.readouterr().out


def test_only_and_disable_flags(make_repo):
    files = dict(GOOD_FILES)
    files.pop("SECURITY.md")
    root = make_repo(files)
    assert main([str(root), "--only", "FG301", "--fail-under", "100", "-q"]) == 0
    assert main([str(root), "--disable", "no-security-policy", "--fail-under", "100", "-q"]) == 0


def test_module_entrypoint():
    import subprocess
    import sys

    out = subprocess.run([sys.executable, "-m", "firstglance", "--version"], capture_output=True, text=True)
    assert out.returncode == 0 and out.stdout.startswith("firstglance ")


def _run(args, **kw):
    import subprocess
    import sys

    return subprocess.run([sys.executable, "-m", "firstglance", *args], capture_output=True, text=True, **kw)


def test_broken_pipe_json_and_rules(make_repo):
    """OZ-010: no traceback when stdout pipe closes early."""
    import subprocess
    import sys

    root = make_repo(GOOD_FILES)
    for args in (["-f", "json", str(root)], ["rules"], ["fix", "--dry-run", "--show", str(root)]):
        p = subprocess.Popen([sys.executable, "-m", "firstglance", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        p.stdout.read(1)
        p.stdout.close()
        err = p.stderr.read().decode()
        p.stderr.close()
        assert p.wait() == 0
        assert "Traceback" not in err and "BrokenPipe" not in err


def test_broken_pipe_in_process(monkeypatch):
    """OZ-010: BrokenPipeError inside a command returns 0."""
    from firstglance import cli

    def boom(args):
        raise BrokenPipeError

    import os

    redirected = []
    monkeypatch.setattr(os, "dup2", lambda src, dst: redirected.append((src, dst)))
    monkeypatch.setattr(cli, "_cmd_rules", boom)
    assert main(["rules"]) == 0
    assert len(redirected) == 1


def test_fix_write_errors_continue_and_exit_1(make_repo, capsys, monkeypatch):
    """OZ-010: per-file fix failures are reported, others continue, exit 1."""
    from firstglance import fixer

    root = make_repo({"README.md": "# T\n\nhello\n"})
    real = fixer.write_atomic
    calls = []

    def flaky(r, rel, content):
        calls.append(rel)
        if len(calls) == 1:
            raise PermissionError(13, "Permission denied")
        if len(calls) == 2:
            raise ValueError(f"refusing to write outside the repository: {rel}")
        return real(r, rel, content)

    monkeypatch.setattr(fixer, "write_atomic", flaky)
    assert main(["fix", str(root)]) == 1
    out = capsys.readouterr().out
    assert f"  ! {calls[0]}: Permission denied" in out
    assert f"  ! {calls[1]}: refusing to write outside the repository" in out
    assert len(calls) > 2 and (root / calls[2]).exists()


def test_fix_only_unknown_target(make_repo, capsys):
    """OZ-010: unknown fix targets exit 2."""
    root = make_repo(GOOD_FILES)
    assert main(["fix", str(root), "--only", "FG999"]) == 2
    assert main(["fix", str(root), "--only", "bogus"]) == 2
    assert main(["fix", str(root), "--only", "FG301", "-n"]) == 0


def test_output_extension_validation(make_repo, tmp_path, capsys):
    """OZ-010: unknown -o extensions are rejected, .txt stays text."""
    root = make_repo(GOOD_FILES)
    assert main([str(root), "-q", "-o", str(tmp_path / "r.xyz")]) == 2
    err = capsys.readouterr().err
    assert ".html" in err and ".json" in err and not (tmp_path / "r.xyz").exists()
    assert main([str(root), "-q", "-o", str(tmp_path / "noext")]) == 2
    assert main([str(root), "-q", "-o", str(tmp_path / "r.txt")]) == 0
    assert "100/100" in (tmp_path / "r.txt").read_text()


def test_timeout_must_be_positive(make_repo, capsys):
    """OZ-010: --timeout must be a positive float."""
    import pytest

    root = make_repo(GOOD_FILES)
    for bad in ("0", "-1", "abc"):
        with pytest.raises(SystemExit) as ei:
            main([str(root), "--timeout", bad])
        assert ei.value.code == 2
    capsys.readouterr()


def test_show_prefixes_blank_lines(make_repo, capsys):
    """OZ-010: --show prefixes blank lines with the bar too."""
    root = make_repo({"README.md": "# T\n\nhello\n"})
    assert main(["fix", str(root), "-n", "--show", "--only", "license"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert "      │ " in lines  # blank line of the file kept the bar


def test_term_dumb_disables_color(make_repo, capsys, monkeypatch):
    """OZ-010: TERM=dumb turns color off even with FORCE_COLOR."""
    monkeypatch.setenv("FORCE_COLOR", "1")
    monkeypatch.setenv("TERM", "dumb")
    main([str(make_repo(GOOD_FILES))])
    assert "\033[" not in capsys.readouterr().out


def test_unknown_disable_and_only_exit_2(make_repo, capsys):
    """OZ-003: unknown rule/category in --disable/--only exits 2."""
    root = make_repo(GOOD_FILES)
    assert main([str(root), "--disable", "FG999", "-q"]) == 2
    assert main([str(root), "--only", "nonsense", "-q"]) == 2
    assert main([str(root), "--only", "hygiene", "-q"]) == 0
    assert "unknown rule" in capsys.readouterr().err


def test_no_rules_ran_line(make_repo, capsys):
    """OZ-003: when every rule is disabled, text output says so."""
    root = make_repo(GOOD_FILES)
    cats = ",".join(["first-impression", "accuracy", "community", "hygiene", "metadata"])
    assert main([str(root), "--disable", cats]) == 0
    assert "no rules ran" in capsys.readouterr().out


def test_missing_config_file_message(make_repo, tmp_path, capsys):
    """OZ-003: --config pointing at a missing file says so."""
    assert main([str(make_repo(GOOD_FILES)), "--config", str(tmp_path / "nope.toml")]) == 2
    assert "config file not found" in capsys.readouterr().err


def test_oz010_cli_prints_license_skipped_line_in_dry_run(make_repo, capsys):
    root = make_repo({"pyproject.toml": '[project]\nname = "t"\nversion = "1"\nlicense = "GPL-3.0-only"\n',
                      "src/t/__init__.py": "x = 1\n"})
    assert main(["fix", str(root), "--only", "license", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "  - LICENSE skipped: manifest declares GPL-3.0-only; add the official text" in out
    assert not (root / "LICENSE").exists()
