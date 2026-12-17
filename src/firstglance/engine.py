"""Run the rules, apply configuration and compute the score."""
# Feature: OZ-003

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field

from . import __version__, custom
from .repo import Repo
from .rules import CATEGORIES, ERROR, INFO, RULES, SEVERITY_ORDER, WARNING, Context, Finding, Rule, suppressed

GRADES = [(90, "A"), (80, "B"), (70, "C"), (60, "D"), (0, "F")]
DEFAULT_CONFIG = {"disable": [], "fail_under": None, "ignore_links": [], "severity": {}, "custom": [], "all_docs": False}


@dataclass
class RuleResult:
    rule: Rule
    status: str  # pass | fail | n/a | disabled
    findings: list[Finding] = field(default_factory=list)
    earned: float = 0.0
    error: str | None = None

    @property
    def lost(self) -> float:
        return self.rule.points - self.earned if self.status in ("pass", "fail") else 0.0


@dataclass
class CategoryScore:
    key: str
    title: str
    weight: float
    earned: float
    possible: float

    @property
    def percent(self) -> int | None:
        if self.possible <= 0:
            return None
        return round(100 * self.earned / self.possible)


@dataclass
class Report:
    root: str
    version: str
    results: list[RuleResult]
    categories: list[CategoryScore]
    score: int
    grade: str
    readme: str | None
    online: bool
    config: dict
    prefix: str = ""

    @property
    def findings(self) -> list[tuple[Rule, Finding]]:
        out = [(r.rule, f) for r in self.results for f in r.findings]
        out.sort(key=lambda rf: (SEVERITY_ORDER[rf[1].severity], -rf[0].points, rf[0].id, rf[1].line or 0))
        return out

    def counts(self) -> dict[str, int]:
        c = {ERROR: 0, WARNING: 0, INFO: 0}
        for _, f in self.findings:
            c[f.severity] += 1
        return c

    def quick_wins(self, n: int = 3) -> list[RuleResult]:
        failing = [r for r in self.results if r.status == "fail"]
        cat_weight = {c.key: (c.weight / c.possible if c.possible else 0) for c in self.categories}
        total_w = sum(c.weight for c in self.categories if c.possible > 0) or 1
        failing.sort(key=lambda r: -(r.lost * cat_weight.get(r.rule.category, 0) / total_w))
        return failing[:n]

    def gain(self, r: RuleResult) -> int:
        cat = next(c for c in self.categories if c.key == r.rule.category)
        total_w = sum(c.weight for c in self.categories if c.possible > 0) or 1
        return round(100 * r.lost * (cat.weight / cat.possible) / total_w) if cat.possible else 0


def grade_for(score: int) -> str:
    return next(g for threshold, g in GRADES if score >= threshold)


ALLOWED_KEYS = ("disable", "fail_under", "ignore_links", "severity", "custom", "all_docs")


def _one_line(msg: object) -> str:
    return " ".join(str(msg).split())


def _str_list(data: dict, key: str) -> list[str]:
    val = data[key]
    if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
        raise ValueError(f"config: '{key}' must be a list of strings")
    return list(val)


def load_config(repo: Repo, explicit: str | None = None, use_repo_config: bool = True) -> dict:
    cfg = {k: (list(v) if isinstance(v, list) else (dict(v) if isinstance(v, dict) else v)) for k, v in DEFAULT_CONFIG.items()}
    data: dict = {}
    if explicit:
        if not os.path.isfile(explicit):
            raise ValueError(f"config file not found: {explicit}")
        try:
            with open(explicit, "rb") as fh:
                data = tomllib.load(fh)
        except tomllib.TOMLDecodeError as exc:
            raise ValueError(f"{explicit}: {_one_line(exc)}") from exc
        except OSError as exc:
            raise ValueError(f"cannot read config file {explicit}: {exc.strerror or exc}") from exc
        data = data.get("tool", {}).get("firstglance", data)
    elif use_repo_config:
        for name in (".firstglance.toml", "firstglance.toml"):
            txt = repo.text(name)
            if txt is not None:
                try:
                    data = tomllib.loads(txt)
                except tomllib.TOMLDecodeError as exc:
                    raise ValueError(f"{name}: {_one_line(exc)}") from exc
                break
        else:
            txt = repo.text("pyproject.toml")
            if txt:
                try:
                    data = tomllib.loads(txt).get("tool", {}).get("firstglance", {})
                except tomllib.TOMLDecodeError as exc:
                    if "[tool.firstglance" in txt:
                        raise ValueError(f"pyproject.toml: invalid TOML ({_one_line(exc)})") from exc
                    data = {}
    if not isinstance(data, dict):
        raise ValueError("config: [tool.firstglance] must be a table")
    for key in data:
        if key not in ALLOWED_KEYS:
            raise ValueError(f"config: unknown key '{key}' (allowed: {', '.join(ALLOWED_KEYS)})")
    if "all_docs" in data:
        if not isinstance(data["all_docs"], bool):
            raise ValueError(f"config: 'all_docs' must be true or false, got {data['all_docs']!r}")
        cfg["all_docs"] = data["all_docs"]
    if "custom" in data:
        cfg["custom"] = custom.validate(data["custom"])
    extra = custom.build_rules(cfg["custom"])
    if "disable" in data:
        cfg["disable"] = _str_list(data, "disable")
        _resolve_ids(cfg["disable"], strict=True, extra=extra)
    if "ignore_links" in data:
        cfg["ignore_links"] = _str_list(data, "ignore_links")
        for pat in cfg["ignore_links"]:
            try:
                re.compile(pat)
            except re.error as exc:
                raise ValueError(f"config: invalid regex in ignore_links {pat!r}: {exc}") from exc
    if "fail_under" in data:
        fu = data["fail_under"]
        if isinstance(fu, bool) or not isinstance(fu, int) or not 0 <= fu <= 100:
            raise ValueError(f"config: 'fail_under' must be an integer between 0 and 100, got {fu!r}")
        cfg["fail_under"] = fu
    if "severity" in data:
        sev = data["severity"]
        if not isinstance(sev, dict):
            raise ValueError("config: 'severity' must be a table of rule = level")
        for k, v in sev.items():
            level = v.strip().lower() if isinstance(v, str) else v
            if level not in (ERROR, WARNING, INFO):
                raise ValueError(f"config: severity for '{k}' must be error, warning or info, got {v!r}")
            for rid in _resolve_ids([k], strict=True, extra=extra):
                cfg["severity"][rid] = level
    return cfg


def _resolve_ids(items: list[str], strict: bool = False, extra: list[Rule] | None = None) -> set[str]:
    all_rules = RULES + list(extra or [])
    by_name = {r.name: r.id for r in all_rules}
    known = {r.id for r in all_rules}
    out = set()
    for item in items:
        item = item.strip()
        low = item.lower()
        got: set[str] = set()
        if re.fullmatch(r"(?:FG\d{1,3}|CUS\d{1,4})x?", item, re.I):
            if low.endswith("x"):
                prefix = item[:-1].upper()
                got = {i for i in known if i.startswith(prefix)}
            elif item.upper() in known:
                got = {item.upper()}
        elif low in by_name:
            got = {by_name[low]}
        elif low in CATEGORIES:
            got = {r.id for r in all_rules if r.category == low}
        if not got and strict:
            raise ValueError(f"unknown rule or category '{item}' (see `firstglance rules`)")
        out |= got
    return out


def scan(path: str, config_path: str | None = None, online: bool = False, extra_disable: list[str] | None = None,
         only: list[str] | None = None, online_timeout: float = 8.0, all_docs: bool | None = None,
         use_repo_config: bool = True) -> Report:
    repo = Repo(path)
    config = load_config(repo, config_path, use_repo_config)
    if all_docs is not None:
        config["all_docs"] = bool(all_docs)
    custom_rules = custom.build_rules(config["custom"])
    disabled = _resolve_ids(config["disable"] + (extra_disable or []), strict=True, extra=custom_rules)
    only_ids = _resolve_ids(only, strict=True, extra=custom_rules) if only else None
    if config["custom"]:
        active = {r.id for r in custom_rules if r.id not in disabled and (only_ids is None or r.id in only_ids)}
        readme = repo.readme
        batch = custom.make_batch(config["custom"], readme.text if readme else "", active)
        custom_rules = custom.build_rules(config["custom"], batch)  # all README regexes share one subprocess
    online_data = None
    if online:
        from . import online as online_mod

        online_data = online_mod.collect(repo, config, timeout=online_timeout)
    ctx = Context(repo=repo, config=config, online=online_data)

    results: list[RuleResult] = []
    for r in [*RULES, *custom_rules]:
        if r.online and not online:
            continue
        if r.id in disabled or (only_ids is not None and r.id not in only_ids) or suppressed(ctx, r.id):
            results.append(RuleResult(r, "disabled"))
            continue
        try:
            found = r.check(ctx)
        except Exception as exc:  # a rule bug must not take the whole report down
            results.append(RuleResult(r, "n/a", error=f"{type(exc).__name__}: {exc}"))
            continue
        if found is None:
            results.append(RuleResult(r, "n/a"))
            continue
        sev = config["severity"].get(r.id)
        if sev:
            for f in found:
                f.severity = sev
        if not found:
            results.append(RuleResult(r, "pass", [], r.points))
        else:
            if r.per_finding is None:
                earned = 0.0
            else:
                earned = max(0.0, r.points - r.per_finding * len(found))
            results.append(RuleResult(r, "fail", found, earned))

    cats = []
    for key, (title, weight) in CATEGORIES.items():
        rs = [x for x in results if x.rule.category == key and x.status in ("pass", "fail")]
        possible = sum(x.rule.points for x in rs)
        earned = sum(x.earned for x in rs)
        if key == "discoverability" and not online:
            continue
        if key == "custom" and not custom_rules:
            continue
        cats.append(CategoryScore(key, title, weight, earned, possible))
    active = [c for c in cats if c.possible > 0]
    total_w = sum(c.weight for c in active)
    score = round(sum(c.weight * c.earned / c.possible for c in active) / total_w * 100) if total_w else 0
    # A repository without a README can never be "good", whatever else it has.
    if any(r.rule.id == "FG100" and r.status == "fail" for r in results):
        score = min(score, 39)
    return Report(
        root=str(repo.root),
        version=__version__,
        results=results,
        categories=cats,
        score=score,
        grade=grade_for(score),
        readme=repo.readme_path,
        online=online,
        config=config,
        prefix=repo.git_prefix,
    )
