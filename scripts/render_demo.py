"""Build docs/demo.svg and docs/card.svg from a scan of a small, deliberately flawed example repo.

    python scripts/render_demo.py
"""

from __future__ import annotations

import html
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from firstglance.engine import scan  # noqa: E402
from firstglance.reporters import render_card, render_text  # noqa: E402

FILES = {
    "README.md": """# csvtidy

csvtidy turns messy spreadsheet exports into clean, typed CSV files.

![csvtidy demo](docs/Demo.gif)

## Install

```bash
pip install csv-tidy
```

## Usage

```bash
csvtidy clean export.csv
npm run docs
```

See the [configuration guide](docs/config.md#options) and [FAQ](docs/faq.md).
""",
    "pyproject.toml": '[project]\nname = "csvtidy"\nversion = "0.3.0"\ndescription = "Clean CSV exports"\n'
                      'readme = "README.md"\nlicense = "Apache-2.0"\n',
    "LICENSE": "MIT License\n\nPermission is hereby granted, free of charge, to any person obtaining a copy of this software, "
               "to deal in the Software without restriction. The above copyright notice and this permission notice "
               "shall be included in all copies or substantial portions of the Software.\n",
    "docs/demo.gif": "GIF89a",
    "docs/config.md": "# Config\n\n## Settings\n",
    "package.json": '{"name": "csvtidy-docs", "private": true, "scripts": {"build-docs": "x"}}',
    "src/csvtidy/__init__.py": "x = 1\n",
    "tests/test_x.py": "def test(): pass\n",
    ".gitignore": "__pycache__/\n",
    "CONTRIBUTING.md": "# Contributing\n",
}

COLORS = {"31": "#ff7b72", "32": "#3fb950", "33": "#d29922", "36": "#58a6ff"}


def ansi_to_svg(text: str, title: str) -> str:
    lines = text.rstrip("\n").split("\n")
    lh, cw, pad_x, top = 19, 8.1, 18, 46
    width = int(max(len(re.sub(r"\033\[[0-9;]*m", "", l)) for l in lines) * cw + pad_x * 2 + 10)
    height = top + lh * len(lines) + 18
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
           f'role="img" aria-label="{html.escape(title)}">',
           f'<rect width="{width}" height="{height}" rx="10" fill="#0d1117"/>',
           f'<rect width="{width}" height="30" rx="10" fill="#161b22"/><rect y="20" width="{width}" height="10" fill="#161b22"/>',
           '<circle cx="20" cy="15" r="6" fill="#ff5f57"/><circle cx="40" cy="15" r="6" fill="#febc2e"/>'
           '<circle cx="60" cy="15" r="6" fill="#28c840"/>',
           f'<text x="{width / 2}" y="19" text-anchor="middle" fill="#8b949e" font-family="ui-sans-serif,system-ui,sans-serif" '
           f'font-size="12">{html.escape(title)}</text>',
           '<g font-family="ui-monospace,SFMono-Regular,Menlo,Consolas,monospace" font-size="13.5" xml:space="preserve">']
    for i, line in enumerate(lines):
        y = top + i * lh
        spans = []
        state = {"fill": "#e6edf3", "bold": False, "dim": False}
        pos = 0
        for m in re.finditer(r"\033\[([0-9;]*)m|([^\033]+)", line):
            if m.group(2) is not None:
                seg = m.group(2)
                attrs = f'fill="{state["fill"]}"'
                if state["bold"]:
                    attrs += ' font-weight="700"'
                if state["dim"]:
                    attrs += ' fill-opacity=".55"'
                spans.append(f"<tspan {attrs}>{html.escape(seg)}</tspan>")
                pos += len(seg)
                continue
            for code in (m.group(1) or "0").split(";"):
                if code in ("0", ""):
                    state = {"fill": "#e6edf3", "bold": False, "dim": False}
                elif code == "1":
                    state["bold"] = True
                elif code == "2":
                    state["dim"] = True
                elif code in COLORS:
                    state["fill"] = COLORS[code]
        out.append(f'<text x="{pad_x}" y="{y}">{"".join(spans)}</text>')
    out.append("</g></svg>\n")
    return "".join(out)


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "csvtidy"
        for rel, content in FILES.items():
            p = repo / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        report = scan(repo)
        text = render_text(report, color=True)
        text = "\n".join(text.split("\n")[1:])  # drop leading blank line
        (ROOT / "docs" / "demo.svg").write_text(ansi_to_svg("$ firstglance\n" + text, "~/code/csvtidy"), encoding="utf-8")
        (ROOT / "docs" / "card.svg").write_text(render_card(report), encoding="utf-8")
        print(render_text(report, color=False))


if __name__ == "__main__":
    os.environ.pop("NO_COLOR", None)
    main()
