import pytest

from firstglance.fixer import SUPPORTED_LICENSES, license_text
from firstglance.licenses import compatible, from_classifiers, identify, parse_expression

pytestmark = pytest.mark.oz("OZ-002", "OZ-008")


@pytest.mark.parametrize("spdx", SUPPORTED_LICENSES)
def test_bundled_texts_are_identified(spdx):
    assert identify(license_text(spdx, "Someone", 2026)) == spdx


@pytest.mark.parametrize(
    "text, spdx",
    [
        ("Apache License\nVersion 2.0, January 2004", "Apache-2.0"),
        ("GNU GENERAL PUBLIC LICENSE\nVersion 3, 29 June 2007", "GPL-3.0"),
        ("GNU GENERAL PUBLIC LICENSE\nVersion 2, June 1991", "GPL-2.0"),
        ("GNU LESSER GENERAL PUBLIC LICENSE\nVersion 3", "LGPL-3.0"),
        ("GNU AFFERO GENERAL PUBLIC LICENSE\nVersion 3", "AGPL-3.0"),
        ("Mozilla Public License Version 2.0", "MPL-2.0"),
        ("This is free and unencumbered software released into the public domain.", "Unlicense"),
        ("Boost Software License - Version 1.0", "BSL-1.0"),
        ("Some custom terms", None),
    ],
)
def test_identify(text, spdx):
    assert identify(text) == spdx


def test_parse_expression():
    assert parse_expression("MIT OR Apache-2.0") == {"MIT", "Apache-2.0"}
    assert parse_expression("(MIT AND BSD-3-Clause)") == {"MIT", "BSD-3-Clause"}
    assert parse_expression("GPL-2.0-or-later WITH Classpath-exception-2.0") == {"GPL-2.0"}
    assert parse_expression("Apache License 2.0") == {"Apache-2.0"}
    assert parse_expression("MIT/Apache-2.0") == {"MIT", "Apache-2.0"}
    assert parse_expression("GPLv3") == {"GPL-3.0"}


def test_classifiers_and_compat():
    assert from_classifiers(["License :: OSI Approved :: MIT License"]) == {"MIT"}
    assert compatible("BSD-*", "BSD-3-Clause")
    assert not compatible("MIT", "Apache-2.0")


_GNU_HEAD = {
    "GPL-3.0": "GNU GENERAL PUBLIC LICENSE\n Version 3, 29 June 2007\n\n Copyright (C) 2007 Free Software Foundation",
    "GPL-2.0": "GNU GENERAL PUBLIC LICENSE\n Version 2, June 1991\n\n Copyright (C) 1989, 1991 Free Software Foundation",
    "LGPL-2.1": "GNU LESSER GENERAL PUBLIC LICENSE\n Version 2.1, February 1999",
    "LGPL-3.0": "GNU LESSER GENERAL PUBLIC LICENSE\n Version 3, 29 June 2007",
    "AGPL-3.0": "GNU AFFERO GENERAL PUBLIC LICENSE\n Version 3, 19 November 2007",
}


@pytest.mark.parametrize("spdx", sorted(_GNU_HEAD))
def test_oz002_gnu_header_with_body_mentions(spdx):
    body = "\n\n" + "x " * 400 + "GNU Lesser General Public License GNU Affero General Public License version 3"
    assert identify(_GNU_HEAD[spdx] + body) == spdx


@pytest.mark.parametrize(
    "fname, spdx",
    [("GPL-2", "GPL-2.0"), ("GPL-3", "GPL-3.0"), ("LGPL-2.1", "LGPL-2.1"), ("LGPL-3", "LGPL-3.0"),
     ("Apache-2.0", "Apache-2.0"), ("MPL-2.0", "MPL-2.0")],
)
def test_oz002_system_license_texts(fname, spdx):
    from pathlib import Path

    p = Path("/usr/share/common-licenses") / fname
    if not p.is_file():
        pytest.skip(f"{p} not available")
    assert identify(p.read_text(encoding="utf-8", errors="replace")) == spdx
