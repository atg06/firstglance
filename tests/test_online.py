import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from conftest import GOOD_FILES

from firstglance import online
from firstglance.engine import scan

pytestmark = pytest.mark.oz("OZ-009")

OTHER_URL = [""]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _route(self, body: bool):
        p = self.path
        if p.startswith("/ok"):
            self.send_response(200)
        elif p.startswith("/gone"):
            self.send_response(404)
        elif p.startswith("/headonly404"):
            self.send_response(404 if self.command == "HEAD" else 200)
        elif p.startswith("/forbidden"):
            self.send_response(403)
        elif p.startswith("/repos/example/.github/git/trees"):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            if body:
                tree = [{"path": "CONTRIBUTING.md", "type": "blob"}, {"path": ".github/SECURITY.md", "type": "blob"},
                        {"path": "profile", "type": "tree"}]
                self.wfile.write(json.dumps({"tree": tree}).encode())
            return
        elif p.startswith("/echo-auth"):
            self.send_response(200)
            self.end_headers()
            if body:
                self.wfile.write(json.dumps({"auth": self.headers.get("Authorization")}).encode())
            return
        elif p.startswith("/redirect-to-other"):
            self.send_response(302)
            self.send_header("Location", OTHER_URL[0] + "/echo-auth")
        elif p.startswith("/redirect"):
            self.send_response(301)
            self.send_header("Location", "/ok")
        elif p.startswith("/repos/example/goodtool/releases"):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            if body:
                self.wfile.write(b"[]")
            return
        elif p.startswith("/repos/example/goodtool"):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            if body:
                self.wfile.write(json.dumps({"description": "", "topics": ["csv"], "homepage": None}).encode())
            return
        else:
            self.send_response(500)
        self.end_headers()

    def do_GET(self):
        self._route(True)

    def do_HEAD(self):
        self._route(False)


@pytest.fixture(scope="module")
def server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.mark.parametrize("path, verdict", [
    ("/ok", "ok"), ("/gone", "dead"), ("/headonly404", "ok"), ("/forbidden", "unverified"),
    ("/redirect", "ok"), ("/error", "unverified"),
])
def test_check_url(server, path, verdict):
    assert online.check_url(server + path, timeout=5, allow_private=True)[0] == verdict


def test_private_hosts_are_not_fetched_by_default(server):
    assert online.check_url(server + "/gone", timeout=5)[0] == "unverified"


def test_collect_and_github_rules(server, make_repo, monkeypatch):
    readme = GOOD_FILES["README.md"] + f"\n[a]({server}/ok) [b]({server}/gone) [c]({server}/forbidden)\n"
    files = dict(GOOD_FILES, **{"README.md": readme})
    root = make_repo(files)
    monkeypatch.setattr(online, "GITHUB_API", server)
    monkeypatch.setenv("GITHUB_TOKEN", "secret-token")
    monkeypatch.setattr(online, "network_available", lambda timeout=5: True)
    data = online.collect(__import__("firstglance.repo", fromlist=["Repo"]).Repo(root), {"ignore_links": ["githubusercontent"]},
                          timeout=5, allow_private=True)
    assert [d["url"] for d in data.dead_links] == [server + "/gone"]
    assert data.github == {"description": "", "topics": ["csv"], "homepage": "", "stars": None, "has_release": False}


def test_online_scan_adds_category(make_repo, monkeypatch, server):
    monkeypatch.setattr(online, "GITHUB_API", server)
    monkeypatch.setattr(online, "network_available", lambda timeout=5: True)
    root = make_repo(dict(GOOD_FILES, **{".firstglance.toml": 'ignore_links = ["githubusercontent"]\n'}))
    r = scan(root, online=True, online_timeout=5)
    assert any(c.key == "discoverability" for c in r.categories)
    ids = {x.rule.id: x.status for x in r.results}
    assert ids["FG602"] == "fail" and ids["FG603"] == "fail" and ids["FG605"] == "fail"


def test_token_only_sent_to_github(monkeypatch):
    seen = {}

    class FakeResp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b"{}"

    class FakeOpener:
        def open(self, req, timeout=None):
            seen[req.full_url] = req.headers.get("Authorization")
            return FakeResp()

    monkeypatch.setenv("GITHUB_TOKEN", "t0k")
    monkeypatch.setenv("FIRSTGLANCE_GITHUB_API", "https://evil.example")  # no longer honoured
    monkeypatch.setattr(online, "_gh_opener", lambda: FakeOpener())
    monkeypatch.setattr(online, "GITHUB_API", "https://evil.example")
    online._gh_get("/repos/a/b", 1)
    monkeypatch.setattr(online, "GITHUB_API", "https://api.github.com")
    online._gh_get("/repos/a/b", 1)
    assert seen["https://evil.example/repos/a/b"] is None
    assert seen["https://api.github.com/repos/a/b"] == "Bearer t0k"


def test_offline_machine_does_not_mark_everything_dead(make_repo, monkeypatch):
    monkeypatch.setattr(online, "network_available", lambda timeout=5: False)
    monkeypatch.setattr(online, "fetch_github", lambda *a, **k: None)
    from firstglance.repo import Repo

    data = online.collect(Repo(make_repo(GOOD_FILES)), {"ignore_links": []}, timeout=1)
    assert data.dead_links == [] and "network unavailable" in data.errors[0]


def _second_server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_token_dropped_on_cross_host_redirect(server, monkeypatch):
    """Authorization must not follow a redirect to another host (security, GRV-03)."""
    other = _second_server()
    try:
        OTHER_URL[0] = f"http://localhost:{other.server_address[1]}"
        monkeypatch.setenv("GITHUB_TOKEN", "t0k")
        handler = online._DropAuthOnHostChange()
        req = online.urllib.request.Request(server + "/x", headers={"Authorization": "Bearer t0k"})
        new = handler.redirect_request(req, None, 302, "Found", {}, OTHER_URL[0] + "/echo-auth")
        assert new is not None and "Authorization" not in {k.title() for k in new.headers}
        # End to end over real sockets: the second host never sees the header.
        opener = online._gh_opener()
        req2 = online.urllib.request.Request(server + "/redirect-to-other", headers={"Authorization": "Bearer t0k"})
        with opener.open(req2, timeout=5) as resp:
            assert json.loads(resp.read())["auth"] is None
    finally:
        other.shutdown()


def test_env_var_cannot_redirect_github_api(monkeypatch):
    """The FIRSTGLANCE_GITHUB_API environment override is gone (GRV-03)."""
    monkeypatch.setenv("FIRSTGLANCE_GITHUB_API", "https://evil.example")
    import importlib

    try:
        importlib.reload(online)
        assert online.GITHUB_API == "https://api.github.com"
    finally:
        monkeypatch.delenv("FIRSTGLANCE_GITHUB_API")
        importlib.reload(online)


def test_org_defaults_collected_in_one_request(server, make_repo, monkeypatch):
    """OZ-009: owner's .github tree becomes OnlineData.org_defaults."""
    from firstglance.repo import Repo

    monkeypatch.setattr(online, "GITHUB_API", server)
    monkeypatch.setattr(online, "network_available", lambda timeout=5: True)
    data = online.collect(Repo(make_repo(GOOD_FILES)), {"ignore_links": ["githubusercontent"]}, timeout=5)
    assert data.org_defaults == {"CONTRIBUTING.md", ".github/SECURITY.md"}
    assert data.checked_links >= 0


def test_org_defaults_error_gives_empty_set(server, monkeypatch):
    monkeypatch.setattr(online, "GITHUB_API", server)
    assert online.fetch_org_defaults("nobody", timeout=5) == set()


def test_checked_links_counts_checked_urls(server, make_repo, monkeypatch):
    """OZ-006: checked_links reflects links actually checked."""
    from firstglance.repo import Repo

    monkeypatch.setattr(online, "GITHUB_API", server)
    monkeypatch.setattr(online, "network_available", lambda timeout=5: True)
    readme = GOOD_FILES["README.md"] + f"\n[a]({server}/ok) [b]({server}/gone)\n"
    data = online.collect(Repo(make_repo(dict(GOOD_FILES, **{"README.md": readme}))),
                          {"ignore_links": ["githubusercontent"]}, timeout=5, allow_private=True)
    assert data.checked_links == 2
