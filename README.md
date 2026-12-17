<h1 align="center">firstglance</h1>

<p align="center">
  <b>See your repository the way a first-time visitor does, and fix what makes them leave.</b><br>
  A zero-dependency CLI and GitHub Action that checks whether your README tells the truth about your repo.
</p>

<p align="center">
  <a href="https://github.com/atg06/firstglance/actions/workflows/ci.yml"><img src="https://github.com/atg06/firstglance/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://pypi.org/project/firstglance/"><img src="https://img.shields.io/pypi/v/firstglance" alt="PyPI"></a>
  <img src="https://img.shields.io/badge/python-3.11%2B-blue" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/dependencies-0-brightgreen" alt="Zero dependencies">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache%202.0-green" alt="Apache-2.0 license"></a>
</p>

<p align="center">
  <img src="https://raw.githubusercontent.com/atg06/firstglance/main/docs/demo.svg" alt="firstglance scanning a repository: score 69/100 with errors for a broken link, a wrong install command, a license mismatch and a letter-case mismatch" width="760">
</p>

People decide in about ten seconds whether a repository is worth their time. They read the pitch, look for a
screenshot, copy the install command, and click a link or two. If the install command installs a different
package, the screenshot is a broken image, or `docs/Guide.md` 404s, they close the tab and never come back.

Most repo checkers only ask "is there a LICENSE file?". **firstglance compares what your README claims with
what your repository actually contains**, scores the result out of 100, and creates the boring missing files for you.

## Contents

- [What it catches](#what-it-catches)
- [Install](#install)
- [Usage](#usage)
- [Fix the missing files automatically](#fix-the-missing-files-automatically)
- [Get fixes as a patch](#get-fixes-as-a-patch)
- [Catch regressions in pull requests](#catch-regressions-in-pull-requests)
- [Scan any public repo, or many at once](#scan-any-public-repo-or-many-at-once)
- [Dynamic badge](#dynamic-badge)
- [Use it in CI](#use-it-in-ci)
- [Custom rules for your team](#custom-rules-for-your-team)
- [Configuration](#configuration)
- [How the score works](#how-the-score-works)
- [Safety and privacy](#safety-and-privacy)
- [FAQ](#faq)
- [Contributing](#contributing)

## What it catches

**README accuracy: what the README promises vs. what the repo has**

| | Example |
|---|---|
| Install command installs the wrong package | `pip install csv-tidy` while `pyproject.toml` publishes `csvtidy` (pip, pipx, uv, npm, yarn, pnpm, bun, cargo, go, composer, gem, dart) |
| Links and images to files that do not exist | `![demo](docs/demo.gif)` after the GIF was moved |
| Letter-case mismatches | `docs/Guide.md` works on Windows and macOS but 404s on GitHub, where it is `docs/guide.md` |
| Dead heading anchors | a table of contents pointing to `#installation` after the heading became *Install*, including anchors in other Markdown files |
| License disagreement | LICENSE is MIT but `package.json` says `Apache-2.0` |
| Commands that do not exist | `npm run dev`, `make test` or `just deploy` with no such script, target or recipe |
| Template leftovers | `One Paragraph of project description goes here`, the untouched Create React App README, `github.com/your-username/...`, `{{ cookiecutter.project_name }}` |
| Images that break on PyPI | relative image paths in a README that PyPI renders outside the repo |

**First impression:** no one-sentence pitch above the fold, no screenshot or GIF (a logo does not count),
no install or usage section, install instructions buried on line 500, a thin README, code blocks without a
language, images without alt text, skipped heading levels, and walls of badges.

**Community, hygiene and metadata:** LICENSE, CONTRIBUTING, CODE_OF_CONDUCT, SECURITY, issue and PR
templates, .gitignore, CI, tests, changelog, committed junk (`.DS_Store`, `__pycache__`, `node_modules`, a real
`.env`), huge binaries, and package metadata (description, repository URL, license, keywords, PyPI readme).

**With `--online`:** dead external links, plus the GitHub *About* panel (description, at least 3 topics,
website) and whether a release has ever been published.

All 42 rules, with why each one matters and how to fix it: **[docs/rules.md](docs/rules.md)**.
Your own team rules can join them: see [Custom rules for your team](#custom-rules-for-your-team).

## Install

```bash
pipx install firstglance       # or: uv tool install firstglance
```

`pip install firstglance` works too. Python 3.11 or newer, no other dependencies, Windows, macOS and Linux.

## Usage

```bash
firstglance                    # scan the current directory
firstglance path/to/repo -v    # explain why each finding matters and how to fix it
firstglance --online           # also check external links and the GitHub About panel
firstglance --all-docs         # check links and anchors in every tracked Markdown file (doc sites are recognised)
firstglance suggest -o fixes.patch   # README fixes as a unified diff (writes nothing to your files)
firstglance explain FG204      # details for one rule
firstglance rules              # list every rule
```

Every command and option is listed in **[docs/cli.md](docs/cli.md)**.

Write reports in any combination of formats. The format comes from the file extension:

```bash
firstglance -o report.html -o report.json -o badge.svg -o score-card.svg
```

| Output | Use it for |
|---|---|
| text (default) | your terminal |
| `.html` | a self-contained, offline report with filters, gauges and fix hints |
| `.json` | your own tooling |
| `.md` | pull request comments (also written to the GitHub job summary automatically) |
| `.sarif` | GitHub code scanning alerts |
| `.svg` | a shields-style badge for your README, or the score card when the name contains `card` |
| `.json` with `badge` in the name | a shields.io endpoint file for a [dynamic badge](#dynamic-badge) |

The score card looks like this:

<p align="center"><img src="https://raw.githubusercontent.com/atg06/firstglance/main/docs/card.svg" alt="Score card with an overall score gauge and one gauge per category" width="760"></p>

## Fix the missing files automatically

```bash
firstglance fix --dry-run --show   # preview every file and its content
firstglance fix                    # create them
firstglance fix --only license,security --license MIT --author "Ada Lovelace"
```

`fix` creates whatever is missing out of: LICENSE (MIT, ISC, BSD-2-Clause, BSD-3-Clause), CONTRIBUTING.md,
CODE_OF_CONDUCT.md, SECURITY.md (pointing at GitHub private vulnerability reporting), issue forms,
a PR template, a stack-aware `.gitignore`, a CI workflow inferred from your stack (Python, Node with
npm/pnpm/yarn/bun, Rust, Go), CHANGELOG.md, and a starter README.

It **never edits or overwrites an existing file**. On filesystems that support hard links, each file is
written to a temporary file and linked into place atomically. Elsewhere it is created with `O_EXCL`
(create-if-absent), and a partial file is removed if the write fails. Running it twice does nothing the
second time.

The LICENSE follows the license your manifest already declares and uses your `git config user.name` as the
copyright holder. If the manifest declares a license that `fix` does not bundle (Apache-2.0, GPL-3.0, ...), no
LICENSE is written: `fix` prints a message instead, and you can add the official text yourself or pass
`--license`. If no manifest declares a license, MIT is the default.

The starter README contains `TODO` lines, so it is reported as template text (FG208) until you fill them in,
even when your manifest already has a description.

## Get fixes as a patch

`firstglance suggest` proposes fixes for README findings that have one clear answer, as a unified diff. It never
writes to your files. Save the patch, review it, and apply it from the repository root:

```bash
firstglance suggest -o fixes.patch     # or omit -o to print the diff
git apply --stat fixes.patch           # what would change
git apply fixes.patch
```

Each suggestion includes the reason for it. The covered rules are:

| Rule | Suggested fix |
|---|---|
| FG201 link or image target does not exist | the new path, if git history shows a rename; otherwise the single closest file (similarity of at least 0.8) |
| FG202 letter case differs | the real path, spelled the way GitHub reads it |
| FG203 heading anchor does not exist | the single closest heading slug (similarity of at least 0.75) |
| FG204 install command names the wrong package | the name the manifest publishes |
| FG108 code block without a language | a language guessed from the content, such as `bash` for shell commands |

When more than one answer is plausible, no suggestion is made. Names that differ only in digits, such as `v1` and
`v2`, are never suggested as each other's fix.

## Catch regressions in pull requests

Compare the working tree with any git ref to see how a change moved the score:

```bash
firstglance --baseline origin/main                         # score difference, new and fixed findings
firstglance --baseline origin/main --fail-on-regression    # exit 1 if the score dropped or a new error appeared
```

`--baseline` works on one local repository. The tracked files of the ref are read from git objects into a temporary
directory that is deleted afterwards, so your working tree is never touched. `export-ignore` in `.gitattributes`
does not change the baseline, and untracked files that git does not ignore count as part of the working tree.
A finding is matched by rule, file and message, so a finding that moves to another line, or a count that changes,
is not new. A regression is a lower score or a new error-level finding; a new warning on its own is not.

In the GitHub Action, `baseline` defaults to the base branch on `pull_request` events, `fail-on-regression` turns the
comparison into a gate, and `comment` posts the report as one sticky comment that is updated on each push:

```yaml
# .github/workflows/firstglance.yml
name: firstglance
on: pull_request
permissions:
  contents: read
  pull-requests: write     # needed for the sticky pull request comment
jobs:
  firstglance:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: atg06/firstglance@v1
        with:
          baseline: ""               # empty = the pull request's base branch
          fail-on-regression: true   # fail on a lower score or a new error-level finding
          comment: true              # one comment, updated instead of repeated
```

- The base branch is fetched with `git fetch --depth=1`, so the default shallow checkout is enough. A tag or an
  older commit as `baseline` needs `fetch-depth: 0` in `actions/checkout`. A local shallow clone reports an unknown
  ref with the same hint.
- `comment` needs `pull-requests: write` for `GITHUB_TOKEN`. Pull requests from forks get a read-only token, so
  only a warning is printed there. The comment updates only the bot's own sticky comment, and the report is cut at
  60,000 characters with a note that points to the job summary.
- `fail-on-regression` only has an effect when a baseline is set. Push events have none unless you pass `baseline`.
- The `delta` output holds the score change, for example `-3`, `0` or `5`.

## Scan any public repo, or many at once

Targets can be local paths or repository URLs, mixed in one command:

```bash
firstglance https://github.com/octocat/Hello-World                 # clone, scan, delete the clone
firstglance ./my-repo https://gitlab.com/group/project -o leaderboard.html
```

- Only `https://` URLs on github.com, gitlab.com, codeberg.org and bitbucket.org are accepted. Any other scheme
  or host is refused with exit code `2`. URLs that contain credentials are refused too, and the password is masked
  in the message. For URL targets the repository's own `.firstglance.toml` is ignored, so only `--config` applies.
- The clone is shallow (`--depth 1`, one branch, no tags), with hooks and fsmonitor disabled and submodules not
  fetched. It lives in a temporary directory that is always removed, and it runs under a timeout.
- With several targets, firstglance prints a summary ranked by score (repository, score, grade, errors, warnings,
  category scores). `-o leaderboard.html` writes the same ranking as one HTML page, `-o summary.md` as Markdown,
  and `-f json` as a JSON array.
- A clone that fails only fails its own row; the other targets are still scanned.

## Dynamic badge

`firstglance -o firstglance-badge.json` writes a [shields.io endpoint](https://shields.io/badges/endpoint-badge)
file: `schemaVersion`, `label`, `message` (the score and grade) and `color`. Generate it in a workflow that runs on
your default branch, commit it, and point a shields badge at its raw URL:

```markdown
![firstglance](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/OWNER/REPO/main/firstglance-badge.json)
```

Replace `OWNER/REPO` with your repository. The name must contain `badge` and end in `.json`; `-f shields` prints the
same JSON to stdout.

## Use it in CI

### GitHub Action

```yaml
# .github/workflows/firstglance.yml
name: firstglance
on: [push, pull_request]
permissions:
  contents: read
jobs:
  firstglance:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: atg06/firstglance@v1
        with:
          fail-under: 80        # optional: fail below this score
          fail-on: error        # optional: fail on any error-level finding
          # online: true        # optional: dead links + About panel checks
```

The report appears in the job summary, and the `score` and `grade` outputs are available to later steps.
The action installs firstglance into a private virtual environment under `$RUNNER_TEMP` and leaves your job's
Python alone (`setup-python` runs with `update-environment: false`).
To get inline code-scanning alerts, add `sarif: firstglance.sarif` and upload that file with
`github/codeql-action/upload-sarif`.

### pre-commit

```yaml
repos:
  - repo: https://github.com/atg06/firstglance
    rev: v1.0.0
    hooks:
      - id: firstglance
```

The hook runs when the README, LICENSE, manifests or community files change, and fails on error-level findings.

### Anything else

```bash
pipx run firstglance --fail-under 80 -o firstglance.json
```

Exit codes:

- `0`: ok.
- `1`: a `--fail-under`, `--fail-on` or `--fail-on-regression` gate failed, or `fix` could not write a file.
- `2`: usage or configuration error, such as an unknown rule in `disable` or `[severity]`, an invalid
  `ignore_links` regex, an output path with an unsupported extension (`-o report.pdf`), an `-o` path that would overwrite a tracked file
  or the README (without `--force`), an unknown git ref for `--baseline`, a refused URL, or an unknown
  `fix --only` target.

## Custom rules for your team

Add `[[custom]]` tables to `.firstglance.toml` for checks that only your organisation cares about:

```toml
[[custom]]
id = "CUS001"                        # CUS + 1 to 4 digits
title = "Repository has a CODEOWNERS file"
severity = "warning"                 # error | warning | info (default: warning)
points = 10                          # 1 to 50 (default: 5)
require_files = [".github/CODEOWNERS"]
fix = "Add .github/CODEOWNERS listing the maintainers."

[[custom]]
id = "CUS002"
title = "README must not contain TODO markers"
severity = "error"
readme_must_not_match = "(?i)\\bTODO\\b"

[[custom]]
id = "CUS003"
title = "README has a Security section"
severity = "info"
require_sections = ["Security"]

[[custom]]
id = "CUS004"
title = "No committed .env files"
forbid_files = ["**/.env"]
```

Each rule uses exactly one check: `require_files` and `forbid_files` (gitignore-style globs), `readme_must_match`
and `readme_must_not_match` (regular expressions), or `require_sections` (heading names, case-insensitive). Regular expressions run in a separate process with a 2-second
timeout; a pattern that exceeds it is reported as a finding. Glob patterns match in linear time.
Custom rules form their own category, weighted 10 in the score, and count only when you define at least one.
An invalid definition, such as a duplicate id or an unknown key, exits with code `2`.

## Configuration

Put a `.firstglance.toml` in the repository root, or a `[tool.firstglance]` table in `pyproject.toml`:

```toml
disable = ["FG303", "no-pr-template", "metadata"]   # rule ids, rule names or whole categories
fail_under = 85
all_docs = true                                       # same as --all-docs
ignore_links = ["^https://internal\\.example\\.com/"] # regexes skipped by --online

[severity]
FG106 = "warning"                                     # error | warning | info
```

Keys in `disable` and `[severity]` can be rule ids, rule names or categories. An unknown key or rule name
is a configuration error (exit code `2`), so a typo fails loudly instead of being ignored.

To silence a rule for one README, add a comment anywhere in it: `<!-- firstglance-disable FG103 -->`.

## How the score works

Each category is scored on its own and then weighted:

| Category | Weight |
|---|---:|
| First impression | 30 |
| README accuracy | 25 |
| Community | 20 |
| Project hygiene | 15 |
| Package metadata | 10 |
| Discoverability (only with `--online`) | 10 |
| Custom (only when you define `[[custom]]` rules) | 10 |

Rules that do not apply are left out instead of counting as a pass or a fail. An awesome-list without code
is not asked for tests, and a repository without a package manifest has no metadata category. A repository
without a README is capped at 39 whatever else it has. Grades: A 90+, B 80+, C 70+, D 60+, F below 60.
The *Quick wins* list ranks the failing rules by how many points each would add back.

## Safety and privacy

- **Offline by default.** The network is used only for `--online` checks and for cloning a repository URL that you pass in.
- **Never executes your code.** `setup.py` is read as text, never run. The only program it starts is `git`,
  with repository-controlled command hooks (fsmonitor, hooks path, pager, external diff) switched off, so
  scanning an untrusted clone is safe. `git` is located only through absolute `PATH` entries, so a `git`
  executable inside the scanned repository (such as `git.exe` on Windows) is never run.
- **Contained reads.** Symlinks that resolve outside the repository are not read, and nothing under `.git` is.
- **Read-only scan.** `scan` never writes to the repository. `fix` only creates files that do not exist yet, and
  `suggest` only prints a diff or writes the patch file you name. `-o` refuses to overwrite a git-tracked file or the
  README unless you pass `--force`.
- **Careful online mode.** It makes plain GET/HEAD requests and skips private and loopback addresses (including
  after redirects). A `GITHUB_TOKEN` (or `GH_TOKEN`) is sent only to `api.github.com`, and it is dropped if a
  redirect leads to any other host. With `--online`, it also reads the default community files (CONTRIBUTING,
  CODE_OF_CONDUCT, SECURITY) from the owner's `.github` repository.
- **Safe reports.** Everything taken from the repository is escaped in HTML, Markdown and terminal output, so a hostile README cannot
  inject script, markup or control characters into a report.

## FAQ

**How is this different from a file-presence checklist?**
Checklists tell you a CONTRIBUTING file is missing. firstglance also reads the README the way a visitor
does and checks its claims: that the install command installs *this* package, that every link and image
resolves with the exact letter case, that the anchors exist, that the commands it tells you to run are real,
and that the license on GitHub matches the license on the registry.

**Is a high score a guarantee of stars?**
No. It removes the reasons people leave in the first minute. The project still has to be useful.

**It flagged something that is fine.**
Please [open an issue](https://github.com/atg06/firstglance/issues/new/choose) with the repository URL.
Until it is fixed, disable the rule in `.firstglance.toml`.

**Does it support monorepos?**
Yes: npm, yarn and pnpm workspaces and Cargo workspaces are understood, so `npm i @scope/pkg` is matched
against every workspace package. Run it on a subdirectory to audit one package's README.

## Contributing

Contributions are very welcome. False-positive reports are the most valuable of all.
See [CONTRIBUTING.md](CONTRIBUTING.md) for setup and how to add a rule, and please follow the
[code of conduct](CODE_OF_CONDUCT.md). Security issues: see [SECURITY.md](SECURITY.md).

## License

[Apache-2.0](LICENSE) © atg06
