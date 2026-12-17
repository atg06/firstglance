"""Regenerate docs/rules.md from the rule catalogue: python scripts/gen_rules_doc.py"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from firstglance.rules import CATEGORIES, RULES  # noqa: E402


def render() -> str:
    out = ["# Rules", "",
           "Generated from the source by `python scripts/gen_rules_doc.py` - do not edit by hand.", "",
           "Each category is scored separately and weighted into the 0-100 score. Rules that do not apply to a",
           "repository (for example package metadata when there is no package manifest) are left out of the score",
           "instead of counting as a pass or a fail.", ""]
    for key, (title, weight) in CATEGORIES.items():
        rules = [r for r in RULES if r.category == key]
        if not rules:  # e.g. "custom": only scored when the project defines its own rules
            continue
        note = " Only runs with `--online`." if key == "discoverability" else ""
        out += [f"## {title}", "", f"Category id `{key}`, weight {weight}.{note}", ""]
        out += ["| Rule | Severity | Points | What it catches |", "|---|---|---:|---|"]
        for r in rules:
            fix = " (auto-fix)" if r.fixable else ""
            out.append(f"| [`{r.id}`](#{r.id.lower()}) `{r.name}` | {r.severity} | {r.points:g} | {r.title}{fix} |")
        out.append("")
        for r in rules:
            out += [f"### {r.id}", "", f"**{r.title}** - `{r.name}`, {r.severity}.", "", f"*Why it matters:* {r.why}", "",
                    f"*How to fix:* {r.fix}", ""]
    return "\n".join(out).rstrip() + "\n"


if __name__ == "__main__":
    target = Path(__file__).resolve().parents[1] / "docs" / "rules.md"
    target.write_text(render(), encoding="utf-8")
    print(f"wrote {target}")
