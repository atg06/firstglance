"""License text identification and SPDX expression helpers (offline)."""
# Feature: OZ-002

from __future__ import annotations

import re

# (spdx, all-of phrases, none-of phrases). Order matters: most specific first.
_SIGNATURES: list[tuple[str, tuple[str, ...], tuple[str, ...]]] = [
    ("MPL-2.0", ("mozilla public license", "2.0"), ()),
    ("AGPL-3.0", ("gnu affero general public license", "version 3"), ()),
    ("LGPL-3.0", ("gnu lesser general public license", "version 3"), ()),
    ("LGPL-2.1", ("gnu lesser general public license", "version 2.1"), ()),
    ("LGPL-2.1", ("gnu library general public license",), ()),
    ("GPL-3.0", ("gnu general public license", "version 3"), ("lesser", "affero")),
    ("GPL-2.0", ("gnu general public license", "version 2"), ("lesser", "affero", "version 3")),
    ("MPL-2.0", ("mozilla public license", "2.0"), ()),
    ("EPL-2.0", ("eclipse public license", "2.0"), ()),
    ("EPL-1.0", ("eclipse public license", "1.0"), ()),
    ("Apache-2.0", ("apache license", "version 2.0"), ()),
    ("BSL-1.0", ("boost software license",), ()),
    ("CC0-1.0", ("cc0 1.0",), ()),
    ("Unlicense", ("this is free and unencumbered software released into the public domain",), ()),
    ("WTFPL", ("do what the fuck you want to public license",), ()),
    ("Zlib", ("altered source versions must be plainly marked",), ()),
    ("BSD-3-Clause", ("redistribution and use in source and binary forms", "neither the name"), ()),
    ("BSD-3-Clause", ("redistribution and use in source and binary forms", "may be used to endorse or promote"), ()),
    ("BSD-2-Clause", ("redistribution and use in source and binary forms",), ()),
    ("0BSD", ("permission to use, copy, modify, and/or distribute this software for any purpose with or without fee is hereby granted",),
     ("provided that the above copyright notice",)),
    ("ISC", ("permission to use, copy, modify, and/or distribute this software for any purpose",), ()),
    ("ISC", ("permission to use, copy, modify, and distribute this software for any purpose",), ()),
    ("MIT-0", ("permission is hereby granted, free of charge",), ("the above copyright notice and this permission notice shall be included",)),
    ("MIT", ("permission is hereby granted, free of charge",), ()),
]

_ALIASES = {
    "MIT LICENSE": "MIT", "THE MIT LICENSE": "MIT", "EXPAT": "MIT", "MIT/X11": "MIT",
    "APACHE": "Apache-2.0", "APACHE 2": "Apache-2.0", "APACHE 2.0": "Apache-2.0", "APACHE-2": "Apache-2.0",
    "APACHE LICENSE 2.0": "Apache-2.0", "APACHE LICENSE, VERSION 2.0": "Apache-2.0", "APACHE SOFTWARE LICENSE": "Apache-2.0",
    "APACHE LICENSE VERSION 2.0": "Apache-2.0", "APACHE2": "Apache-2.0", "ASL 2.0": "Apache-2.0",
    "GPL": "GPL-*", "GPLV2": "GPL-2.0", "GPLV3": "GPL-3.0", "GPL2": "GPL-2.0", "GPL3": "GPL-3.0",
    "GPL V3": "GPL-3.0", "GPL V2": "GPL-2.0", "GNU GPL V3": "GPL-3.0", "GNU GPLV3": "GPL-3.0",
    "LGPL": "LGPL-*", "LGPLV3": "LGPL-3.0", "LGPLV2.1": "LGPL-2.1", "AGPL": "AGPL-3.0", "AGPLV3": "AGPL-3.0",
    "BSD": "BSD-*", "BSD LICENSE": "BSD-*", "NEW BSD": "BSD-3-Clause", "MODIFIED BSD": "BSD-3-Clause",
    "SIMPLIFIED BSD": "BSD-2-Clause", "FREEBSD": "BSD-2-Clause", "BSD-3": "BSD-3-Clause", "BSD-2": "BSD-2-Clause",
    "BSD 3-CLAUSE": "BSD-3-Clause", "BSD 2-CLAUSE": "BSD-2-Clause", "3-CLAUSE BSD": "BSD-3-Clause",
    "MPL 2.0": "MPL-2.0", "MPL2": "MPL-2.0", "MPL-2": "MPL-2.0", "MOZILLA PUBLIC LICENSE 2.0": "MPL-2.0",
    "ISC LICENSE": "ISC", "UNLICENSE": "Unlicense", "THE UNLICENSE": "Unlicense", "PUBLIC DOMAIN": "Unlicense",
    "CC0": "CC0-1.0", "BOOST": "BSL-1.0", "ZLIB": "Zlib",
}

_CLASSIFIERS = {
    "MIT License": "MIT", "MIT No Attribution License (MIT-0)": "MIT-0",
    "Apache Software License": "Apache-2.0", "BSD License": "BSD-*",
    "GNU General Public License v3 (GPLv3)": "GPL-3.0", "GNU General Public License v3 or later (GPLv3+)": "GPL-3.0",
    "GNU General Public License v2 (GPLv2)": "GPL-2.0", "GNU General Public License v2 or later (GPLv2+)": "GPL-2.0",
    "GNU Lesser General Public License v3 (LGPLv3)": "LGPL-3.0", "GNU Lesser General Public License v2 or later (LGPLv2+)": "LGPL-2.1",
    "GNU Affero General Public License v3": "AGPL-3.0", "GNU Affero General Public License v3 or later (AGPLv3+)": "AGPL-3.0",
    "Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0", "ISC License (ISCL)": "ISC", "The Unlicense (Unlicense)": "Unlicense",
    "Boost Software License 1.0 (BSL-1.0)": "BSL-1.0", "zlib/libpng License": "Zlib",
    "Eclipse Public License 2.0 (EPL-2.0)": "EPL-2.0",
}

LICENSE_FILE_PATTERNS = ("license", "license.*", "license-*", "license_*", "licence", "licence.*", "licence-*",
                         "*-license", "*-license.*", "*_license", "*_license.*", "*-licence", "*-licence.*",
                         "copying", "copying.*", "unlicense", "unlicense.*")


_GNU_FAMILY = {"AGPL-3.0", "LGPL-3.0", "LGPL-2.1", "GPL-3.0", "GPL-2.0"}
_HEADER_CHARS = 600


def identify(text: str) -> str | None:
    """Return the SPDX id of a license text, or None when unrecognised."""
    t = re.sub(r"\s+", " ", text.lower()).replace("\u2019", "'")
    head = t[:_HEADER_CHARS]
    # The title area decides first: MPL-2.0 mentions the GNU licenses in its body,
    # Apache-2.0 appendices mention other licenses, and so on. The GNU family is
    # matched in the title area only (GPL bodies mention "Lesser"/"Affero").
    for region in (head, t):
        for spdx, required, forbidden in _SIGNATURES:
            gnu = spdx in _GNU_FAMILY
            if gnu and region is not head:
                continue
            scope = head if gnu else t
            if all(p in region for p in required) and not any(p in scope for p in forbidden):
                return spdx
    return None


def normalize_id(token: str) -> str:
    raw = token.strip().strip("()").strip()
    upper = raw.upper()
    if upper in _ALIASES:
        return _ALIASES[upper]
    base = re.sub(r"(-only|-or-later|\+)$", "", raw, flags=re.I)
    canon = {
        "mit": "MIT", "isc": "ISC", "0bsd": "0BSD", "zlib": "Zlib", "unlicense": "Unlicense", "wtfpl": "WTFPL",
        "apache-2.0": "Apache-2.0", "mpl-2.0": "MPL-2.0", "bsl-1.0": "BSL-1.0", "cc0-1.0": "CC0-1.0",
        "gpl-2.0": "GPL-2.0", "gpl-3.0": "GPL-3.0", "lgpl-2.1": "LGPL-2.1", "lgpl-3.0": "LGPL-3.0",
        "agpl-3.0": "AGPL-3.0", "bsd-2-clause": "BSD-2-Clause", "bsd-3-clause": "BSD-3-Clause",
        "epl-2.0": "EPL-2.0", "epl-1.0": "EPL-1.0", "mit-0": "MIT-0",
    }
    return canon.get(base.lower(), base)


def parse_expression(expr: str) -> set[str]:
    """SPDX expression -> set of normalised ids (operators and exceptions dropped)."""
    expr = expr.strip()
    if not expr:
        return set()
    if expr.upper() in _ALIASES or (len(expr.split()) > 1 and not re.search(r"\b(OR|AND|WITH)\b", expr)):
        return {normalize_id(expr)}
    ids = set()
    skip_next = False
    for tok in re.split(r"[\s()/]+", expr):
        if not tok:
            continue
        if skip_next:
            skip_next = False
            continue
        if tok.upper() in ("OR", "AND"):
            continue
        if tok.upper() == "WITH":
            skip_next = True
            continue
        ids.add(normalize_id(tok))
    return ids


def from_classifiers(classifiers: list[str]) -> set[str]:
    ids = set()
    for c in classifiers:
        if c.startswith("License ::"):
            leaf = c.split("::")[-1].strip()
            if leaf in _CLASSIFIERS:
                ids.add(_CLASSIFIERS[leaf])
    return ids


def compatible(a: str, b: str) -> bool:
    """Equality that understands family wildcards such as 'BSD-*'."""
    if a == b:
        return True
    return any(x.endswith("-*") and y.startswith(x[:-1]) for x, y in ((a, b), (b, a)))
