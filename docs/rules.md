# Rules

Generated from the source by `python scripts/gen_rules_doc.py` - do not edit by hand.

Each category is scored separately and weighted into the 0-100 score. Rules that do not apply to a
repository (for example package metadata when there is no package manifest) are left out of the score
instead of counting as a pass or a fail.

## First impression

Category id `first-impression`, weight 30.

| Rule | Severity | Points | What it catches |
|---|---|---:|---|
| [`FG100`](#fg100) `readme-missing` | error | 40 | The repository has no README (auto-fix) |
| [`FG101`](#fg101) `no-title` | warning | 5 | README does not open with a title |
| [`FG102`](#fg102) `no-pitch` | warning | 10 | No one-sentence pitch near the top |
| [`FG103`](#fg103) `no-visual` | warning | 8 | No screenshot, GIF or demo |
| [`FG104`](#fg104) `no-install` | warning | 10 | README never says how to install or run the project |
| [`FG105`](#fg105) `no-usage` | warning | 8 | README shows no usage example |
| [`FG106`](#fg106) `install-buried` | info | 3 | Install instructions are buried deep in the README |
| [`FG107`](#fg107) `thin-readme` | warning | 6 | README is too thin to explain the project |
| [`FG108`](#fg108) `code-no-language` | info | 2 | Code blocks without a language |
| [`FG109`](#fg109) `image-no-alt` | info | 2 | Images without alt text |
| [`FG110`](#fg110) `heading-skip` | info | 2 | Heading levels jump (e.g. # then ###) |
| [`FG111`](#fg111) `badge-wall` | info | 2 | Too many badges |

### FG100

**The repository has no README** - `readme-missing`, error.

*Why it matters:* The README is the landing page. Without one, GitHub shows a bare file list and most visitors leave.

*How to fix:* Add a README.md with a one-line pitch, a screenshot, install and usage. `firstglance fix` writes a starter.

### FG101

**README does not open with a title** - `no-title`, warning.

*Why it matters:* A heading at the top tells visitors they are in the right place and names the project in search results.

*How to fix:* Start the README with `# Project name` (or an <h1> in a centered header).

### FG102

**No one-sentence pitch near the top** - `no-pitch`, warning.

*Why it matters:* Visitors decide in seconds. If the first screen is only badges and a logo, they cannot tell what the project does.

*How to fix:* Put one plain sentence right under the title: what it is, who it is for, why it is different.

### FG103

**No screenshot, GIF or demo** - `no-visual`, warning.

*Why it matters:* Repositories that show the result (screenshot, terminal GIF, short video) earn far more trust than text alone.

*How to fix:* Add a screenshot or a short GIF/asciinema recording right after the pitch.

### FG104

**README never says how to install or run the project** - `no-install`, warning.

*Why it matters:* If a visitor cannot get it running in a minute, the star rarely follows.

*How to fix:* Add an 'Install' (or 'Getting started') section with copy-pasteable commands.

### FG105

**README shows no usage example** - `no-usage`, warning.

*Why it matters:* An example is the fastest proof of value; without one visitors must guess the API or CLI.

*How to fix:* Add a 'Usage' section with the smallest example that does something useful, plus its output.

### FG106

**Install instructions are buried deep in the README** - `install-buried`, info.

*Why it matters:* Most readers never scroll that far; the path to 'it works' should be on the first screens.

*How to fix:* Move the install/quick-start section above long explanations, or add a 'Quick start' near the top.

### FG107

**README is too thin to explain the project** - `thin-readme`, warning.

*Why it matters:* A few lines of text rarely answer 'what is this, why should I care, how do I start'.

*How to fix:* Expand it: pitch, features, install, usage, license. Aim for at least a screenful.

### FG108

**Code blocks without a language** - `code-no-language`, info.

*Why it matters:* Without a language tag GitHub cannot syntax-highlight, and examples look like a wall of grey text.

*How to fix:* Add the language after the fence: ```bash, ```python, ```ts ...

### FG109

**Images without alt text** - `image-no-alt`, info.

*Why it matters:* Alt text is read by screen readers and shown when an image fails to load.

*How to fix:* Describe each image, e.g. `![Dashboard showing ...](docs/screenshot.png)`

### FG110

**Heading levels jump (e.g. # then ###)** - `heading-skip`, info.

*Why it matters:* Skipped levels break the outline GitHub shows in its table-of-contents menu.

*How to fix:* Use consecutive levels: #, ##, ###.

### FG111

**Too many badges** - `badge-wall`, info.

*Why it matters:* A wall of badges pushes the pitch below the fold and dilutes the signal of the important ones.

*How to fix:* Keep the 3-6 badges that matter (CI, version, license, downloads).

## README accuracy

Category id `accuracy`, weight 25.

| Rule | Severity | Points | What it catches |
|---|---|---:|---|
| [`FG201`](#fg201) `broken-relative-link` | error | 12 | Links or images point to files that do not exist |
| [`FG202`](#fg202) `link-case-mismatch` | error | 6 | Link works on Windows/macOS but breaks on GitHub (wrong letter case) |
| [`FG203`](#fg203) `broken-anchor` | warning | 6 | Links to headings that do not exist |
| [`FG204`](#fg204) `install-name-mismatch` | error | 10 | Install command installs a different package than this project |
| [`FG205`](#fg205) `license-mismatch` | error | 8 | LICENSE file and package manifest disagree |
| [`FG206`](#fg206) `unknown-script` | warning | 6 | README runs scripts or targets that do not exist |
| [`FG207`](#fg207) `relative-image-on-registry` | info | 3 | Relative images will break on PyPI / npm / crates.io |
| [`FG208`](#fg208) `placeholder-text` | warning | 8 | Template or placeholder text left in the README |

### FG201

**Links or images point to files that do not exist** - `broken-relative-link`, error.

*Why it matters:* Broken links and missing images are the fastest way to look abandoned.

*How to fix:* Fix the path or restore the file. Paths are relative to the README.

### FG202

**Link works on Windows/macOS but breaks on GitHub (wrong letter case)** - `link-case-mismatch`, error.

*Why it matters:* GitHub paths are case-sensitive. 'Docs/Guide.md' is not 'docs/guide.md' - it 404s for every visitor.

*How to fix:* Match the exact case of the file or directory name.

### FG203

**Links to headings that do not exist** - `broken-anchor`, warning.

*Why it matters:* Table-of-contents and 'see section X' links silently stop working when headings are renamed.

*How to fix:* Update the #fragment to match the heading's GitHub anchor (lowercase, spaces become '-').

### FG204

**Install command installs a different package than this project** - `install-name-mismatch`, error.

*Why it matters:* If `pip install foo` installs something else (or nothing), the very first command a visitor runs fails.

*How to fix:* Use the published name from your manifest, e.g. the [project].name in pyproject.toml or name in package.json.

### FG205

**LICENSE file and package manifest disagree** - `license-mismatch`, error.

*Why it matters:* Users and legal reviewers see one license on GitHub and another on the registry - neither can be trusted.

*How to fix:* Make the manifest's license field match the LICENSE file (use an SPDX id like MIT or Apache-2.0).

### FG206

**README runs scripts or targets that do not exist** - `unknown-script`, warning.

*Why it matters:* `npm run dev` or `make test` failing on the first try is a classic 'this project is broken' moment.

*How to fix:* Rename the command in the README or add the missing script/target.

### FG207

**Relative images will break on PyPI / npm / crates.io** - `relative-image-on-registry`, info.

*Why it matters:* Registries render your README outside the repo, so relative image paths show as broken icons there.

*How to fix:* Use absolute URLs (https://raw.githubusercontent.com/<owner>/<repo>/<branch>/path.png) for images.

### FG208

**Template or placeholder text left in the README** - `placeholder-text`, warning.

*Why it matters:* Unedited template text tells visitors nobody has looked at this repository since it was generated.

*How to fix:* Replace the template sections with real content about this project.

## Community

Category id `community`, weight 20.

| Rule | Severity | Points | What it catches |
|---|---|---:|---|
| [`FG301`](#fg301) `no-license` | error | 30 | No LICENSE file (auto-fix) |
| [`FG302`](#fg302) `no-contributing` | warning | 12 | No contributing guide (auto-fix) |
| [`FG303`](#fg303) `no-code-of-conduct` | info | 5 | No code of conduct (auto-fix) |
| [`FG304`](#fg304) `no-security-policy` | warning | 8 | No security policy (auto-fix) |
| [`FG305`](#fg305) `no-issue-templates` | info | 6 | No issue templates (auto-fix) |
| [`FG306`](#fg306) `no-pr-template` | info | 4 | No pull request template (auto-fix) |

### FG301

**No LICENSE file** - `no-license`, error.

*Why it matters:* Without a license nobody may legally use, copy or contribute to the code - it is not open source.

*How to fix:* Add a LICENSE file. `firstglance fix --license MIT` writes one; choosealicense.com helps you pick.

### FG302

**No contributing guide** - `no-contributing`, warning.

*Why it matters:* Would-be contributors need to know how to build, test and send a change. GitHub links CONTRIBUTING.md on every new issue and PR.

*How to fix:* Add CONTRIBUTING.md (setup, tests, style, how to propose changes).

### FG303

**No code of conduct** - `no-code-of-conduct`, info.

*Why it matters:* A code of conduct signals a welcoming, moderated community and completes GitHub's community profile.

*How to fix:* Add CODE_OF_CONDUCT.md (most projects adopt the Contributor Covenant).

### FG304

**No security policy** - `no-security-policy`, warning.

*Why it matters:* People who find a vulnerability need a private way to report it instead of a public issue.

*How to fix:* Add SECURITY.md explaining how to report privately (e.g. GitHub private vulnerability reporting).

### FG305

**No issue templates** - `no-issue-templates`, info.

*Why it matters:* Templates turn vague 'it doesn't work' issues into reports you can act on.

*How to fix:* Add .github/ISSUE_TEMPLATE/ with bug_report and feature_request forms.

### FG306

**No pull request template** - `no-pr-template`, info.

*Why it matters:* A PR template reminds contributors to describe the change and run the tests.

*How to fix:* Add .github/pull_request_template.md.

## Project hygiene

Category id `hygiene`, weight 15.

| Rule | Severity | Points | What it catches |
|---|---|---:|---|
| [`FG401`](#fg401) `no-gitignore` | warning | 8 | No .gitignore (auto-fix) |
| [`FG402`](#fg402) `no-ci` | warning | 12 | No continuous integration (auto-fix) |
| [`FG403`](#fg403) `no-tests` | warning | 12 | No tests found |
| [`FG404`](#fg404) `no-changelog` | info | 4 | No changelog (auto-fix) |
| [`FG405`](#fg405) `committed-junk` | warning | 8 | Generated or private files are committed |
| [`FG406`](#fg406) `large-files` | info | 4 | Very large files committed to git |

### FG401

**No .gitignore** - `no-gitignore`, warning.

*Why it matters:* Without one, build output, virtualenvs and editor junk end up in commits.

*How to fix:* Add a .gitignore for your stack (`firstglance fix` writes one).

### FG402

**No continuous integration** - `no-ci`, warning.

*Why it matters:* CI proves the project builds and tests pass on every change - and powers the build badge visitors look for.

*How to fix:* Add a workflow in .github/workflows/ that installs and runs the tests (`firstglance fix` writes one).

### FG403

**No tests found** - `no-tests`, warning.

*Why it matters:* Tests are how users (and contributors) know a change did not break things. Many people check for them before adopting a project.

*How to fix:* Add a tests/ directory with at least a smoke test, and run it in CI.

### FG404

**No changelog** - `no-changelog`, info.

*Why it matters:* Users upgrading want to know what changed and whether it breaks them.

*How to fix:* Add CHANGELOG.md (keepachangelog.com format) or publish notes with each GitHub release.

### FG405

**Generated or private files are committed** - `committed-junk`, warning.

*Why it matters:* OS files, caches and dependency folders bloat the repo and look careless; a committed .env may leak secrets.

*How to fix:* `git rm -r --cached <path>` and add the pattern to .gitignore.

### FG406

**Very large files committed to git** - `large-files`, info.

*Why it matters:* Big binaries make every clone slow forever, even after they are deleted.

*How to fix:* Move them to Git LFS or release assets.

## Package metadata

Category id `metadata`, weight 10.

| Rule | Severity | Points | What it catches |
|---|---|---:|---|
| [`FG501`](#fg501) `manifest-no-description` | warning | 10 | Package has no description |
| [`FG502`](#fg502) `manifest-no-repository` | warning | 8 | Package does not link back to the repository |
| [`FG503`](#fg503) `manifest-no-license` | warning | 8 | Package does not declare its license |
| [`FG504`](#fg504) `manifest-no-keywords` | info | 4 | Package has no keywords |
| [`FG505`](#fg505) `pypi-no-readme` | warning | 6 | PyPI page will be empty (no readme in pyproject.toml) |

### FG501

**Package has no description** - `manifest-no-description`, warning.

*Why it matters:* The description is what registries and search results show under the package name.

*How to fix:* Add a one-line description to the manifest.

### FG502

**Package does not link back to the repository** - `manifest-no-repository`, warning.

*Why it matters:* Without a repository URL, people who find the package on a registry cannot find the source, issues or stars.

*How to fix:* Add repository / project.urls.Source pointing at the GitHub repo.

### FG503

**Package does not declare its license** - `manifest-no-license`, warning.

*Why it matters:* Registries show 'license: none', and automated license checks in companies will block the package.

*How to fix:* Set the license field to an SPDX id (MIT, Apache-2.0, ...).

### FG504

**Package has no keywords** - `manifest-no-keywords`, info.

*Why it matters:* Keywords feed registry search; they are cheap discoverability.

*How to fix:* Add 3-8 keywords describing what the package does.

### FG505

**PyPI page will be empty (no readme in pyproject.toml)** - `pypi-no-readme`, warning.

*Why it matters:* PyPI only shows a long description if the build is told which README to use.

*How to fix:* Add `readme = "README.md"` under [project].

## Discoverability (online)

Category id `discoverability`, weight 10. Only runs with `--online`.

| Rule | Severity | Points | What it catches |
|---|---|---:|---|
| [`FG601`](#fg601) `dead-external-link` | warning | 10 | External links in the README are dead |
| [`FG602`](#fg602) `gh-no-description` | warning | 10 | GitHub repository has no description |
| [`FG603`](#fg603) `gh-few-topics` | warning | 8 | GitHub repository has fewer than 3 topics |
| [`FG604`](#fg604) `gh-no-homepage` | info | 3 | No website / docs link in the About panel |
| [`FG605`](#fg605) `gh-no-release` | info | 5 | No GitHub release published |

### FG601

**External links in the README are dead** - `dead-external-link`, warning.

*Why it matters:* Dead docs, demo or homepage links make the project look unmaintained.

*How to fix:* Update or remove the links (404/410 or unreachable host).

### FG602

**GitHub repository has no description** - `gh-no-description`, warning.

*Why it matters:* The 'About' description is shown in search results, social previews and topic pages.

*How to fix:* Set it in the repo's About panel or with `gh repo edit --description "..."`.

### FG603

**GitHub repository has fewer than 3 topics** - `gh-few-topics`, warning.

*Why it matters:* Topics put the repo on GitHub topic pages and in search filters - free, permanent traffic.

*How to fix:* Add 5-10 topics: `gh repo edit --add-topic cli,python,...`.

### FG604

**No website / docs link in the About panel** - `gh-no-homepage`, info.

*Why it matters:* A homepage link gives visitors a next step beyond the code.

*How to fix:* `gh repo edit --homepage https://...` (docs site, demo or package page).

### FG605

**No GitHub release published** - `gh-no-release`, info.

*Why it matters:* Releases show up on the repo page, notify watchers and give users a stable version to download.

*How to fix:* Tag a version and publish a release: `gh release create v0.1.0 --generate-notes`.
