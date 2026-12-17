# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.1.0] - 2026-12-17

### Added

- `--baseline <git-ref>` compares the working tree with a git ref (the ref's tracked files are read from git objects
  into a temporary directory, so `export-ignore` does not affect the result) and shows the score difference plus new
  and fixed findings. Findings match by rule, file and message, so moved lines or changed counts are not new.
  `--fail-on-regression` exits 1 when the score dropped or a new error-level finding appeared; warnings alone do not
  count. An unknown ref exits with code `2`, with a hint to fetch more history on a shallow clone.
- `firstglance suggest`: README fixes as a unified diff (`-o fixes.patch` or stdout), applied with `git apply`.
  Covers FG201 (a renamed target is followed through git history, otherwise the closest file at similarity 0.8 or
  more), FG202 (letter case), FG203 (the closest heading at similarity 0.75 or more), FG204 (the published package
  name) and FG108 (a language guessed from the code block). It never writes to the repository and proposes nothing
  when the answer is ambiguous; names that differ only in digits (v1 and v2) are never suggested for each other.
- GitHub Action inputs `baseline`, `fail-on-regression` and `comment`, and a `delta` output. `comment` posts one
  sticky pull request comment that is updated on each run; it needs `pull-requests: write`.
- Remote and batch scanning: `firstglance <https-url>` shallow-clones a repository from github.com, gitlab.com,
  codeberg.org or bitbucket.org (hooks disabled, temporary directory, timeout), and several targets in one run
  print a summary ranked by score. `-o leaderboard.html`, `-o summary.md` and JSON arrays are supported. A URL that
  contains credentials is refused, and a repository's own `.firstglance.toml` is ignored for URL targets.
- Custom rules: `[[custom]]` tables in `.firstglance.toml` with `require_files`, `forbid_files`,
  `readme_must_match`, `readme_must_not_match` or `require_sections`, scored as their own category (weight 10) when
  defined. Invalid definitions exit with code `2`. Regular expressions run in a separate process with a 2-second
  timeout, and a pattern that times out is reported as a finding.
- `--all-docs` (or `all_docs = true` in the configuration) checks links, images and anchors in every tracked
  Markdown file, reporting each finding with its file and line. On MkDocs, Docusaurus, VitePress, VuePress, Astro,
  Jekyll and mdBook sites, site routes and `{#id}` anchors are not checked outside the README.
- Shields endpoint output: `-o firstglance-badge.json` (or `-f shields`) writes a JSON file for a dynamic badge.

### Security

- `-o` and `suggest -o` refuse to overwrite a git-tracked file or the scanned README unless `--force` is given.
- URLs that contain credentials are refused, and the password is masked in the error message.
- Repository text in HTML, Markdown and terminal output is escaped. The pull request comment updates only the bot's
  own sticky comment and is cut at 60,000 characters.

## [1.0.0] - 2026-12-17

### Added

- `firstglance scan`: 42 rules in six categories (first impression, README accuracy, community, project
  hygiene, package metadata, and online discoverability), weighted into a 0-100 score and an A-F grade.
- README accuracy checks that compare what the README claims with the repository: missing link and image
  targets, letter-case mismatches that only break on GitHub, dead heading anchors (also inside other
  Markdown files), install commands that install a different package than the manifest publishes,
  LICENSE/manifest disagreement, `npm run` / `make` / `just` commands that do not exist, and leftover
  template text.
- Manifest support for pyproject.toml, setup.cfg, setup.py (read, never executed), package.json (with npm,
  yarn and pnpm workspaces), Cargo.toml (with workspace inheritance), go.mod, composer.json, gemspec,
  pubspec.yaml and mix.exs.
- Output formats: text, JSON, Markdown, self-contained HTML, SARIF 2.1.0, an SVG badge and an SVG score card.
- `firstglance fix`: creates missing LICENSE (MIT, ISC, BSD-2-Clause, BSD-3-Clause), CONTRIBUTING,
  CODE_OF_CONDUCT, SECURITY, issue and PR templates, .gitignore, a CI workflow, CHANGELOG and a starter
  README. It never overwrites a file and is idempotent. Files are written atomically where hard links are
  supported; elsewhere they are created with `O_EXCL` and a partial file is removed on failure.
- `fix` LICENSE follows the license the manifest declares. If the manifest declares a license that is not
  bundled, no LICENSE is written and a message explains how to add one or pass `--license`. Without a
  declared license, MIT is the default.
- The starter README contains `TODO` lines, so it is reported as template text (FG208) until filled in.
- Exit codes: `0` ok; `1` a `--fail-under` or `--fail-on` gate failed, or `fix` could not write a file;
  `2` usage or configuration error (unknown rule, invalid `ignore_links` regex, unsupported `-o` extension,
  unknown `fix --only` target).
- Configuration through `.firstglance.toml` or `[tool.firstglance]`, and `<!-- firstglance-disable ... -->`
  comments in the README. Keys in `disable` and `[severity]` may be rule ids, rule names or categories, and
  an unknown key or rule is an error.
- `--online`: dead external links and GitHub About-panel checks (description, topics, homepage, releases).
  Community files that exist in the owner's `.github` repository count as present.
- Safety: `git` is located only through absolute `PATH` entries; symlinks that resolve outside the
  repository and anything under `.git` are not read; a `GITHUB_TOKEN` or `GH_TOKEN` is sent only to
  `api.github.com` and dropped on a redirect to any other host.
- GitHub Action with score/grade outputs and job summary. It installs firstglance into its own virtual
  environment under `$RUNNER_TEMP` and leaves the job's Python unchanged. Also a pre-commit hook.
