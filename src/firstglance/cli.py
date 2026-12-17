"""Command line interface."""
# Feature: OZ-010

from __future__ import annotations

import argparse
import json
import os
import sys
import textwrap
from pathlib import Path

from . import __version__, baseline, batch, custom, fixer, remote, rules, suggest
from .engine import load_config, scan
from .repo import Repo
from .reporters import FORMATS, render_text
from .rules import CATEGORIES, RULES, SEVERITY_ORDER, rules_by_id

SUBCOMMANDS = {"scan", "fix", "rules", "explain", "suggest"}
EXT_FORMAT = {".html": "html", ".htm": "html", ".json": "json", ".md": "markdown", ".markdown": "markdown",
              ".sarif": "sarif", ".txt": "text"}


def _format_for(path: str, explicit: str | None) -> str:
    if explicit:
        return explicit
    p = Path(path)
    ext = p.suffix.lower()
    if ext == ".svg":
        return "card" if "card" in p.name.lower() else "badge"
    if ext == ".json" and "badge" in p.name.lower():
        return "shields"
    if ext not in EXT_FORMAT:
        supported = ", ".join(sorted([*EXT_FORMAT, ".svg"]))
        shown = repr(p.suffix) if p.suffix else "no extension"
        raise ValueError(f"cannot pick an output format for '{path}' ({shown}); supported extensions: {supported}")
    return EXT_FORMAT[ext]


def _positive_float(text: str) -> float:
    try:
        val = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid number: {text!r}") from None
    if not val > 0 or val == float("inf"):
        raise argparse.ArgumentTypeError(f"must be a positive number, got {text!r}")
    return val


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="firstglance",
        description="See your repository the way a first-time visitor does - and fix what makes them leave.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            examples:
              firstglance                         scan the current directory
              firstglance ../my-repo -v           scan another repo, explain every finding
              firstglance -o report.html -o badge.svg
              firstglance --fail-under 80         CI gate (exit 1 below 80)
              firstglance a b https://github.com/o/r   batch scan, leaderboard table
              firstglance --baseline origin/main --fail-on-regression   PR gate
              firstglance suggest -o fixes.patch  README fixes as a patch (git apply)
              firstglance fix --dry-run           preview the files it would create
              firstglance explain FG204           what a rule checks and why
            """),
    )
    p.add_argument("--version", action="version", version=f"firstglance {__version__}")
    sub = p.add_subparsers(dest="command")

    s = sub.add_parser("scan", help="audit a repository (default command)")
    s.add_argument("targets", nargs="*", default=["."], metavar="TARGET",
                   help="directory or https URL (github.com, gitlab.com, codeberg.org, bitbucket.org); several = batch (default: .)")
    s.add_argument("-f", "--format", choices=sorted(set(FORMATS) - {"md"}), help="stdout format (default: text)")
    s.add_argument("-o", "--output", action="append", default=[], metavar="FILE",
                   help="also write a report; format from extension (.html .json .md .sarif .svg; *card*.svg = card)")
    s.add_argument("-v", "--verbose", action="store_true", help="show why and how to fix each finding")
    s.add_argument("-q", "--quiet", action="store_true", help="print nothing to stdout")
    s.add_argument("--fail-under", type=int, metavar="N", help="exit 1 if the score is below N")
    s.add_argument("--fail-on", choices=["error", "warning", "info"], help="exit 1 on any finding of this severity or worse")
    s.add_argument("--online", action="store_true", help="also check external links and GitHub repo metadata")
    s.add_argument("--timeout", type=_positive_float, default=8.0, help="network timeout in seconds for --online (default 8)")
    s.add_argument("--config", metavar="FILE", help="config file (default: .firstglance.toml or [tool.firstglance])")
    s.add_argument("--disable", action="append", default=[], metavar="RULES", help="rule ids/names/categories to skip")
    s.add_argument("--only", action="append", default=[], metavar="RULES", help="run only these rules")
    s.add_argument("--baseline", metavar="REF", help="also scan git REF and show the score difference (single local target)")
    s.add_argument("--fail-on-regression", action="store_true",
                   help="with --baseline: exit 1 if the score dropped or a new error/warning appeared")
    s.add_argument("--all-docs", action="store_true", default=None,
                   help="check links/anchors/case in every tracked .md file, not just the README")
    s.add_argument("--force", action="store_true",
                   help="allow -o to overwrite a git-tracked file or the README of the scanned repository")
    s.add_argument("--no-color", action="store_true")

    g = sub.add_parser("suggest", help="propose README fixes as a unified diff (never writes to your files)")
    g.add_argument("path", nargs="?", default=".")
    g.add_argument("-o", "--output", metavar="FILE", help="write only the patch to FILE")
    g.add_argument("--force", action="store_true",
                   help="allow -o to overwrite a git-tracked file or the README of the scanned repository")
    g.add_argument("--config", metavar="FILE")
    g.add_argument("--all-docs", action="store_true", default=None)

    f = sub.add_parser("fix", help="create missing LICENSE, CONTRIBUTING, SECURITY, CI, templates ... (never overwrites)")
    f.add_argument("path", nargs="?", default=".")
    f.add_argument("-n", "--dry-run", action="store_true", help="show what would be created")
    f.add_argument("--license", choices=fixer.SUPPORTED_LICENSES, help="license for a new LICENSE file")
    f.add_argument("--author", help="copyright holder for a new LICENSE file (default: git user.name)")
    f.add_argument("--only", action="append", default=[], metavar="WHAT",
                   help="limit to: readme, license, contributing, coc, security, issue-templates, pr-template, gitignore, ci, changelog")
    f.add_argument("--config", metavar="FILE")
    f.add_argument("--show", action="store_true", help="with --dry-run, print the file contents too")

    r = sub.add_parser("rules", help="list all rules")
    r.add_argument("--category", choices=list(CATEGORIES))

    e = sub.add_parser("explain", help="explain a rule")
    e.add_argument("rule", help="rule id (FG204) or name (install-name-mismatch)")
    return p


def _split(items: list[str]) -> list[str]:
    out = []
    for i in items:
        out += [x for x in i.replace(",", " ").split() if x]
    return out


def main(argv: list[str] | None = None) -> int:
    try:
        rc = _main(argv)
        sys.stdout.flush()
        return rc
    except BrokenPipeError:
        # stdout was closed early (e.g. `| head`): silence the interpreter's exit-time flush too.
        try:
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        except (OSError, ValueError):
            pass
        return 0


def _main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or (argv[0] not in SUBCOMMANDS and argv[0] not in ("-h", "--help", "--version")):
        argv = ["scan", *argv]
    try:
        sys.stdout.reconfigure(errors="replace")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        pass
    args = _parser().parse_args(argv)
    try:
        if args.command == "scan":
            return _cmd_scan(args)
        if args.command == "fix":
            return _cmd_fix(args)
        if args.command == "suggest":
            return _cmd_suggest(args)
        if args.command == "rules":
            return _cmd_rules(args)
        if args.command == "explain":
            return _cmd_explain(args)
    except (NotADirectoryError, FileNotFoundError) as exc:
        print(f"firstglance: no such directory: {remote.redact_url(str(exc))}", file=sys.stderr)
        return 2
    except (ValueError, RuntimeError) as exc:
        print(f"firstglance: {remote.redact_url(str(exc))}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    return 0


def _finding_dict(f) -> dict:
    rid, sev, msg, path, line = f
    return {"rule": rid, "severity": sev, "message": msg, "path": path, "line": line}


def _delta_dict(delta: baseline.Delta, ref: str) -> dict:
    return {"ref": ref, "old_score": delta.old_score, "new_score": delta.new_score, "delta": delta.score_delta,
            "regressed": delta.regressed, "new_findings": [_finding_dict(f) for f in delta.new_findings],
            "fixed_findings": [_finding_dict(f) for f in delta.fixed_findings]}


def _render_one(fmt: str, report, delta=None, ref: str = "", color=None, verbose: bool = False) -> str:
    """Render a single report; with a baseline delta, text/markdown/json carry the comparison."""
    if fmt == "text":
        out = render_text(report, color=color, verbose=verbose)
        if delta is not None:
            out = out.rstrip("\n") + f"\n\nSince {ref}:\n" + baseline.render_delta_text(delta)
        return out
    out = FORMATS[fmt](report)
    if delta is not None and fmt in ("markdown", "md"):
        out = out.rstrip("\n") + f"\n\n### \u0394 vs `{ref}`\n\n" + baseline.render_delta_markdown(delta)
    elif delta is not None and fmt == "json":
        data = json.loads(out)
        data["baseline"] = _delta_dict(delta, ref)
        out = json.dumps(data, indent=2, ensure_ascii=False, default=str)
    return out


BATCH_EXT = {".html": "html", ".htm": "html", ".md": "markdown", ".markdown": "markdown", ".json": "json"}
BATCH_RENDER = {
    "text": lambda items, color=False: batch.render_batch_text(items, color=color),
    "markdown": lambda items, color=False: batch.render_batch_markdown(items),
    "json": lambda items, color=False: batch.render_batch_json(items),
    "html": lambda items, color=False: batch.render_batch_html(items),
}


def _write(path: str, content: str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(content, encoding="utf-8")


def _guard_outputs(paths: list[str], roots: list[str], force: bool) -> None:
    """Refuse -o paths that would overwrite a tracked file or the README of a scanned local repository."""
    if force or not paths:
        return
    for root in roots:
        try:
            repo = Repo(root)
        except (NotADirectoryError, FileNotFoundError, OSError):
            continue
        tracked = set(repo.tracked_files or ())
        readme = repo.readme_path
        for path in paths:
            try:
                rel = Path(path).resolve().relative_to(repo.root).as_posix()
            except (ValueError, OSError):
                continue
            if not Path(path).resolve().is_file():
                continue
            if rel in tracked or rel == readme or Path(rel).name.lower().startswith("readme"):
                raise ValueError(f"refusing to overwrite '{path}': it is a {'README' if rel == readme else 'git-tracked file'}"
                                 f" of the scanned repository (use --force to allow)")


def _docs_limit_note(report, root: str, all_docs) -> str | None:
    enabled = bool(all_docs) if all_docs is not None else bool(report.config.get("all_docs"))
    if not enabled:
        return None
    try:
        found = len(rules._extra_doc_paths(Repo(root)))
    except (OSError, ValueError):
        return None
    if found >= rules.MAX_ALL_DOCS:
        return (f"note: --all-docs checked only the first {rules.MAX_ALL_DOCS} Markdown files; "
                f"the rest were skipped")
    return None


def _cmd_scan(args) -> int:
    targets = args.targets or ["."]
    single = len(targets) == 1
    if args.fail_on_regression and not args.baseline:
        raise ValueError("--fail-on-regression needs --baseline REF")
    if args.baseline and not (single and not remote.is_remote(targets[0])):
        raise ValueError("--baseline works with exactly one local directory")
    if not single:
        return _cmd_scan_batch(args, targets)
    for path in args.output:
        _format_for(path, None)  # fail fast on unsupported extensions
    if remote.looks_like_url(targets[0]) and not remote.is_remote(targets[0]):
        raise ValueError(remote.target_error(targets[0]))
    if not remote.is_remote(targets[0]):
        _guard_outputs(args.output, [targets[0]], args.force)
    no_color = args.no_color or os.environ.get("TERM") == "dumb"
    kwargs = {"config_path": args.config, "online": args.online, "extra_disable": _split(args.disable),
              "only": _split(args.only) or None, "online_timeout": args.timeout, "all_docs": args.all_docs}
    target = targets[0]
    docs_note = None
    if remote.is_remote(target):
        with remote.clone(target) as cloned:
            report = scan(str(cloned), **kwargs, **remote.scan_extra(scan))
            docs_note = _docs_limit_note(report, str(cloned), args.all_docs)
        report.root = target
    else:
        report = scan(target, **kwargs)
        docs_note = _docs_limit_note(report, target, args.all_docs)
    delta = None
    if args.baseline:
        old = baseline.scan_ref(target, args.baseline, **kwargs)
        delta = baseline.compare(old, report)
    ref = args.baseline or ""
    if not args.quiet:
        fmt = args.format or "text"
        out = _render_one(fmt, report, delta, ref, color=False if no_color else None, verbose=args.verbose)
        sys.stdout.write(out if out.endswith("\n") else out + "\n")
        if fmt == "text" and report.results and all(r.status == "disabled" for r in report.results):
            print("no rules ran: every rule is disabled (check --disable/--only and the config)")
        if fmt == "text" and docs_note:
            print(docs_note)
    for path in args.output:
        fmt = _format_for(path, None)
        content = _render_one(fmt, report, delta, ref, color=False, verbose=True)
        _write(path, content)
        if not args.quiet and (args.format or "text") == "text":
            print(f"  wrote {path} ({fmt})")
    _step_summary(_render_one("markdown", report, delta, ref))
    fail_under = args.fail_under if args.fail_under is not None else report.config.get("fail_under")
    rc = 0
    if fail_under is not None and report.score < fail_under:
        print(f"firstglance: score {report.score} is below --fail-under {fail_under}", file=sys.stderr)
        rc = 1
    if args.fail_on:
        limit = SEVERITY_ORDER[args.fail_on]
        bad = [f for _, f in report.findings if SEVERITY_ORDER[f.severity] <= limit]
        if bad:
            print(f"firstglance: {len(bad)} finding(s) at '{args.fail_on}' or worse", file=sys.stderr)
            rc = 1
    if args.fail_on_regression and delta is not None and delta.regressed:
        print(f"firstglance: regression against {ref} (score {delta.old_score} -> {delta.new_score}, "
              f"{len(delta.new_findings)} new finding(s))", file=sys.stderr)
        rc = 1
    return rc


def _step_summary(markdown: str) -> None:
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary and os.environ.get("FIRSTGLANCE_STEP_SUMMARY", "1") != "0":
        try:
            with open(summary, "a", encoding="utf-8") as fh:
                fh.write(markdown if markdown.endswith("\n") else markdown + "\n")
        except OSError:
            pass


def _cmd_scan_batch(args, targets: list[str]) -> int:
    fmt = args.format or "text"
    if fmt not in ("text", "markdown", "md", "json"):
        raise ValueError(f"batch scans (several targets) support -f text, markdown or json, not '{fmt}'")
    outputs = []
    for path in args.output:
        ext = Path(path).suffix.lower()
        if ext not in BATCH_EXT:
            raise ValueError(f"batch scans can write only .html, .md or .json reports, not '{path}'")
        outputs.append((path, BATCH_EXT[ext]))
    no_color = args.no_color or os.environ.get("TERM") == "dumb"
    _guard_outputs([p for p, _ in outputs], [t for t in targets if not remote.looks_like_url(t)], args.force)
    items = batch.scan_many(targets, config_path=args.config, online=args.online, extra_disable=_split(args.disable),
                            only=_split(args.only) or None, online_timeout=args.timeout, all_docs=args.all_docs)
    if not args.quiet:
        use_color = not no_color and fmt == "text" and sys.stdout.isatty()
        out = BATCH_RENDER["markdown" if fmt == "md" else fmt](items, color=use_color)
        sys.stdout.write(out if out.endswith("\n") else out + "\n")
    for path, kind in outputs:
        _write(path, BATCH_RENDER[kind](items))
        if not args.quiet and fmt == "text":
            print(f"  wrote {path} ({kind})")
    _step_summary(batch.render_batch_markdown(items))
    rc = 0
    for i in items:
        if i.report is None:
            print(f"firstglance: {i.target}: {i.error}", file=sys.stderr)
            rc = 1
            continue
        fail_under = args.fail_under if args.fail_under is not None else i.report.config.get("fail_under")
        if fail_under is not None and i.report.score < fail_under:
            print(f"firstglance: {i.target}: score {i.report.score} is below --fail-under {fail_under}", file=sys.stderr)
            rc = 1
        if args.fail_on:
            limit = SEVERITY_ORDER[args.fail_on]
            bad = [f for _, f in i.report.findings if SEVERITY_ORDER[f.severity] <= limit]
            if bad:
                print(f"firstglance: {i.target}: {len(bad)} finding(s) at '{args.fail_on}' or worse", file=sys.stderr)
                rc = 1
    return rc


def _git_root_patch(found, repo) -> str:
    """Unified diff whose file paths are relative to the git top-level, so `git apply` works from there."""
    prefix = repo.git_prefix
    if not prefix:
        return suggest.to_patch(found, repo)
    chunks = []
    for path in sorted({s.path for s in found}):
        part = suggest.to_patch([s for s in found if s.path == path], repo)
        lines = part.splitlines(keepends=True)
        if len(lines) >= 2 and lines[0].startswith("--- a/") and lines[1].startswith("+++ b/"):
            lines[0] = f"--- a/{prefix}{lines[0][6:]}"
            lines[1] = f"+++ b/{prefix}{lines[1][6:]}"
        chunks.append("".join(lines))
    return "".join(chunks)


def _cmd_suggest(args) -> int:
    repo = Repo(args.path)  # raises for a missing directory (exit 2)
    if args.output:
        _guard_outputs([args.output], [args.path], args.force)
    report = scan(args.path, config_path=args.config, all_docs=args.all_docs)
    found = suggest.suggest(report, repo)
    patch = _git_root_patch(found, repo) if found else ""
    if not found or not patch:
        print("No safe suggestions.")
        return 0
    print(f"{len(found)} suggestion(s):")
    for s in found:
        print(f"  {s.path}:{s.line}  {s.rule}")
        print(f"    - {s.old}")
        print(f"    + {s.new}")
        print(f"    why: {s.reason}")
    if args.output:
        _write(args.output, patch)
        print(f"\nWrote patch to {args.output}; apply it with `git apply {args.output}`.")
    else:
        print("\n" + patch, end="")
    return 0


def _cmd_fix(args) -> int:
    only = fixer.normalize_only(_split(args.only))
    for rid in sorted(only or ()):
        if rid not in rules_by_id():
            raise ValueError(f"unknown fix target '{rid}'. Run `firstglance rules` for rule ids")
    report = scan(args.path, config_path=args.config)
    repo = Repo(args.path)
    planned = fixer.plan(report, repo, license_id=args.license, holder=args.author, only=only)
    skipped = getattr(planned, "skipped", [])
    if not planned:
        if skipped:
            print("Nothing to create:")
            for _rule, path, why in skipped:
                print(f"  - {path} skipped: {why}")
        else:
            print("Nothing to create - every file firstglance can generate is already present.")
        return 0
    verb = "Would create" if args.dry_run else "Creating"
    print(f"{verb} {len(planned)} file(s) in {repo.root}:")
    created = 0
    failed = 0
    for pf in planned:
        note = f"  - {pf.note}" if pf.note else ""
        if args.dry_run:
            print(f"  + {pf.path}  [{pf.rule}]{note}")
            if args.show:
                print(textwrap.indent(pf.content, "      │ ", lambda _line: True))
            continue
        try:
            written = fixer.write_atomic(repo.root, pf.path, pf.content)
        except (OSError, ValueError) as exc:
            failed += 1
            why = exc.strerror if isinstance(exc, OSError) and exc.strerror else str(exc)
            print(f"  ! {pf.path}: {' '.join(why.split())}")
            continue
        if written:
            created += 1
            print(f"  + {pf.path}  [{pf.rule}]{note}")
        else:
            print(f"  = {pf.path} already exists, left untouched")
    for _rule, path, why in skipped:
        print(f"  - {path} skipped: {why}")
    if args.dry_run:
        print("\nNothing was written (dry run).")
        return 0
    after = scan(args.path, config_path=args.config)
    print(f"\nScore: {report.score} → {after.score} (grade {after.grade}). Review the new files before committing.")
    if failed:
        print(f"firstglance: {failed} file(s) could not be written", file=sys.stderr)
        return 1
    return 0


def _custom_rules() -> list:
    """CUS rules from the config in the current directory; silently none when it cannot be loaded."""
    try:
        return custom.build_rules(load_config(Repo("."), None)["custom"])
    except Exception:
        return []


def _cmd_rules(args) -> int:
    all_rules = [*RULES, *_custom_rules()]
    for key, (title, weight) in CATEGORIES.items():
        if args.category and key != args.category:
            continue
        if not any(r.category == key for r in all_rules):
            continue  # e.g. "custom": no rules defined
        print(f"\n{title}  (weight {weight}{', needs --online' if key == 'discoverability' else ''})")
        for r in all_rules:
            if r.category == key:
                tags = " [fix]" if r.fixable else ""
                print(f"  {r.id}  {r.severity:<7}  {r.name:<28} {r.title}{tags}")
    print()
    return 0


def _cmd_explain(args) -> int:
    key = args.rule.strip()
    pool = [*RULES, *_custom_rules()]
    r = next((x for x in pool if x.id == key.upper()), None) or next((x for x in pool if x.name == key.lower()), None)
    if not r:
        print(f"firstglance: unknown rule '{key}'. Run `firstglance rules` for the list.", file=sys.stderr)
        return 2
    cat = CATEGORIES[r.category][0]
    print(f"\n{r.id} {r.name}  ·  {cat}  ·  {r.severity}  ·  {r.points:g} points")
    print(f"\n  {r.title}\n")
    print(textwrap.fill("Why: " + r.why, 88, initial_indent="  ", subsequent_indent="       "))
    print(textwrap.fill("Fix: " + r.fix, 88, initial_indent="  ", subsequent_indent="       "))
    if r.fixable:
        print("\n  `firstglance fix` can create the missing file for you.")
    print(f"\n  Disable with `--disable {r.id}` or `disable = [\"{r.id}\"]` in .firstglance.toml.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
