import pytest
from conftest import GOOD_FILES

from firstglance.cli import main
from firstglance.engine import load_config, scan
from firstglance.repo import Repo

pytestmark = pytest.mark.oz("OZ-003", "OZ-010")


def cfg(make_repo, toml, name=".firstglance.toml"):
    root = make_repo({**GOOD_FILES, name: toml})
    return load_config(Repo(str(root)))


def bad(make_repo, toml, match, name=".firstglance.toml"):
    with pytest.raises(ValueError, match=match):
        cfg(make_repo, toml, name)


def test_unknown_key(make_repo):
    """OZ-003: unknown config keys are errors."""
    bad(make_repo, "x = 1\n", "unknown key 'x'")


def test_list_types(make_repo):
    """OZ-003: disable/ignore_links must be lists of strings."""
    bad(make_repo, 'disable = "FG301"\n', "disable")
    bad(make_repo, "disable = [1]\n", "disable")
    bad(make_repo, "ignore_links = [3]\n", "ignore_links")


def test_ignore_links_regex_validated(make_repo):
    """OZ-003: invalid regex fails regardless of --online."""
    bad(make_repo, 'ignore_links = ["("]\n', "invalid regex")
    assert cfg(make_repo, 'ignore_links = ["^https://x\\\\.test"]\n')["ignore_links"]


def test_fail_under_validation(make_repo):
    """OZ-003: fail_under must be an int in 0-100."""
    bad(make_repo, 'fail_under = "abc"\n', "fail_under.*integer.*'abc'")
    bad(make_repo, "fail_under = 101\n", "fail_under")
    bad(make_repo, "fail_under = -1\n", "fail_under")
    bad(make_repo, "fail_under = true\n", "fail_under")
    assert cfg(make_repo, "fail_under = 80\n")["fail_under"] == 80


def test_severity_resolution(make_repo):
    """OZ-003: severity keys by id or name, values case-insensitive."""
    c = cfg(make_repo, '[severity]\nfg301 = "ERROR"\nno-security-policy = "Info"\n')
    assert c["severity"]["FG301"] == "error"
    assert c["severity"]["FG304"] == "info"
    bad(make_repo, '[severity]\nFG301 = "fatal"\n', "severity")
    bad(make_repo, '[severity]\nFG999 = "error"\n', "unknown rule")


def test_unknown_disable_in_config(make_repo):
    """OZ-003: unknown rule/category in disable is an error."""
    bad(make_repo, 'disable = ["FG999"]\n', "unknown rule")
    bad(make_repo, 'disable = ["nope"]\n', "unknown rule")
    assert cfg(make_repo, 'disable = ["hygiene", "FG3x", "no-license"]\n')["disable"]


def test_broken_pyproject(make_repo):
    """OZ-003: broken pyproject.toml errors only if it mentions [tool.firstglance]."""
    bad(make_repo, '[tool.firstglance]\ndisable = [\n', "pyproject.toml", name="pyproject.toml")
    assert cfg(make_repo, "[project\nname=\n", name="pyproject.toml")["disable"] == []


def test_pyproject_table(make_repo):
    """OZ-003: [tool.firstglance] in pyproject is validated too."""
    bad(make_repo, "[tool.firstglance]\nbogus = 1\n", "unknown key", name="pyproject.toml")


def test_explicit_config(make_repo, tmp_path, capsys):
    """OZ-003: --config missing file and valid file."""
    root = make_repo(GOOD_FILES)
    with pytest.raises(ValueError, match="config file not found: .*nope.toml"):
        scan(str(root), config_path=str(tmp_path / "nope.toml"))
    f = tmp_path / "c.toml"
    f.write_text("fail_under = 5\n")
    assert scan(str(root), config_path=str(f)).config["fail_under"] == 5
    f.write_text("fail_under = [\n")
    assert main([str(root), "--config", str(f)]) == 2
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and err.startswith("firstglance:")
