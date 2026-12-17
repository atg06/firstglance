"""OZ-011: run the composite action's bash blocks against a fake environment."""
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import GOOD_FILES, write_tree

yaml = pytest.importorskip("yaml")
ROOT = Path(__file__).resolve().parent.parent
pytestmark = [
    pytest.mark.oz("OZ-011", "OZ-013"),
    pytest.mark.skipif(shutil.which("bash") is None, reason="bash required"),
]


def _steps():
    return yaml.safe_load((ROOT / "action.yml").read_text(encoding="utf-8"))["runs"]["steps"]


def _run_block(name):
    return next(s for s in _steps() if s.get("name") == name)["run"]


def _env(tmp_path, **extra):
    fg_py = tmp_path / "fgpy"
    fg_py.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    fg_py.chmod(fg_py.stat().st_mode | stat.S_IEXEC)
    tmp = tmp_path / "runner"
    tmp.mkdir(exist_ok=True)
    out = tmp_path / "output"
    out.write_text("")
    env = dict(os.environ)
    env.update(
        FG_PY=str(fg_py), RUNNER_TEMP=str(tmp), GITHUB_OUTPUT=str(out), GITHUB_ENV=str(tmp_path / "env"),
        PYTHONPATH=str(ROOT / "src"), FG_PATH="", FG_FAIL_UNDER="", FG_FAIL_ON="", FG_ONLINE="false",
        FG_SARIF="", FG_ARGS="", NO_COLOR="1",
    )
    env.update(extra)
    return env, out


def _scan(tmp_path, repo, **extra):
    env, out = _env(tmp_path, FG_PATH=str(repo), **extra)
    p = subprocess.run(["bash", "-eo", "pipefail", "-c", _run_block("Run firstglance")], env=env,
                       capture_output=True, text=True, cwd=tmp_path)
    return p, out.read_text()


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    write_tree(r, GOOD_FILES)
    return r


def test_oz011_action_writes_score_and_grade(tmp_path, repo):
    p, out = _scan(tmp_path, repo)
    assert p.returncode == 0, p.stderr
    assert "score=" in out and "grade=" in out


def test_oz011_action_fail_under_exit_code(tmp_path, repo):
    p, out = _scan(tmp_path, repo, FG_FAIL_UNDER="101")
    assert p.returncode != 0
    assert "score=" in out  # outputs are still written when failing
    p, _ = _scan(tmp_path, repo, FG_FAIL_UNDER="1")
    assert p.returncode == 0


def test_oz011_action_args_not_glob_expanded(tmp_path, repo):
    (tmp_path / "FGxyz").write_text("")
    (repo / "FGabc").write_text("")
    p, out = _scan(tmp_path, repo, FG_ARGS="--disable FG*")
    assert "FGxyz" not in p.stderr and "FGxyz" not in p.stdout
    assert "unrecognized" not in p.stderr
    assert p.returncode in (0, 2) or "FGabc" not in p.stderr


def test_oz011_action_online_case_insensitive(tmp_path, repo):
    # fake FG_PY that records its arguments
    env, _ = _env(tmp_path, FG_PATH=str(repo), FG_ONLINE="True")
    rec = tmp_path / "args.txt"
    fake = tmp_path / "fgpy"
    fake.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" >> "{rec}"\n')
    p = subprocess.run(["bash", "-eo", "pipefail", "-c", _run_block("Run firstglance")], env=env,
                       capture_output=True, text=True, cwd=tmp_path)
    assert p.returncode == 0, p.stderr
    assert "--online" in rec.read_text().split()


def test_oz011_action_does_not_touch_user_python():
    step = next(s for s in _steps() if s.get("id") == "py")
    assert step["with"]["update-environment"] is False


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                   check=True, capture_output=True)


def test_oz013_action_baseline_input(tmp_path, repo):
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "one")
    (repo / "LICENSE").unlink()
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "two")
    p, out = _scan(tmp_path, repo, FG_BASELINE="HEAD~1")
    assert p.returncode == 0, p.stderr
    assert "delta=-" in out and "score=" in out
    assert "Since HEAD~1" in p.stdout
    p, _ = _scan(tmp_path, repo, FG_BASELINE="HEAD~1", FG_FAIL_ON_REGRESSION="True")
    assert p.returncode == 1
    p, out = _scan(tmp_path, repo, FG_BASELINE="HEAD", FG_FAIL_ON_REGRESSION="true")
    assert p.returncode == 0 and "delta=0" in out


def test_oz013_action_pr_without_fetchable_base_skips_baseline(tmp_path, repo):
    _git(repo, "init", "-q")
    p, out = _scan(tmp_path, repo, GITHUB_EVENT_NAME="pull_request", GITHUB_BASE_REF="main")
    assert p.returncode == 0, p.stderr
    assert "could not fetch base branch" in p.stdout
    assert "score=" in out and "delta=" not in out


def _fake_curl(tmp_path, comments_json, pages=None):
    """pages: optional list of JSON strings, one per result page (a page past the end is empty)."""
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    log = tmp_path / "curl.log"
    listing = tmp_path / "comments.json"
    listing.write_text(comments_json)
    for n, text in enumerate(pages or [], 1):
        (tmp_path / f"comments.p{n}.json").write_text(text)
    paged = "1" if pages else ""
    script = bindir / "curl"
    script.write_text(f'''#!/bin/sh
method=GET; out=""; data=""; url=""
while [ $# -gt 0 ]; do
  case "$1" in
    -X) method="$2"; shift ;;
    -o) out="$2"; shift ;;
    --data-binary) data="${{2#@}}"; shift ;;
    http*) url="$1" ;;
  esac
  shift
done
echo "$method $url" >> "{log}"
[ -n "$data" ] && cat "$data" >> "{log}.body" && echo >> "{log}.body"
if [ "$method" = GET ]; then
  src="{listing}"
  if [ -n "{paged}" ]; then
    page="$(echo "$url" | sed -n 's/.*page=\\([0-9]*\\).*/\\1/p')"
    src="{tmp_path}/comments.p$page.json"
    [ -f "$src" ] || src="{tmp_path}/empty.json"
    [ -f "{tmp_path}/empty.json" ] || echo "[]" > "{tmp_path}/empty.json"
  fi
  if [ -n "$out" ]; then cat "$src" > "$out"; else cat "$src"; fi
fi
exit 0
''')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return bindir, log, listing


def _comment(tmp_path, bindir, report_text="## firstglance: 100/100\n"):
    env, _ = _env(tmp_path)
    env.update(PATH=f"{bindir}{os.pathsep}{env['PATH']}", GITHUB_TOKEN="tok", FG_PR_NUMBER="7",
               GITHUB_REPOSITORY="o/r", GITHUB_API_URL="https://api.example.test")
    (Path(env["RUNNER_TEMP"]) / "firstglance.md").write_text(report_text, encoding="utf-8")
    return subprocess.run(["bash", "-eo", "pipefail", "-c", _run_block("Comment on pull request")], env=env,
                          capture_output=True, text=True, cwd=tmp_path)


def test_oz013_action_sticky_comment_posts_then_patches(tmp_path):
    import json

    bindir, log, listing = _fake_curl(tmp_path, "[]")
    p = _comment(tmp_path, bindir)
    assert p.returncode == 0, p.stderr
    calls = log.read_text().splitlines()
    assert calls[-1] == "POST https://api.example.test/repos/o/r/issues/7/comments"
    body = json.loads((tmp_path / "curl.log.body").read_text().splitlines()[0])["body"]
    assert body.startswith("<!-- firstglance-report -->") and "100/100" in body
    # a marked comment now exists: the second run updates it instead of adding another
    bot = {"type": "Bot"}
    listing.write_text(json.dumps([{"id": 1, "body": "unrelated", "user": bot}, {"id": 42, "body": body, "user": bot}]))
    p = _comment(tmp_path, bindir)
    assert p.returncode == 0, p.stderr
    assert log.read_text().splitlines()[-1] == "PATCH https://api.example.test/repos/o/r/issues/comments/42"
    assert sum(c.startswith("POST") for c in log.read_text().splitlines()) == 1


def test_oz013_action_comment_failure_is_only_a_warning(tmp_path):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    curl = bindir / "curl"
    curl.write_text("#!/bin/sh\nexit 22\n")
    curl.chmod(curl.stat().st_mode | stat.S_IEXEC)
    p = _comment(tmp_path, bindir)
    assert p.returncode == 0
    assert "::warning::" in p.stdout and "pull-requests: write" in p.stdout


def _calls(log):
    return log.read_text().splitlines()


def test_oz013_action_ignores_marked_comment_of_other_user(tmp_path):
    import json

    marker = "<!-- firstglance-report -->"
    bindir, log, _ = _fake_curl(tmp_path, json.dumps([
        {"id": 5, "body": marker + "\nspoofed", "user": {"type": "User"}},
        {"id": 6, "body": "see " + marker, "user": {"type": "Bot"}},  # marker not at the start
    ]))
    p = _comment(tmp_path, bindir)
    assert p.returncode == 0, p.stderr
    calls = _calls(log)
    assert not any(c.startswith("PATCH") for c in calls)
    assert calls[-1] == "POST https://api.example.test/repos/o/r/issues/7/comments"


def test_oz013_action_truncates_long_body(tmp_path):
    import json

    bindir, log, _ = _fake_curl(tmp_path, "[]")
    p = _comment(tmp_path, bindir, report_text="x" * 70000)
    assert p.returncode == 0, p.stderr
    body = json.loads((tmp_path / "curl.log.body").read_text().splitlines()[0])["body"]
    assert body.startswith("<!-- firstglance-report -->")
    assert len(body) <= 60000 and "report truncated; see the job summary" in body
    short = _comment(tmp_path, bindir, report_text="short")
    assert short.returncode == 0
    last = json.loads((tmp_path / "curl.log.body").read_text().splitlines()[-1])["body"]
    assert "truncated" not in last


def test_oz013_action_finds_bot_comment_on_second_page(tmp_path):
    import json

    marker = "<!-- firstglance-report -->"
    page1 = [{"id": i, "body": "chatter", "user": {"type": "User"}} for i in range(100)]
    page2 = [{"id": 900, "body": marker + "\nold", "user": {"type": "Bot"}}]
    bindir, log, _ = _fake_curl(tmp_path, "[]", pages=[json.dumps(page1), json.dumps(page2)])
    p = _comment(tmp_path, bindir)
    assert p.returncode == 0, p.stderr
    calls = _calls(log)
    assert any("per_page=100&page=2" in c for c in calls)
    assert calls[-1] == "PATCH https://api.example.test/repos/o/r/issues/comments/900"
    assert not any(c.startswith("POST") for c in calls)
