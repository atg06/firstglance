import subprocess
from pathlib import Path

import pytest

from firstglance.engine import scan


def write_tree(root: Path, files: dict[str, str | bytes]) -> None:
    for rel, content in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            p.write_bytes(content)
        else:
            p.write_text(content, encoding="utf-8")


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


@pytest.fixture
def make_repo(tmp_path):
    counter = {"n": 0}

    def _make(files: dict, use_git: bool = True, commit: bool = True) -> Path:
        counter["n"] += 1
        root = tmp_path / f"repo{counter['n']}"
        root.mkdir()
        write_tree(root, files)
        if use_git:
            git(root, "init", "-q")
            git(root, "config", "user.name", "Test User")
            git(root, "config", "user.email", "test@example.com")
            git(root, "config", "commit.gpgsign", "false")
            if commit:
                git(root, "add", "-A")
                git(root, "commit", "-q", "-m", "init", "--allow-empty")
        return root

    return _make


def status(report, rule_id):
    return next(r for r in report.results if r.rule.id == rule_id).status


def findings(report, rule_id):
    return next(r for r in report.results if r.rule.id == rule_id).findings


@pytest.fixture
def run_scan():
    return scan


GOOD_README = """# goodtool

goodtool turns messy CSV exports into clean, typed tables in one command.

![goodtool converting a CSV](https://raw.githubusercontent.com/example/goodtool/main/docs/demo.png)

## Features

- Detects column types (dates, numbers, booleans) and converts them safely.
- Fixes broken encodings, stray whitespace and duplicate header rows.
- Works as a command line tool and as a Python library.

## Install

```bash
pip install goodtool
```

## Usage

```python
import goodtool
goodtool.clean("data.csv")
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) and the [usage](#usage) section.

## License

[MIT](LICENSE)
"""

MIT = """MIT License

Copyright (c) 2026 Test

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction.

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.
"""

GOOD_FILES = {
    "README.md": GOOD_README,
    "LICENSE": MIT,
    "CONTRIBUTING.md": "# Contributing\n",
    "CODE_OF_CONDUCT.md": "# Code of conduct\n",
    "SECURITY.md": "# Security\n",
    "CHANGELOG.md": "# Changelog\n",
    ".gitignore": "__pycache__/\n",
    ".github/workflows/ci.yml": "name: CI\non: push\njobs: {}\n",
    ".github/ISSUE_TEMPLATE/bug.yml": "name: Bug\n",
    ".github/pull_request_template.md": "## What\n",
    "docs/demo.png": b"\x89PNG\r\n\x1a\n",
    "src/goodtool/__init__.py": "def clean(p):\n    return p\n",
    "tests/test_basic.py": "def test_ok():\n    assert True\n",
    "pyproject.toml": """[project]
name = "goodtool"
version = "1.0.0"
description = "Clean CSV exports"
readme = "README.md"
license = "MIT"
keywords = ["csv"]

[project.urls]
Source = "https://github.com/example/goodtool"
""",
}
