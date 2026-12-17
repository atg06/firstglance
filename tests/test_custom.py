import pytest
from conftest import GOOD_FILES, findings, status

from firstglance.engine import load_config, scan
from firstglance.repo import Repo

pytestmark = pytest.mark.oz("OZ-016")


def toml_repo(make_repo, toml):
    return make_repo({**GOOD_FILES, ".firstglance.toml": toml})


def run(make_repo, toml, **kw):
    return scan(str(toml_repo(make_repo, toml)), **kw)


def rule(cid, key, value, extra=""):
    return f'[[custom]]\nid = "{cid}"\ntitle = "Check {cid}"\n{key} = {value}\n{extra}'


def test_require_files_pass_fail(make_repo):
    """OZ-016: require_files needs every glob to match something."""
    assert status(run(make_repo, rule("CUS001", "require_files", '["LICENSE", "docs/*.png"]')), "CUS001") == "pass"
    rep = run(make_repo, rule("CUS001", "require_files", '["LICENSE", "NOTICE", "docs/**/*.svg"]'))
    assert status(rep, "CUS001") == "fail"
    assert len(findings(rep, "CUS001")) == 2


def test_forbid_files_pass_fail(make_repo):
    """OZ-016: forbid_files reports each matching file."""
    assert status(run(make_repo, rule("CUS002", "forbid_files", '["*.exe"]')), "CUS002") == "pass"
    root = make_repo({**GOOD_FILES, "bin/a.exe": "x", ".firstglance.toml": rule("CUS002", "forbid_files", '["*.exe"]')})
    rep = scan(str(root))
    assert status(rep, "CUS002") == "fail"
    assert findings(rep, "CUS002")[0].path == "bin/a.exe"


def test_readme_must_match(make_repo):
    """OZ-016: readme_must_match is a regex search over the README."""
    assert status(run(make_repo, rule("CUS003", "readme_must_match", "'pip install \\w+'")), "CUS003") == "pass"
    assert status(run(make_repo, rule("CUS003", "readme_must_match", "'npm install'")), "CUS003") == "fail"


def test_readme_must_not_match(make_repo):
    """OZ-016: readme_must_not_match fails with the matching line."""
    assert status(run(make_repo, rule("CUS004", "readme_must_not_match", "'TODO'")), "CUS004") == "pass"
    rep = run(make_repo, rule("CUS004", "readme_must_not_match", "'^## Usage'"))
    f = findings(rep, "CUS004")[0]
    assert status(rep, "CUS004") == "fail" and f.path == "README.md" and f.line == 19


def test_require_sections(make_repo):
    """OZ-016: sections match case-insensitively, by containment."""
    assert status(run(make_repo, rule("CUS005", "require_sections", '["install", "USAGE", "contrib"]')), "CUS005") == "pass"
    rep = run(make_repo, rule("CUS005", "require_sections", '["Install", "Roadmap"]'))
    assert [f.message for f in findings(rep, "CUS005")] == ["README has no heading containing 'Roadmap'."]


def test_category_only_visible_with_definitions(make_repo):
    """OZ-016: the custom category only counts when a custom rule exists."""
    assert "custom" not in [c.key for c in scan(str(make_repo(GOOD_FILES))).categories]
    rep = run(make_repo, rule("CUS001", "require_files", '["NOPE"]'))
    cat = next(c for c in rep.categories if c.key == "custom")
    assert cat.possible == 5 and cat.earned == 0 and cat.weight == 10


def test_disable_only_and_severity(make_repo):
    """OZ-016: disable, --only and severity overrides know CUS ids."""
    base = rule("CUS001", "require_files", '["NOPE"]')
    assert status(run(make_repo, base), "CUS001") == "fail"
    top = 'disable = ["CUS001"]\n'
    # top-level keys must precede the [[custom]] tables in TOML
    assert status(run(make_repo, top + base), "CUS001") == "disabled"
    assert status(run(make_repo, base, extra_disable=["cus001"]), "CUS001") == "disabled"
    assert status(run(make_repo, base, extra_disable=["custom"]), "CUS001") == "disabled"
    rep = run(make_repo, base, only=["CUS001"])
    assert status(rep, "CUS001") == "fail" and status(rep, "FG301") == "disabled"
    rep = run(make_repo, '[severity]\nCUS001 = "info"\n' + base)
    assert findings(rep, "CUS001")[0].severity == "info"
    rep = run(make_repo, base + 'severity = "error"\npoints = 20\n')
    assert findings(rep, "CUS001")[0].severity == "error"
    assert next(r for r in rep.results if r.rule.id == "CUS001").rule.points == 20


def test_unknown_cus_id_in_disable_is_error(make_repo):
    """OZ-016: a CUS id that is not defined stays an error."""
    with pytest.raises(ValueError, match="unknown rule"):
        run(make_repo, 'disable = ["CUS009"]\n')


@pytest.mark.parametrize("toml, match", [
    ('[[custom]]\ntitle = "t"\nrequire_files = ["a"]\n', "'id' is required"),
    ('[[custom]]\nid = "FG999"\ntitle = "t"\nrequire_files = ["a"]\n', "CUS001"),
    ('[[custom]]\nid = "CUS12345"\ntitle = "t"\nrequire_files = ["a"]\n', "'id'"),
    ('[[custom]]\nid = "CUS001"\nrequire_files = ["a"]\n', "'title' is required"),
    ('[[custom]]\nid = "CUS001"\ntitle = "t"\n', "exactly one check key"),
    ('[[custom]]\nid = "CUS001"\ntitle = "t"\nrequire_files = ["a"]\nforbid_files = ["b"]\n', "exactly one check key"),
    ('[[custom]]\nid = "CUS001"\ntitle = "t"\nrequire_files = []\n', "non-empty list"),
    ('[[custom]]\nid = "CUS001"\ntitle = "t"\nrequire_files = "a"\n', "non-empty list"),
    ('[[custom]]\nid = "CUS001"\ntitle = "t"\nrequire_sections = [1]\n', "non-empty list"),
    ('[[custom]]\nid = "CUS001"\ntitle = "t"\nreadme_must_match = "("\n', "invalid regex"),
    ('[[custom]]\nid = "CUS001"\ntitle = "t"\nreadme_must_not_match = 3\n', "regex string"),
    ('[[custom]]\nid = "CUS001"\ntitle = "t"\nrequire_files = ["a"]\nseverity = "bad"\n', "severity"),
    ('[[custom]]\nid = "CUS001"\ntitle = "t"\nrequire_files = ["a"]\npoints = 0\n', "points"),
    ('[[custom]]\nid = "CUS001"\ntitle = "t"\nrequire_files = ["a"]\npoints = 51\n', "points"),
    ('[[custom]]\nid = "CUS001"\ntitle = "t"\nrequire_files = ["a"]\npoints = true\n', "points"),
    ('[[custom]]\nid = "CUS001"\ntitle = "t"\nrequire_files = ["a"]\nfix = 3\n', "'fix'"),
    ('[[custom]]\nid = "CUS001"\ntitle = "t"\nrequire_files = ["a"]\nbogus = 1\n', "unknown key 'bogus'"),
    ('[[custom]]\nid = "CUS001"\ntitle = "a"\nrequire_files = ["a"]\n'
     '[[custom]]\nid = "CUS001"\ntitle = "b"\nrequire_files = ["b"]\n', "duplicate id"),
    ('custom = "x"\n', "array of tables"),
    ('all_docs = "yes"\n', "all_docs"),
])
def test_invalid_definitions(make_repo, toml, match):
    """OZ-016: every kind of bad definition raises ValueError."""
    root = toml_repo(make_repo, toml)
    with pytest.raises(ValueError, match=match):
        load_config(Repo(str(root)))


def test_defaults_and_known_keys(make_repo):
    """OZ-016: defaults are warning / 5 points and custom/all_docs are known config keys."""
    cfg = load_config(Repo(str(toml_repo(make_repo, rule("CUS001", "require_files", '["a"]') + "\n"))))
    d = cfg["custom"][0]
    assert d["severity"] == "warning" and d["points"] == 5 and cfg["all_docs"] is False


def _cr_files(readme_tail):
    return {**GOOD_FILES, "README.md": GOOD_FILES["README.md"] + "\n" + readme_tail + "\n"}


def test_catastrophic_regex_times_out(make_repo):
    """OZ-016: a ReDoS regex ends in a timeout finding, fast, and the other regex rules still work."""
    import time

    toml = (rule("CUS001", "readme_must_match", "'(a+)+$'", 'severity = "error"\n')
            + rule("CUS002", "readme_must_match", "'pip install \\w+'")
            + rule("CUS003", "readme_must_not_match", "'TODO'"))
    root = make_repo({**GOOD_FILES, "README.md": GOOD_FILES["README.md"] + "\n" + "a" * 30 + "!\n",
                      ".firstglance.toml": toml})
    t0 = time.monotonic()
    rep = scan(str(root))
    assert time.monotonic() - t0 < 5
    assert status(rep, "CUS001") == "fail"
    f = findings(rep, "CUS001")[0]
    assert f.message == "custom rule CUS001: regex timed out (possible catastrophic backtracking)"
    assert f.severity == "error"
    assert status(rep, "CUS002") == "pass" and status(rep, "CUS003") == "pass"


def test_regex_batch_uses_one_process(make_repo, monkeypatch):
    """OZ-016: all regex checks of a scan share a single subprocess."""
    import multiprocessing.context as mpc

    started = []
    real = mpc.SpawnProcess.start

    def counting(self):
        started.append(1)
        return real(self)

    monkeypatch.setattr(mpc.SpawnProcess, "start", counting)
    toml = (rule("CUS001", "readme_must_match", "'pip install'") + rule("CUS002", "readme_must_not_match", "'TODO'")
            + rule("CUS003", "readme_must_match", "'Install'"))
    rep = run(make_repo, toml)
    assert [status(rep, c) for c in ("CUS001", "CUS002", "CUS003")] == ["pass"] * 3
    assert len(started) == 1


def test_glob_is_linear():
    """OZ-016: a backtracking-bomb glob finishes quickly."""
    import time

    from firstglance.custom import _matches

    t0 = time.monotonic()
    assert _matches(["a" * 60], "*a*a*a*a*a*a*a*a*a*a*a*a*a*a*b") == []
    assert _matches(["a" * 60 + "b"], "*a*a*a*a*a*a*a*a*a*a*a*a*a*a*b") == ["a" * 60 + "b"]
    assert time.monotonic() - t0 < 0.05


@pytest.mark.parametrize("pattern, name, ok", [
    ("*.exe", "a.exe", True), ("*.exe", "bin/a.exe", True), ("*.exe", "a.exe.txt", False),
    ("docs/*.png", "docs/a.png", True), ("docs/*.png", "docs/x/a.png", False),
    ("docs/**/*.svg", "docs/a.svg", True), ("docs/**/*.svg", "docs/x/y/a.svg", True),
    ("docs/**", "docs/x/y.md", True), ("**/x.md", "x.md", True), ("**/x.md", "a/b/x.md", True),
    ("a?c", "abc", True), ("a?c", "a/c", False), ("a[bc]d", "acd", True), ("a[!b]d", "abd", False),
    ("a[!b]d", "axd", True), ("[a-c].txt", "b.txt", True), ("./LICENSE", "LICENSE", True),
    ("/LICENSE", "LICENSE", True), ("LICENSE", "sub/LICENSE", True), ("sub/LICENSE", "x/sub/LICENSE", False),
    ("a[b", "a[b", True), ("src/*", "src/a/b", False),
])
def test_glob_semantics(pattern, name, ok):
    """OZ-016: glob meaning is unchanged by the linear matcher."""
    from firstglance.custom import _matches

    assert bool(_matches([name], pattern)) is ok


def test_use_repo_config_false_ignores_repo_config(make_repo):
    """OZ-016: with use_repo_config=False only --config counts."""
    root = make_repo({**GOOD_FILES, ".firstglance.toml": rule("CUS001", "require_files", '["NOPE"]')})
    assert status(scan(str(root)), "CUS001") == "fail"
    rep = scan(str(root), use_repo_config=False)
    assert all(r.rule.id != "CUS001" for r in rep.results)
    explicit = root.parent / "explicit.toml"
    explicit.write_text(rule("CUS009", "require_files", '["NOPE"]'))
    rep = scan(str(root), config_path=str(explicit), use_repo_config=False)
    assert status(rep, "CUS009") == "fail" and all(r.rule.id != "CUS001" for r in rep.results)
