"""OZ-012: every SPEC feature id is covered by a marked test and every src module declares its feature."""
import ast
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.oz("OZ-012")

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "ofis" / "spec" / "SPEC.md"
ID_RE = re.compile(r"OZ-\d{3}")


def _spec_ids():
    ids = set()
    for line in SPEC.read_text(encoding="utf-8").splitlines():
        m = re.match(r"\|\s*(OZ-\d{3})\s*\|", line)
        if m:
            ids.add(m.group(1))
    return ids


def _marker_ids(path):
    """OZ ids named in module-level ``pytestmark`` oz markers of a test file."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = set()
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "pytestmark" for t in node.targets):
            for sub in ast.walk(node.value):
                if isinstance(sub, ast.Call) and getattr(sub.func, "attr", "") == "oz":
                    found.update(a.value for a in sub.args if isinstance(a, ast.Constant))
    return found


def _by_module():
    return {p.name: _marker_ids(p) for p in sorted((ROOT / "tests").glob("test_*.py"))}


def test_spec_lists_oz_ids():
    assert len(_spec_ids()) >= 12


def test_every_spec_id_has_a_marked_test_module():
    covered = set().union(*_by_module().values())
    assert _spec_ids() - covered == set()


def test_every_test_module_is_marked():
    assert [n for n, ids in _by_module().items() if not ids] == []


def test_no_unknown_ids_in_markers():
    spec = _spec_ids()
    for name, ids in _by_module().items():
        assert ids <= spec, f"{name} uses ids not in SPEC: {sorted(ids - spec)}"


def test_every_src_module_declares_feature():
    spec = _spec_ids()
    for p in sorted((ROOT / "src" / "firstglance").glob("*.py")):
        m = re.search(r"^# Feature: (OZ-\d{3}(?:, OZ-\d{3})*)\s*$", p.read_text(encoding="utf-8"), re.M)
        assert m, f"{p.name} has no '# Feature:' line"
        ids = set(ID_RE.findall(m.group(1)))
        assert ids <= spec, f"{p.name} uses ids not in SPEC: {sorted(ids - spec)}"
