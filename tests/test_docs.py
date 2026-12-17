import importlib.util
from pathlib import Path

import pytest

pytestmark = pytest.mark.oz("OZ-012")

ROOT = Path(__file__).resolve().parents[1]


def test_rules_doc_is_up_to_date():
    spec = importlib.util.spec_from_file_location("gen", ROOT / "scripts" / "gen_rules_doc.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert (ROOT / "docs" / "rules.md").read_text(encoding="utf-8") == mod.render(), \
        "docs/rules.md is stale: run python scripts/gen_rules_doc.py"


def test_rule_ids_unique_and_documented():
    from firstglance.rules import CATEGORIES, RULES

    ids = [r.id for r in RULES]
    names = [r.name for r in RULES]
    assert len(ids) == len(set(ids)) and len(names) == len(set(names))
    for r in RULES:
        assert r.category in CATEGORIES
        assert r.title and r.why and r.fix and r.points > 0
        assert r.title[0].isupper() and not r.title.endswith(".")


def test_version_matches_pyproject():
    import tomllib

    from firstglance import __version__

    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert data["project"]["version"] == __version__
