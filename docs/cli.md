# Command line reference

This page lists every command and option of `firstglance` 1.1.0, as printed by `firstglance --help`,
`firstglance scan --help`, `firstglance suggest --help`, `firstglance fix --help`, `firstglance rules --help`
and `firstglance explain --help`. For the overview, see the [README](../README.md).

```
firstglance [-h] [--version] {scan,suggest,fix,rules,explain} ...
```

Running `firstglance` without a command runs `scan` on the current directory.

## Exit codes

| Code | Meaning |
|---:|---|
| `0` | OK. |
| `1` | A `--fail-under`, `--fail-on` or `--fail-on-regression` gate failed, or `fix` could not write a file. |
| `2` | Usage or configuration error: unknown rule, invalid `ignore_links` regex, invalid `[[custom]]` rule, unsupported `-o` extension, `-o` path refused as a git-tracked file or the README (without `--force`), unknown `fix --only` target, unknown git ref for `--baseline`, or a refused URL (scheme, host or embedded credentials). |

## Global options

| Option | Description |
|---|---|
| `-h`, `--help` | Show help and exit. |
| `--version` | Print the version (`firstglance 1.1.0`) and exit. |

## `scan`

```
firstglance scan [-h] [-f {badge,card,html,json,markdown,sarif,shields,text}]
                 [-o FILE] [-v] [-q] [--fail-under N]
                 [--fail-on {error,warning,info}] [--online]
                 [--timeout TIMEOUT] [--config FILE] [--disable RULES]
                 [--only RULES] [--baseline REF] [--fail-on-regression]
                 [--all-docs] [--force] [--no-color]
                 [TARGET ...]
```

Audits one or more targets. A target is a directory or an `https` URL on github.com, gitlab.com, codeberg.org or
bitbucket.org. Several targets produce a batch summary.

| Argument or option | Description |
|---|---|
| `TARGET` | Directory or https URL. Several targets make a batch run. Default: `.`. |
| `-f`, `--format` | Stdout format: `badge`, `card`, `html`, `json`, `markdown`, `sarif`, `shields` or `text` (default: `text`). |
| `-o`, `--output FILE` | Also write a report. The format comes from the extension: `.html`, `.json`, `.md`, `.sarif`, `.svg`. A `.svg` whose name contains `card` is the score card; a `.json` whose name contains `badge` is the shields endpoint. Repeatable. Refuses to overwrite a git-tracked file or the scanned README unless `--force` is given. |
| `-v`, `--verbose` | Show why each finding matters and how to fix it. |
| `-q`, `--quiet` | Print nothing to stdout. |
| `--fail-under N` | Exit `1` if the score is below `N`. |
| `--fail-on {error,warning,info}` | Exit `1` on any finding of this severity or worse. |
| `--online` | Also check external links and GitHub repository metadata. |
| `--timeout TIMEOUT` | Network timeout in seconds for `--online` (default: 8). |
| `--config FILE` | Configuration file (default: `.firstglance.toml` or `[tool.firstglance]` in `pyproject.toml`). For a URL target, the repository's own `.firstglance.toml` is ignored and only this option applies. |
| `--disable RULES` | Rule ids, names or categories to skip. Comma-separated (`--disable FG303,FG304`) or repeated. |
| `--only RULES` | Run only these rules. Repeatable. |
| `--baseline REF` | Also scan git `REF` and show the score difference. Single local target only. |
| `--fail-on-regression` | With `--baseline`: exit `1` if the score dropped or a new error-level finding appeared. Warnings alone do not count. |
| `--all-docs` | Check links, images and anchors in every tracked `.md` file, not just the README. On a documentation site (MkDocs, Docusaurus, VitePress, VuePress, Astro, Jekyll, mdBook) site routes and `{#id}` anchors are not checked outside the README. |
| `--force` | Allow `-o` to overwrite a git-tracked file or the README of the scanned repository. |
| `--no-color` | Disable colored output. |

## `suggest`

```
firstglance suggest [-h] [-o FILE] [--force] [--config FILE]
                    [--all-docs]
                    [path]
```

Proposes README fixes as a unified diff. It never writes to the repository; apply the patch with `git apply`.

| Argument or option | Description |
|---|---|
| `path` | Repository to inspect (default: `.`). |
| `-o`, `--output FILE` | Write only the patch to `FILE`. Without it, the patch is printed with an explanation for each suggestion. Refuses to overwrite a git-tracked file or the scanned README unless `--force` is given. |
| `--force` | Allow `-o` to overwrite a git-tracked file or the README of the scanned repository. |
| `--config FILE` | Configuration file. |
| `--all-docs` | Also consider every tracked Markdown file. |

## `fix`

```
firstglance fix [-h] [-n]
                [--license {MIT,ISC,BSD-2-Clause,BSD-3-Clause}]
                [--author AUTHOR] [--only WHAT] [--config FILE]
                [--show]
                [path]
```

Creates missing files. It never overwrites an existing file.

| Argument or option | Description |
|---|---|
| `path` | Repository to write into (default: `.`). |
| `-n`, `--dry-run` | Show what would be created. |
| `--license {MIT,ISC,BSD-2-Clause,BSD-3-Clause}` | License for a new LICENSE file. |
| `--author AUTHOR` | Copyright holder for a new LICENSE file (default: git `user.name`). |
| `--only WHAT` | Limit to one or more targets: `readme`, `license`, `contributing`, `coc` (or `code-of-conduct`), `security`, `issue-templates`, `pr-template`, `gitignore`, `ci`, `changelog`. Comma-separated, as in `--only license,security`. |
| `--config FILE` | Configuration file. |
| `--show` | With `--dry-run`, print the file contents too. |

## `rules`

```
firstglance rules [-h]
                  [--category {first-impression,accuracy,community,hygiene,metadata,discoverability,custom}]
```

Lists every rule. `--category` limits the list to one category.

## `explain`

```
firstglance explain [-h] rule
```

Shows what one rule checks, why it matters and how to fix it. `rule` is a rule id (`FG204`) or name
(`install-name-mismatch`).
