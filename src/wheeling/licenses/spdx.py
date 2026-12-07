"""Normalise messy licence strings into SPDX identifiers and classify them.

Sources report licences inconsistently: GitHub gives SPDX ids (or
"NOASSERTION"), PyPI gives free text or classifiers, npm gives SPDX
expressions or strings like "BSD". We normalise conservatively: when a string
is ambiguous we pick the *stricter* reading and record a warning.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from wheeling.models import LicenseCategory as C

# SPDX id -> category. Extend freely; unknown ids become UNKNOWN.
CATEGORIES: dict[str, C] = {
    # public domain / equivalent
    "CC0-1.0": C.PUBLIC_DOMAIN, "Unlicense": C.PUBLIC_DOMAIN, "0BSD": C.PUBLIC_DOMAIN,
    "WTFPL": C.PUBLIC_DOMAIN,
    # permissive
    "MIT": C.PERMISSIVE, "MIT-0": C.PERMISSIVE, "ISC": C.PERMISSIVE,
    "BSD-2-Clause": C.PERMISSIVE, "BSD-3-Clause": C.PERMISSIVE,
    "Apache-2.0": C.PERMISSIVE, "Zlib": C.PERMISSIVE, "BSL-1.0": C.PERMISSIVE,
    "PSF-2.0": C.PERMISSIVE, "Python-2.0": C.PERMISSIVE, "Unicode-3.0": C.PERMISSIVE,
    "BlueOak-1.0.0": C.PERMISSIVE, "CC-BY-4.0": C.PERMISSIVE, "X11": C.PERMISSIVE,
    # weak copyleft
    "LGPL-2.1-only": C.WEAK_COPYLEFT, "LGPL-2.1-or-later": C.WEAK_COPYLEFT,
    "LGPL-3.0-only": C.WEAK_COPYLEFT, "LGPL-3.0-or-later": C.WEAK_COPYLEFT,
    "MPL-2.0": C.WEAK_COPYLEFT, "EPL-1.0": C.WEAK_COPYLEFT, "EPL-2.0": C.WEAK_COPYLEFT,
    "CDDL-1.0": C.WEAK_COPYLEFT, "CDDL-1.1": C.WEAK_COPYLEFT,
    # strong copyleft
    "GPL-2.0-only": C.STRONG_COPYLEFT, "GPL-2.0-or-later": C.STRONG_COPYLEFT,
    "GPL-3.0-only": C.STRONG_COPYLEFT, "GPL-3.0-or-later": C.STRONG_COPYLEFT,
    "CC-BY-SA-4.0": C.STRONG_COPYLEFT, "EUPL-1.2": C.STRONG_COPYLEFT,
    # network copyleft
    "AGPL-3.0-only": C.NETWORK_COPYLEFT, "AGPL-3.0-or-later": C.NETWORK_COPYLEFT,
    # source-available (NOT open source)
    "BUSL-1.1": C.SOURCE_AVAILABLE, "SSPL-1.0": C.SOURCE_AVAILABLE,
    "Elastic-2.0": C.SOURCE_AVAILABLE, "Commons-Clause": C.SOURCE_AVAILABLE,
    "CC-BY-NC-4.0": C.SOURCE_AVAILABLE, "PolyForm-Noncommercial-1.0.0": C.SOURCE_AVAILABLE,
    # pseudo-id for closed-source target projects
    "Proprietary": C.PROPRIETARY,
}

# Lower-cased alias -> (SPDX id, warning or None)
_ALIASES: dict[str, tuple[str, str | None]] = {
    "mit license": ("MIT", None), "the mit license": ("MIT", None), "expat": ("MIT", None),
    "apache 2.0": ("Apache-2.0", None), "apache-2": ("Apache-2.0", None),
    "apache license 2.0": ("Apache-2.0", None), "apache license, version 2.0": ("Apache-2.0", None),
    "apache software license": ("Apache-2.0", "‘Apache Software License’ assumed to be Apache-2.0"),
    "apache": ("Apache-2.0", "‘Apache’ assumed to be Apache-2.0"),
    "bsd": ("BSD-3-Clause", "‘BSD’ is ambiguous; assumed BSD-3-Clause"),
    "bsd license": ("BSD-3-Clause", "‘BSD License’ is ambiguous; assumed BSD-3-Clause"),
    "new bsd": ("BSD-3-Clause", None), "simplified bsd": ("BSD-2-Clause", None),
    "isc license": ("ISC", None), "mozilla public license 2.0": ("MPL-2.0", None),
    "psf": ("PSF-2.0", None), "python software foundation license": ("PSF-2.0", None),
    "public domain": ("Unlicense", "‘Public domain’ is not recognised everywhere; treated as Unlicense"),
    "unlicensed": ("UNLICENSED", None),  # npm: explicitly NOT licensed for use
    # Ambiguous GPL family: choose the stricter "-only" reading.
    "gpl": ("GPL-3.0-only", "‘GPL’ without a version; assumed GPL-3.0-only"),
    "gplv2": ("GPL-2.0-only", None), "gpl-2.0": ("GPL-2.0-only", "GPL-2.0 version scope unknown; assumed -only"),
    "gplv3": ("GPL-3.0-only", None), "gpl-3.0": ("GPL-3.0-only", "GPL-3.0 version scope unknown; assumed -only"),
    "gpl-2.0+": ("GPL-2.0-or-later", None), "gpl-3.0+": ("GPL-3.0-or-later", None),
    "lgpl": ("LGPL-3.0-only", "‘LGPL’ without a version; assumed LGPL-3.0-only"),
    "lgpl-2.1": ("LGPL-2.1-only", None), "lgpl-3.0": ("LGPL-3.0-only", None),
    "lgplv3": ("LGPL-3.0-only", None), "lgpl-2.1+": ("LGPL-2.1-or-later", None),
    "agpl": ("AGPL-3.0-only", None), "agpl-3.0": ("AGPL-3.0-only", None), "agplv3": ("AGPL-3.0-only", None),
    "agpl-3.0+": ("AGPL-3.0-or-later", None),
    "proprietary": ("Proprietary", None), "closed": ("Proprietary", None),
    "closed-source": ("Proprietary", None),
}

# PyPI trove classifiers -> SPDX
_CLASSIFIERS: dict[str, str] = {
    "MIT License": "MIT", "BSD License": "BSD-3-Clause", "ISC License (ISCL)": "ISC",
    "Apache Software License": "Apache-2.0",
    "Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
    "GNU General Public License v2 (GPLv2)": "GPL-2.0-only",
    "GNU General Public License v2 or later (GPLv2+)": "GPL-2.0-or-later",
    "GNU General Public License v3 (GPLv3)": "GPL-3.0-only",
    "GNU General Public License v3 or later (GPLv3+)": "GPL-3.0-or-later",
    "GNU Lesser General Public License v2 (LGPLv2)": "LGPL-2.1-only",
    "GNU Lesser General Public License v2 or later (LGPLv2+)": "LGPL-2.1-or-later",
    "GNU Lesser General Public License v3 (LGPLv3)": "LGPL-3.0-only",
    "GNU Lesser General Public License v3 or later (LGPLv3+)": "LGPL-3.0-or-later",
    "GNU Affero General Public License v3": "AGPL-3.0-only",
    "GNU Affero General Public License v3 or later (AGPLv3+)": "AGPL-3.0-or-later",
    "The Unlicense (Unlicense)": "Unlicense", "Python Software Foundation License": "PSF-2.0",
    "zlib/libpng License": "Zlib", "Boost Software License 1.0 (BSL-1.0)": "BSL-1.0",
    "Eclipse Public License 2.0 (EPL-2.0)": "EPL-2.0",
}

_CANONICAL = {k.lower(): k for k in CATEGORIES}
_NO_LICENSE = {"", "none", "noassertion", "unknown", "other", "see license", "see license file"}


@dataclass
class ParsedLicense:
    """A licence expression in disjunctive form: alternatives of required ids.

    "MIT OR Apache-2.0"     -> [["MIT"], ["Apache-2.0"]]
    "MIT AND BSD-3-Clause"  -> [["MIT", "BSD-3-Clause"]]
    None                    -> []   (no licence)
    """

    alternatives: list[list[str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def expression(self) -> str | None:
        if not self.alternatives:
            return None
        parts = [" AND ".join(a) for a in self.alternatives]
        if len(parts) == 1:
            return parts[0]
        return " OR ".join(f"({p})" if " AND " in p else p for p in parts)


def normalize_id(raw: str) -> tuple[str | None, str | None]:
    """Map one licence token to an SPDX id. Returns (id_or_None, warning_or_None)."""
    s = raw.strip().strip("()").strip()
    s = re.sub(r"\s+WITH\s+.+$", "", s, flags=re.I)  # drop exceptions (e.g. Classpath)
    low = s.lower()
    if low in _NO_LICENSE:
        return None, None
    if low in _CANONICAL:
        return _CANONICAL[low], None
    if low in _ALIASES:
        return _ALIASES[low]
    if low.startswith("license :: osi approved :: "):
        cls = s.split("::")[-1].strip()
        if cls in _CLASSIFIERS:
            return _CLASSIFIERS[cls], None
    if cls_hit := _CLASSIFIERS.get(s):
        return cls_hit, None
    # Long free-text licences (whole licence pasted into a field)
    for needle, spdx in (("mit license", "MIT"), ("apache license", "Apache-2.0"),
                         ("gnu affero", "AGPL-3.0-only"), ("gnu lesser", "LGPL-3.0-only"),
                         ("gnu general public license", "GPL-3.0-only"),
                         ("mozilla public license", "MPL-2.0"), ("bsd", "BSD-3-Clause")):
        if needle in low and len(low) > 40:
            return spdx, f"Licence detected from free text ({needle!r}); verify manually"
    return s, f"Unrecognised licence ‘{s}’"


def parse(raw: str | None) -> ParsedLicense:
    """Parse a licence string or SPDX expression.

    Supports a single level of OR/AND (enough for real-world package metadata).
    Nested expressions fall back to treating every id as required (AND), which
    is the conservative choice.
    """
    if raw is None or raw.strip().lower() in _NO_LICENSE:
        return ParsedLicense()
    text = raw.strip()
    warnings: list[str] = []

    nested = text.count("(") > 1 or (re.search(r"\bOR\b", text) and re.search(r"\bAND\b", text)
                                     and "(" not in text)
    if nested:
        tokens = re.split(r"\s+(?:AND|OR)\s+", text.replace("(", " ").replace(")", " "))
        alternatives = [[t for t in tokens if t.strip()]]
        warnings.append("Complex licence expression; treated every licence as required")
    elif re.search(r"\s+OR\s+", text):
        alternatives = [re.split(r"\s+AND\s+", p.strip().strip("()")) for p in re.split(r"\s+OR\s+", text.strip("()"))]
    else:
        alternatives = [re.split(r"\s+AND\s+", text.strip("()"))]

    result: list[list[str]] = []
    for alt in alternatives:
        ids: list[str] = []
        for token in alt:
            spdx, warn = normalize_id(token)
            if warn:
                warnings.append(warn)
            if spdx:
                ids.append(spdx)
        if ids:
            result.append(ids)
    return ParsedLicense(alternatives=result, warnings=warnings)


def category(spdx_id: str) -> C:
    if spdx_id == "UNLICENSED":
        return C.NONE
    return CATEGORIES.get(spdx_id, C.UNKNOWN)
