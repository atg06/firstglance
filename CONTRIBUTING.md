# Contributing to firstglance

Thanks for helping! Bug reports, false-positive reports, new rules and docs fixes are all welcome.

## The most useful contribution: a false positive

firstglance judges real repositories, so the best bug report is "it flagged X on this public repo, but X is fine".
Open an issue with the repository URL, the rule id (for example `FG204`) and why the finding is wrong.
A rule that cries wolf is worse than no rule, so these get fixed first.

## Development setup

```bash
git clone https://github.com/atg06/firstglance.git
cd firstglance
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
python -m pip install -e . pytest ruff
```

firstglance has **no runtime dependencies** and supports Python 3.11+. Please keep it that way: use the standard library only.

## Running the checks

```bash
python -m pytest                 # all tests
ruff check src tests scripts     # lint
python scripts/gen_rules_doc.py  # regenerate docs/rules.md after changing a rule
firstglance .                    # the project must keep scoring 95+ on itself
```

## Adding or changing a rule

Rules live in `src/firstglance/rules.py`. Each rule is a function decorated with `@rule(...)` that returns:

- `None` when the rule does not apply to the repository (it is then left out of the score),
- `[]` when the check passes,
- a list of `Finding`s when it fails.

Every rule needs tests for the pass, fail and not-applicable cases (see `tests/test_rules.py`), and a
clear `why` and `fix` text, because that is what users read. Prefer missing a problem over reporting a
false one: when in doubt, return `None`.

Rules must never execute code from the scanned repository or modify it.

## Sending a pull request

1. Fork the repository and create a branch from `main`.
2. Keep the change focused and add tests for it.
3. Make sure `pytest` and `ruff` pass and `docs/rules.md` is regenerated if rules changed.
4. Add a line to `CHANGELOG.md` under *Unreleased*.

By contributing you agree that your contribution is licensed under the Apache-2.0 license and that you will follow
the [code of conduct](CODE_OF_CONDUCT.md).
