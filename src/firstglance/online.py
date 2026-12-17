"""Optional network checks (``--online``): dead external links and GitHub metadata.

Only plain GET/HEAD requests are made. A GitHub token (GITHUB_TOKEN / GH_TOKEN)
is sent to api.github.com only - never to any other host.
"""
# Feature: OZ-009

from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from . import __version__
from .repo import Repo

USER_AGENT = f"firstglance/{__version__} (+https://github.com/atg06/firstglance)"
GITHUB_API = "https://api.github.com"
# Hosts that block bots or need auth; a failure there says nothing about the link.
_SKIP_HOSTS = ("example.com", "example.org", "twitter.com", "x.com",
               "linkedin.com", "www.linkedin.com", "instagram.com", "www.instagram.com", "facebook.com",
               "www.facebook.com", "medium.com", "npmjs.com", "www.npmjs.com", "reddit.com", "www.reddit.com")


@dataclass
class OnlineData:
    dead_links: list[dict] = field(default_factory=list)
    unverified: list[dict] = field(default_factory=list)
    github: dict | None = None
    checked_links: int = 0
    org_defaults: set[str] = field(default_factory=set)
    errors: list[str] = field(default_factory=list)


class _NoRedirectToPrivate(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if _is_private_host(urllib.parse.urlsplit(newurl).hostname or ""):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _DropAuthOnHostChange(urllib.request.HTTPRedirectHandler):
    """Never carry the Authorization header to a different host on redirect."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None:
            old_host = (urllib.parse.urlsplit(req.full_url).hostname or "").lower()
            new_host = (urllib.parse.urlsplit(newurl).hostname or "").lower()
            if old_host != new_host or new_host != "api.github.com":
                for h in ("Authorization", "authorization"):
                    new.headers.pop(h, None)
                    new.unredirected_hdrs.pop(h, None)
        return new


def _gh_opener():
    return urllib.request.build_opener(_DropAuthOnHostChange())


def _is_private_host(host: str) -> bool:
    if not host:
        return True
    if host in ("localhost",) or host.endswith((".local", ".internal", ".localhost")):
        return True
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False  # resolution failure is reported by the request itself
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            continue
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return True
    return False


def _opener(allow_private: bool):
    handlers = [] if allow_private else [_NoRedirectToPrivate()]
    return urllib.request.build_opener(*handlers)


def network_available(timeout: float = 5.0) -> bool:
    """True when a well-known host resolves (directly or through a proxy)."""
    if urllib.request.getproxies():
        return True
    old = socket.getdefaulttimeout()
    try:
        socket.setdefaulttimeout(timeout)
        socket.getaddrinfo("github.com", 443)
        return True
    except OSError:
        return False
    finally:
        socket.setdefaulttimeout(old)


def check_url(url: str, timeout: float = 8.0, allow_private: bool = False,
              dns_failure_is_dead: bool = True) -> tuple[str, int | None]:
    """Return (verdict, status): verdict is ok | dead | unverified."""
    host = urllib.parse.urlsplit(url).hostname or ""
    if not allow_private and _is_private_host(host):
        return "unverified", None
    opener = _opener(allow_private)
    last_status = None
    for method in ("HEAD", "GET"):
        req = urllib.request.Request(url, method=method, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
        try:
            with opener.open(req, timeout=timeout) as resp:
                return "ok", resp.status
        except urllib.error.HTTPError as e:
            last_status = e.code
            if e.code in (404, 410):
                if method == "GET":
                    return "dead", e.code
                continue  # some servers 404 on HEAD only; confirm with GET
            if e.code in (405, 501, 400, 403) and method == "HEAD":
                continue
            return "unverified", e.code
        except urllib.error.URLError as e:
            reason = getattr(e, "reason", None)
            if isinstance(reason, socket.gaierror) and dns_failure_is_dead:
                return "dead", None  # host does not resolve (and the network works)
            return "unverified", None
        except (TimeoutError, OSError, ValueError):
            return "unverified", None
    return ("dead" if last_status in (404, 410) else "unverified"), last_status


def collect(repo: Repo, config: dict, timeout: float = 8.0, allow_private: bool = False) -> OnlineData:
    data = OnlineData()
    doc = repo.readme if repo.readme_is_markdown else None
    ignore = [re.compile(p) for p in config.get("ignore_links", [])]
    if doc is not None:
        urls: dict[str, int] = {}
        for link in doc.links:
            u = link.target.strip()
            if not re.match(r"^https?://", u, re.I):
                continue
            host = (urllib.parse.urlsplit(u).hostname or "").lower()
            if host in _SKIP_HOSTS or any(rx.search(u) for rx in ignore):
                continue
            if "{" in u or "$" in u:
                continue
            urls.setdefault(u.split("#")[0], link.line)
        net = network_available(timeout)
        if not net:
            data.errors.append("network unavailable - link liveness not checked")
            urls = {}
        with ThreadPoolExecutor(max_workers=8) as pool:
            verdicts = list(pool.map(lambda u: (u, *check_url(u, timeout, allow_private, net)), list(urls)[:300]))
        data.checked_links = len(verdicts)
        for url, verdict, status in verdicts:
            entry = {"url": url, "status": status if status else "unreachable", "line": urls[url]}
            if verdict == "dead":
                data.dead_links.append(entry)
            elif verdict == "unverified":
                data.unverified.append(entry)
    slug = repo.github_slug
    if slug:
        data.github = fetch_github(*slug, timeout=timeout, errors=data.errors)
        data.org_defaults = fetch_org_defaults(slug[0], timeout=timeout)
    return data


def fetch_org_defaults(owner: str, timeout: float = 8.0) -> set[str]:
    """File paths of the owner's `.github` repository (one request); empty on any error."""
    try:
        status, tree = _gh_get(f"/repos/{urllib.parse.quote(owner)}/.github/git/trees/HEAD?recursive=1", timeout)
    except (urllib.error.URLError, OSError, ValueError):
        return set()
    if status != 200 or not isinstance(tree, dict):
        return set()
    return {e["path"] for e in tree.get("tree") or []
            if isinstance(e, dict) and e.get("type") == "blob" and isinstance(e.get("path"), str)}


def _gh_get(path: str, timeout: float) -> tuple[int, object]:
    url = GITHUB_API.rstrip("/") + path
    headers = {"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    host = urllib.parse.urlsplit(url).hostname
    if token and host == "api.github.com":
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    try:
        with _gh_opener().open(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8") or "null")
    except urllib.error.HTTPError as e:
        return e.code, None


def fetch_github(owner: str, name: str, timeout: float = 8.0, errors: list[str] | None = None) -> dict | None:
    errors = errors if errors is not None else []
    try:
        status, repo = _gh_get(f"/repos/{urllib.parse.quote(owner)}/{urllib.parse.quote(name)}", timeout)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        errors.append(f"GitHub API unreachable: {exc}")
        return None
    if status != 200 or not isinstance(repo, dict):
        errors.append(f"GitHub API returned {status} for {owner}/{name}" + (" (rate limited? set GITHUB_TOKEN)" if status == 403 else ""))
        return None
    info = {
        "description": repo.get("description") or "",
        "topics": repo.get("topics") or [],
        "homepage": repo.get("homepage") or "",
        "stars": repo.get("stargazers_count"),
        "has_release": None,
    }
    try:
        rstatus, _ = _gh_get(f"/repos/{urllib.parse.quote(owner)}/{urllib.parse.quote(name)}/releases?per_page=1", timeout)
        if rstatus == 200:
            info["has_release"] = bool(_)
    except (urllib.error.URLError, OSError, ValueError):
        pass
    return info
