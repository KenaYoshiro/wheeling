"""Normalise messy licence strings into SPDX expressions and classify them.

Sources report licences inconsistently. GitHub gives SPDX ids (or "NOASSERTION"). PyPI gives
SPDX expressions, trove classifiers, free text or a whole pasted licence. npm gives
expressions, "SEE LICENSE IN …" or URLs. Maven POMs give licence names. Cargo writes "MIT/Apache-2.0".

The normaliser works in layers, each a general rule rather than a list of strings:

1. Whole-string forms: no licence, a pasted licence text, "SEE LICENSE IN …", a URL.
2. The string as one licence name: an SPDX id, an SPDX licence name ("Eclipse Public
   License - v 2.0"), an alias, or a known family with its version spelled any common way
   ("GPLv3+", "GNU LGPL v2.1", "Apache2", "BSD 3-Clause", "MPLv2.0").
3. Otherwise an expression: AND / OR / WITH and parentheses, plus the informal separators
   "/", "|", "-or-", " + " (OR) and "," / ";" (AND). Lower-case "and" / "or" are only operators
   when every side is a licence on its own, so names like "Terms and Conditions" stay whole.

When a string is ambiguous the stricter reading wins, with a warning ("GPL" → GPL-3.0-only).
Anything unrecognised becomes a LicenseRef-… custom licence, which the rules treat as unknown
(reference only).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from wheeling.models import LicenseCategory as C

_DATA = json.loads(Path(__file__).with_name("spdx_data.json").read_text(encoding="utf-8"))
SPDX_LIST_VERSION: str = _DATA["version"]
_LICENSES: dict[str, list] = _DATA["licenses"]  # id -> [name, deprecated]
_IDS = {k.lower(): k for k in _LICENSES}
_EXCEPTIONS: dict[str, str] = _DATA["exceptions"]  # id -> name
_EXC_IDS = {k.lower(): k for k in _EXCEPTIONS}

# SPDX id -> category. Ids not listed are UNKNOWN (reference only).
CATEGORIES: dict[str, C] = {
    # public domain / equivalent
    "CC0-1.0": C.PUBLIC_DOMAIN, "Unlicense": C.PUBLIC_DOMAIN, "0BSD": C.PUBLIC_DOMAIN,
    "WTFPL": C.PUBLIC_DOMAIN, "PDDL-1.0": C.PUBLIC_DOMAIN, "MIT-0": C.PUBLIC_DOMAIN,
    # permissive
    "MIT": C.PERMISSIVE, "ISC": C.PERMISSIVE, "X11": C.PERMISSIVE, "MIT-CMU": C.PERMISSIVE,
    "BSD-2-Clause": C.PERMISSIVE, "BSD-3-Clause": C.PERMISSIVE, "BSD-2-Clause-Patent": C.PERMISSIVE,
    "BSD-3-Clause-Clear": C.PERMISSIVE, "Apache-2.0": C.PERMISSIVE, "Zlib": C.PERMISSIVE,
    "BSL-1.0": C.PERMISSIVE, "PSF-2.0": C.PERMISSIVE, "Python-2.0": C.PERMISSIVE,
    "Python-2.0.1": C.PERMISSIVE, "Unicode-3.0": C.PERMISSIVE, "Unicode-DFS-2016": C.PERMISSIVE,
    "BlueOak-1.0.0": C.PERMISSIVE, "CC-BY-4.0": C.PERMISSIVE, "UPL-1.0": C.PERMISSIVE,
    "AFL-2.1": C.PERMISSIVE, "AFL-3.0": C.PERMISSIVE, "NCSA": C.PERMISSIVE, "PostgreSQL": C.PERMISSIVE,
    "CNRI-Python": C.PERMISSIVE, "ZPL-2.0": C.PERMISSIVE, "ZPL-2.1": C.PERMISSIVE,
    # weak copyleft
    "LGPL-2.0-only": C.WEAK_COPYLEFT, "LGPL-2.0-or-later": C.WEAK_COPYLEFT,
    "LGPL-2.1-only": C.WEAK_COPYLEFT, "LGPL-2.1-or-later": C.WEAK_COPYLEFT,
    "LGPL-3.0-only": C.WEAK_COPYLEFT, "LGPL-3.0-or-later": C.WEAK_COPYLEFT,
    "MPL-1.1": C.WEAK_COPYLEFT, "MPL-2.0": C.WEAK_COPYLEFT, "EPL-1.0": C.WEAK_COPYLEFT,
    "EPL-2.0": C.WEAK_COPYLEFT, "CDDL-1.0": C.WEAK_COPYLEFT, "CDDL-1.1": C.WEAK_COPYLEFT,
    # strong copyleft
    "GPL-2.0-only": C.STRONG_COPYLEFT, "GPL-2.0-or-later": C.STRONG_COPYLEFT,
    "GPL-3.0-only": C.STRONG_COPYLEFT, "GPL-3.0-or-later": C.STRONG_COPYLEFT,
    "CC-BY-SA-3.0": C.STRONG_COPYLEFT, "CC-BY-SA-4.0": C.STRONG_COPYLEFT,
    "EUPL-1.1": C.STRONG_COPYLEFT, "EUPL-1.2": C.STRONG_COPYLEFT,
    # network copyleft
    "AGPL-3.0-only": C.NETWORK_COPYLEFT, "AGPL-3.0-or-later": C.NETWORK_COPYLEFT,
    # source-available (NOT open source)
    "BUSL-1.1": C.SOURCE_AVAILABLE, "SSPL-1.0": C.SOURCE_AVAILABLE, "Elastic-2.0": C.SOURCE_AVAILABLE,
    "Commons-Clause": C.SOURCE_AVAILABLE, "FSL-1.1-MIT": C.SOURCE_AVAILABLE,
    "FSL-1.1-ALv2": C.SOURCE_AVAILABLE, "CC-BY-NC-4.0": C.SOURCE_AVAILABLE,
    "CC-BY-NC-SA-4.0": C.SOURCE_AVAILABLE, "CC-BY-NC-ND-4.0": C.SOURCE_AVAILABLE,
    "PolyForm-Noncommercial-1.0.0": C.SOURCE_AVAILABLE, "PolyForm-Small-Business-1.0.0": C.SOURCE_AVAILABLE,
    # pseudo-id for closed-source code and closed-source target projects
    "Proprietary": C.PROPRIETARY,
}

_PSEUDO = {"proprietary": "Proprietary", "unlicensed": "UNLICENSED", "commons-clause": "Commons-Clause"}
_NO_LICENSE = {"", "none", "noassertion", "unknown", "other", "n/a", "na", "specified using classifiers",
               "(specified using classifiers)"}

# Deprecated SPDX ids whose meaning is now spelled differently. Ids such as GPL-2.0 and GPL-2.0+
# are handled by rule (-only / -or-later).
_DEPRECATED_FIX = {
    "BSD-2-Clause-FreeBSD": "BSD-2-Clause", "BSD-2-Clause-NetBSD": "BSD-2-Clause",
    "GPL-2.0-with-classpath-exception": "GPL-2.0-only WITH Classpath-exception-2.0",
    "GPL-2.0-with-autoconf-exception": "GPL-2.0-only WITH Autoconf-exception-2.0",
    "GPL-2.0-with-bison-exception": "GPL-2.0-or-later WITH Bison-exception-2.2",
    "GPL-2.0-with-font-exception": "GPL-2.0-only WITH Font-exception-2.0",
    "GPL-2.0-with-GCC-exception": "GPL-2.0-only WITH GCC-exception-2.0",
    "GPL-3.0-with-autoconf-exception": "GPL-3.0-only WITH Autoconf-exception-3.0",
    "GPL-3.0-with-GCC-exception": "GPL-3.0-only WITH GCC-exception-3.1",
    "StandardML-NJ": "SMLNJ", "bzip2-1.0.5": "bzip2-1.0.6",
    "wxWindows": "LGPL-2.0-or-later WITH WxWindows-exception-3.1",
}

# Common names that are neither SPDX ids nor SPDX licence names. Keys are matched after _key().
_ALIASES: dict[str, tuple[str, str | None]] = {
    "expat": ("MIT", None), "mit x11": ("MIT", None),
    "bouncy castle licence": ("MIT", None), "bouncy castle license": ("MIT", None),   # the MIT text verbatim
    "zlib libpng": ("Zlib", None),
    "psf": ("PSF-2.0", None), "psfl": ("PSF-2.0", None), "python": ("Python-2.0", None),
    "iscl": ("ISC", None),
    "al 2.0": ("Apache-2.0", None), "alv2": ("Apache-2.0", None),
    "apl 2.0": ("Apache-2.0", "‘APL 2.0’ read as Apache-2.0 (SPDX's APL, the Adaptive Public License, has no 2.0)"),
    "cc0 1.0 universal": ("CC0-1.0", None), "cc0": ("CC0-1.0", None),
    "eclipse distribution license 1.0": ("BSD-3-Clause", "Eclipse Distribution License 1.0 is BSD-3-Clause"),
    "edl 1.0": ("BSD-3-Clause", "Eclipse Distribution License 1.0 is BSD-3-Clause"),
    "artistic license": ("Artistic-1.0", "‘Artistic License’ without a version; assumed Artistic-1.0"),
    "public domain": ("Unlicense", "‘Public domain’ is not a licence everywhere; treated as Unlicense"),
    # "BSL" is SPDX's Boost licence, but "BSL 1.1" only exists as the Business Source License.
    "bsl 1.1": ("BUSL-1.1", "‘BSL-1.1’ read as the Business Source License 1.1 (BUSL-1.1)"),
    "sspl": ("SSPL-1.0", None), "server side public license": ("SSPL-1.0", None),
    "elastic license 2.0": ("Elastic-2.0", None), "elastic 2.0": ("Elastic-2.0", None),
    "elv2": ("Elastic-2.0", None),
    "fsl 1.1 apache 2.0": ("FSL-1.1-ALv2", None),
    "closed": ("Proprietary", None), "closed source": ("Proprietary", None),
    # PyPI trove classifiers whose wording matches no SPDX name
    "w3c license": ("W3C", None),
}

# Licence exceptions with names SPDX doesn't use, and "WITH" clauses that add restrictions.
_EXC_ALIASES = {
    "classpath exception": "Classpath-exception-2.0", "classpath": "Classpath-exception-2.0",
    "gnu classpath exception": "Classpath-exception-2.0", "cpe": "Classpath-exception-2.0",
    "ce": "Classpath-exception-2.0", "llvm": "LLVM-exception",
    "gcc runtime library exception 3.1": "GCC-exception-3.1",
}
_RESTRICTIONS = {"commons clause": "Commons-Clause"}

_PROPRIETARY = re.compile(
    r"\b(proprietary|commercial|eula|closed[\s-]?source|all rights reserved|licen[cs]e[\s-]agreement"
    r"|terms[\s-](of|and)[\s-](use|service|conditions))\b", re.I)
_URL = re.compile(r"(?:https?://|www\.)\S+|\b[\w-]+(?:\.[\w-]+)*\.(?:org|com|io|net|dev|ms|co|app)\b(?:/\S*)?", re.I)
_NUM = re.compile(r"^\d+(?:\.\d+)*\+?$")
_MONTHS = "january|february|march|april|may|june|july|august|september|october|november|december"


@dataclass
class ParsedLicense:
    """A licence expression in disjunctive form: alternatives of required licences.

    "MIT OR Apache-2.0"     -> [["MIT"], ["Apache-2.0"]]
    "MIT AND BSD-3-Clause"  -> [["MIT", "BSD-3-Clause"]]
    "GPL-2.0-only WITH Classpath-exception-2.0" -> [["GPL-2.0-only WITH Classpath-exception-2.0"]]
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


# --------------------------------------------------------------------------- #
# Keys: one spelling for the many ways a licence name is written
# --------------------------------------------------------------------------- #
def _key(s: str, fold: bool = True) -> str:
    """'The Apache License, Version 2.0' -> 'apache license 2'; 'GPLv3+' -> 'gpl 3+'.

    fold=True also drops trailing ".0" from versions ("2.0" -> "2"), for lookups; the family
    rules keep it, because LGPL "2" and "2.0" are read differently.
    """
    s = s.lower().replace("licence", "license").replace("(r)", " ").replace("®", " ")
    s = re.sub(r"\b(non|no|share)[\s-]+(commercial|derivatives|alike)\b", r"\1\2", s)
    s = re.sub(r"\blicensed\b", "license", s)
    s = re.sub(r"[-\s]plus\b", "+", s)                  # ScanCode keys: gpl-2.0-plus
    s = re.sub(r"[-_/,;:\"'()\[\]]+", " ", s)
    s = re.sub(r"(?<=[a-z]{2})v(?=\d)", " ", s)        # gplv3 -> gpl 3
    s = re.sub(r"(?<=[a-z])(?=\d)", " ", s)            # apache2 -> apache 2
    s = re.sub(r"\b(?:version|ver|v)\.?\s*(?=\d)", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"\.$", "", s)
    if fold:
        s = re.sub(r"\b(\d+)(?:\.0)+(?![\d.])", r"\1", s)
    return re.sub(r"^the ", "", s)


def _base_key(s: str) -> str:
    """A name without versions or the word 'license': 'PolyForm Shield License 1.0.0' -> 'polyform shield'."""
    return " ".join(w for w in _key(s).split() if w != "license" and not _NUM.match(w))


def _build_name_index() -> dict[str, str]:
    index: dict[str, str] = {}
    # Current ids first, so a deprecated id never shadows a current one with the same key.
    for lid, (name, _deprecated) in sorted(_LICENSES.items(), key=lambda kv: kv[1][1]):
        for k in (_key(lid), _key(name), _key(re.sub(r"\s*\([^)]*\)", "", name))):
            index.setdefault(k, lid)
    return index


_AMBIGUOUS_BASES = {"bsl"}  # Boost (SPDX BSL-1.0) or Business Source (BUSL-1.1)


def _build_base_index() -> dict[str, str]:
    """Names with only one SPDX version: 'Universal Permissive License' -> UPL-1.0."""
    found: dict[str, set[str]] = {}
    for lid, (name, _deprecated) in _LICENSES.items():
        bases = {_base_key(re.sub(r"\s*\([^)]*\)", "", name))}
        if re.fullmatch(r"[A-Za-z]{3,}-\d{1,3}(?:\.\d+)*", lid):  # "UPL-1.0" -> "upl"; not "CC0-1.0" -> "cc"
            bases.add(_base_key(lid))
        for b in bases:
            if len(b) < 3 or b in _AMBIGUOUS_BASES:
                continue
            found.setdefault(b, set()).add(lid)
    return {b: ids.pop() for b, ids in found.items() if len(ids) == 1}


_NAMES = _build_name_index()
_BASES = _build_base_index()
_ALIAS_KEYS = {_key(k): v for k, v in _ALIASES.items()}
_EXC_NAMES = {**{_key(n): i for i, n in _EXCEPTIONS.items()}, **{_key(i): i for i in _EXCEPTIONS},
              **{_key(k): v for k, v in _EXC_ALIASES.items()}}


# --------------------------------------------------------------------------- #
# Families: one rule per licence family, any spelling of the version
# --------------------------------------------------------------------------- #
_GNU_WORDS = {"gnu", "general", "public", "license", "lesser", "library", "affero", "gpl", "lgpl", "agpl",
              "or", "later", "newer", "only", "any", "+"}

# (trigger words, other allowed words, version -> id, id when unversioned, warn when unversioned)
_FAMILIES: list[tuple[set[str], set[str], dict[str, str], str, bool]] = [
    ({"apache", "asl"}, {"software", "public", "foundation", "license"},
     {"1": "Apache-1.0", "1.0": "Apache-1.0", "1.1": "Apache-1.1", "2": "Apache-2.0", "2.0": "Apache-2.0"},
     "Apache-2.0", True),
    ({"mozilla", "mpl"}, {"public", "license"},
     {"1": "MPL-1.0", "1.0": "MPL-1.0", "1.1": "MPL-1.1", "2": "MPL-2.0", "2.0": "MPL-2.0"}, "MPL-2.0", True),
    ({"eclipse", "epl"}, {"public", "license"},
     {"1": "EPL-1.0", "1.0": "EPL-1.0", "2": "EPL-2.0", "2.0": "EPL-2.0"}, "EPL-2.0", True),
    ({"cddl", "development"}, {"common", "and", "distribution", "license"},
     {"1": "CDDL-1.0", "1.0": "CDDL-1.0", "1.1": "CDDL-1.1"}, "CDDL-1.1", True),
    ({"ofl"}, {"sil", "open", "font", "license"}, {"1": "OFL-1.0", "1.0": "OFL-1.0", "1.1": "OFL-1.1"},
     "OFL-1.1", True),
    ({"zpl", "zope"}, {"public", "license"},
     {"1.1": "ZPL-1.1", "2": "ZPL-2.0", "2.0": "ZPL-2.0", "2.1": "ZPL-2.1"}, "ZPL-2.1", True),
    ({"mit", "expat"}, {"license"}, {}, "MIT", False),
    ({"isc", "iscl"}, {"license"}, {}, "ISC", False),
    ({"zlib"}, {"libpng", "license"}, {}, "Zlib", False),
    ({"unlicense"}, {"license"}, {}, "Unlicense", False),
    ({"psf", "psfl", "foundation"}, {"python", "software", "license"},
     {"2": "PSF-2.0", "2.0": "PSF-2.0"}, "PSF-2.0", False),
]


def _gnu(words: list[str]) -> tuple[str, str | None] | None:
    plain = {w for w in words if not _NUM.match(w)}
    if not plain <= _GNU_WORDS or not (plain & {"gpl", "lgpl", "agpl"} or {"general", "public"} <= plain):
        return None
    if len(plain & {"gpl", "lgpl", "agpl"}) > 1 or any(
            w == "or" and (i + 1 == len(words) or words[i + 1] not in {"later", "newer", "any", "lesser"})
            for i, w in enumerate(words)):
        return None  # two licences ("LGPL-2.0-or-later OR GPL-2.0-or-later"), not one name
    fam = ("AGPL" if plain & {"affero", "agpl"} else
           "LGPL" if plain & {"lesser", "library", "lgpl"} else "GPL")
    nums = {w.rstrip("+") for w in words if _NUM.match(w)}
    later = "+" in "".join(words) or bool(plain & {"later", "newer"})
    if len(nums) > 1:
        return None
    if not nums:
        lic = f"{fam}-3.0-only"
        return lic, f"‘{fam}’ without a version; assumed {lic}"
    v = nums.pop()
    v = {"1": "1.0", "2": "2.1" if fam == "LGPL" else "2.0", "3": "3.0"}.get(v, v)
    lic = f"{fam}-{v}-{'or-later' if later else 'only'}"
    return (lic, None) if lic in _LICENSES else None


def _bsd(words: list[str]) -> tuple[str, str | None] | None:
    plain = {w for w in words if not _NUM.match(w)}
    allowed = {"bsd", "freebsd", "license", "clause", "new", "modified", "revised", "simplified",
               "two", "three", "four", "original"}
    if not plain & {"bsd", "freebsd"} or not plain <= allowed | {"zero"}:
        return None
    if "zero" in plain or "0" in words:
        return "0BSD", None
    nums = {w for w in words if _NUM.match(w)}
    kinds = set()
    if nums & {"2"} or plain & {"two", "simplified", "freebsd"}:
        kinds.add("BSD-2-Clause")
    if nums & {"3"} or plain & {"three", "new", "modified", "revised"}:
        kinds.add("BSD-3-Clause")
    if nums & {"4"} or plain & {"four", "original"}:
        kinds.add("BSD-4-Clause")
    if nums - {"2", "3", "4"} or len(kinds) > 1:
        return None
    if kinds:
        return kinds.pop(), None
    return "BSD-3-Clause", "‘BSD’ is ambiguous; assumed BSD-3-Clause"


def _cc0(words: list[str]) -> tuple[str, str | None] | None:
    vocab = {"cc", "0", "1.0", "1", "universal", "creative", "commons", "zero", "public", "domain", "dedication",
             "license"}
    if set(words) <= vocab and ({"cc", "0"} <= set(words) or {"creative", "zero"} <= set(words)):
        return "CC0-1.0", None
    return None


def _family(words: list[str], text: str) -> tuple[str, str | None] | None:
    if hit := _gnu(words) or _bsd(words) or _cc0(words):
        return hit
    plain = {w for w in words if not _NUM.match(w) and w != "+"}
    nums = {w.rstrip("+") for w in words if _NUM.match(w)}
    for triggers, extra, versions, default, warn in _FAMILIES:
        if not plain & triggers or not plain <= triggers | extra or len(nums) > 1:
            continue
        if nums:
            lic = versions.get(nums.pop())
            return (lic, None) if lic else None
        return default, f"‘{text}’ has no version; assumed {default}" if warn else None
    return None


# --------------------------------------------------------------------------- #
# One licence
# --------------------------------------------------------------------------- #
def _undeprecate(lid: str) -> tuple[str, str | None]:
    if not _LICENSES.get(lid, [None, 0])[1]:
        return lid, None
    if lid in _DEPRECATED_FIX:
        return _DEPRECATED_FIX[lid], None
    if lid.endswith("+") and (later := f"{lid[:-1]}-or-later") in _LICENSES:
        return later, None
    if (only := f"{lid}-only") in _LICENSES:
        return only, f"{lid} doesn't say whether later versions are allowed; assumed {only}"
    return lid, None


def _exact(t: str) -> tuple[str, str | None] | None:
    low = t.lower()
    if low in _PSEUDO:
        return _PSEUDO[low], None
    if low in _IDS:
        return _undeprecate(_IDS[low])
    if low.endswith("+") and low[:-1] in _IDS:  # "EUPL-1.1+": SPDX's "or later" operator
        lid = _IDS[low[:-1]]
        if (later := f"{lid.removesuffix('-only')}-or-later") in _LICENSES:
            return later, None
        return f"{lid}+", None
    return None


def _from_url(url: str) -> tuple[str, str | None]:
    low = url.lower().rstrip("/")
    if "mit-license" in low:
        return "MIT", None
    m = re.search(r"opensource\.org/licenses?/([\w.+-]+?)(?:-license)?(?:\.php|\.html)?$", low)
    if m and (hit := _exact(m.group(1)) or _ALIAS_KEYS.get(_key(m.group(1)))):
        return hit
    if m := re.search(r"apache\.org/licenses/license-(\d\.\d)", low):
        return f"Apache-{m.group(1)}", None
    if m := re.search(r"gnu\.org/licenses/((?:a|l)?gpl)(?:-(\d\.\d))?", low):
        fam, v = m.group(1).upper(), m.group(2) or "3.0"
        return f"{fam}-{v}-only", None
    path = re.sub(r"[-_/.]+", " ", low.split("://")[-1])
    if _PROPRIETARY.search(path) or "software license" in path:
        return "Proprietary", f"Licence given only as a link ({url}); it reads as a proprietary licence"
    return _custom(url), f"Licence given only as a link ({url}); review it manually"


def _custom(text: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9.]+", "-", text).strip("-.")[:60].strip("-.")
    return f"LicenseRef-{slug or 'custom'}"


def _unique(text: str) -> tuple[str, str | None] | None:
    """A licence name with only one SPDX version, written without a version (or SPDX has none)."""
    lid = _BASES.get(_base_key(text))
    if lid is None:
        return None
    stated = {w for w in _key(text).split() if _NUM.match(w)}
    own = {w for w in _key(f"{lid} {_LICENSES[lid][0]}").split() if _NUM.match(w)}
    if stated and own and stated != own:
        return None  # "Adobe-2" is not Adobe-2006
    return _undeprecate(lid)


def _resolve(text: str, strict: bool) -> tuple[bool, str | None, str | None]:
    """One licence. Returns (recognised, id or None for 'no licence', warning).

    With strict=True nothing is guessed: unrecognised text comes back (False, None, None) so the
    caller can try reading it as an expression instead.
    """
    t = text.strip().strip("'\"`").strip()
    if t.lower() in _NO_LICENSE:
        return True, None, None
    if re.fullmatch(r"(?:DocumentRef-[\w.-]+:)?LicenseRef-[\w.-]+", t):
        return True, t, None
    if hit := _exact(t):
        return True, *hit
    if re.match(r"see\b", t, re.I):
        return True, _custom("see-license"), f"Licence given as ‘{t}’; read the referenced file before reusing"
    k, raw_k = _key(t), _key(t, fold=False)
    plus = k.endswith("+") and not k.startswith(("gpl", "lgpl", "agpl", "gnu"))
    k, raw_k = (k.rstrip("+ "), raw_k.rstrip("+ ")) if plus else (k, raw_k)
    hit = (_ALIAS_KEYS.get(k) or _gnu(raw_k.split()) or (_undeprecate(_NAMES[k]) if k in _NAMES else None)
           or _family(raw_k.split(), t) or _unique(t))
    if hit:
        return True, (f"{hit[0]}+" if plus else hit[0]), hit[1]
    if t.startswith("(") and t.endswith(")"):
        return _resolve(t[1:-1], strict)
    inner = re.findall(r"\(([^()]*)\)", t)
    for part in inner:  # "CeCILL Licence, version 2.1 (CeCILL-2.1)": a bracketed SPDX id is the most precise part
        if (hit := _exact(part.strip())) and part.strip().lower() not in _PSEUDO:
            return True, *hit
    bare = re.sub(r"\s*\([^)]*\)", "", t).strip()
    if bare and bare != t and (r := _resolve(bare, True))[0]:
        return r
    for part in inner:  # "Python License (CNRI Python License)"
        if (r := _resolve(part, True))[0] and r[1]:
            return r
    if re.search(r"(\*|[\s-](like|style|derived|based|inspired)\b)", t, re.I):
        return True, _custom(t), f"‘{t}’ is similar to a known licence but not the same; review it manually"
    if m := re.match(r"^(?:partially |also |dual |)licen[cs]ed under (?:the )?(?:terms of (?:the )?)?(.+)$", t, re.I):
        return _resolve(m.group(1), strict)
    if re.fullmatch(r"(licen[cs]e|copying)(\.(md|txt|rst))?", t, re.I):
        return True, _custom("file"), "The licence is only a file in the repository; review it manually"
    if (m := re.fullmatch(r"licen[cs]e[._-](\w+)", t, re.I)) and (r := _resolve(m.group(1), True))[0]:
        return r
    if (m := re.fullmatch(r"(.+)\.(?:txt|md|rst)", t, re.I)) and (r := _resolve(m.group(1), True))[0]:
        return r  # "gpl-3.0.txt"
    if _URL.fullmatch(t):
        return True, *_from_url(t)
    if strict:
        return False, None, None
    if _PROPRIETARY.search(t):
        return True, "Proprietary", None
    return False, _custom(t), f"Unrecognised licence ‘{t}’; treated as a custom licence"


def _exception(text: str) -> tuple[str, str | None, str | None]:
    """The part after WITH. Returns (kind, value, warning); kind is 'with', 'and' or 'drop'."""
    t = re.sub(r"^the\s+", "", text.strip(), flags=re.I)
    if t.lower() in _EXC_IDS:
        return "with", _EXC_IDS[t.lower()], None
    k = re.sub(r"\bexceptions\b", "exception", _key(t))
    if k in _EXC_NAMES:
        return "with", _EXC_NAMES[k], None
    if k in _RESTRICTIONS:  # "Apache-2.0 WITH Commons-Clause" adds a restriction, it isn't an exception
        return "and", _RESTRICTIONS[k], None
    if "exception" in k:
        return "drop", None, f"Exception ‘{t}’ isn't an SPDX exception; ignored (the stricter reading)"
    return "and", _custom(t), f"‘with {t}’ read as extra licence terms; review them manually"


# --------------------------------------------------------------------------- #
# Expressions
# --------------------------------------------------------------------------- #
DNF = list[list[str]]
_HARD = re.compile(r"(\(|\)|\s+AND\s+|\s+OR\s+|\s+(?i:with)\s+|\s+w/\s*)")
_SOFT_OR = re.compile(r"\s*/\s*|\s*\|\s*|\s*-or-\s*|\s+\+\s+", re.I)
_SOFT_AND = re.compile(r"\s*[,;]\s*")
_SOFT_WORD = re.compile(r"\s+(and|or)\s+", re.I)
_NOISE = re.compile(r"^(and |its |their |plus )*dependenc(y|ies)( licen[cs]es)?$|^copyright\b|^see\b"
                    r"|^(inc|ltd|llc|gmbh|corp|co|pty ltd|s\.?a)\.?$", re.I)


def _soft_split(text: str) -> list[str] | None:
    """Split one text run on informal separators. Returns tokens, or None to keep it whole."""
    def ok(piece: str) -> bool:
        r = _resolve(piece, True)
        return r[0] or bool(_PROPRIETARY.search(piece))

    if len(parts := _SOFT_OR.split(text)) > 1 and all(ok(p) for p in parts):
        return [x for p in parts for x in ("OR", p)][1:]
    parts = [p for p in _SOFT_AND.split(text) if p and not _NOISE.match(p)]
    if len(parts) > 1:
        out: list[str] = []
        for p in parts:
            out += ["AND", "(", *(_soft_split(p) or [p]), ")"]
        return out[1:]
    pieces = _SOFT_WORD.split(text)
    if len(pieces) > 1 and all(ok(p) for p in pieces[::2]):
        return [x.upper() if i % 2 else x for i, x in enumerate(pieces)]
    if len(parts) == 1 and parts[0] != text:  # only noise was removed
        return [parts[0]]
    return None


def _tokens(text: str) -> list[str]:
    raw = [t for t in (x.strip() for x in _HARD.split(text)) if t]
    raw = ["WITH" if t.lower() in ("with", "w/") else t for t in raw]
    out: list[str] = []
    for i, t in enumerate(raw):
        if t in ("(", ")", "AND", "OR", "WITH") or _resolve(t, True)[0]:
            out.append(t)
            continue
        split = _soft_split(t)
        if split is None:
            out.append(t)
        elif i + 1 < len(raw) and raw[i + 1] == "WITH":
            out += split  # no brackets, so WITH binds to the last licence ("CDDL + GPLv2 with CPE")
        else:
            out += ["(", *split, ")"]
    return out


def _or(a: DNF, b: DNF) -> DNF:
    seen = {frozenset(x) for x in a}
    out = list(a)
    for x in b:
        if frozenset(x) not in seen:
            seen.add(frozenset(x))
            out.append(x)
    return out


def _and(a: DNF, b: DNF) -> DNF:
    if not a or not b:
        return a or b
    return _or([], [list(dict.fromkeys(x + y)) for x in a for y in b])


class _Parser:
    def __init__(self, tokens: list[str], warnings: list[str]):
        self.tokens, self.pos, self.warnings = tokens, 0, warnings

    def peek(self) -> str | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def take(self) -> str:
        if self.pos >= len(self.tokens):
            raise ValueError("unexpected end")
        self.pos += 1
        return self.tokens[self.pos - 1]

    def parse(self) -> DNF:
        d = self.disj()
        if self.pos != len(self.tokens):
            raise ValueError("trailing tokens")
        return d

    def disj(self) -> DNF:
        d = self.conj()
        while self.peek() == "OR":
            self.take()
            d = _or(d, self.conj())
        return d

    def conj(self) -> DNF:
        d = self.atom()
        while self.peek() == "AND":
            self.take()
            d = _and(d, self.atom())
        return d

    def atom(self) -> DNF:
        t = self.take()
        if t == "(":
            d = self.disj()
            if self.take() != ")":
                raise ValueError("unbalanced")
            return d
        if t in (")", "AND", "OR", "WITH"):
            raise ValueError(f"unexpected {t}")
        _, lic, warn = _resolve(t, False)
        if warn:
            self.warnings.append(warn)
        if self.peek() != "WITH":
            return [[lic]] if lic else []
        self.take()
        kind, exc, warn = _exception(self.take())
        if warn:
            self.warnings.append(warn)
        if not lic or kind == "drop":
            return [[lic]] if lic else []
        if kind == "and":
            return [[lic, exc]]
        return [[f"{base(lic)} WITH {exc}"]]


# --------------------------------------------------------------------------- #
# Whole strings
# --------------------------------------------------------------------------- #
def _from_text(text: str) -> tuple[str, str] | None:
    """Identify a whole licence pasted into a metadata field."""
    t = " ".join(text.lower().split())
    found = None
    if "permission is hereby granted, free of charge" in t:
        found = "MIT"
    elif "redistribution and use in source and binary forms" in t:
        found = ("BSD-4-Clause" if "advertising materials" in t else
                 "BSD-3-Clause" if "neither the name" in t or "endorse or promote" in t else "BSD-2-Clause")
    elif "free and unencumbered software released into the public domain" in t:
        found = "Unlicense"
    elif "apache license" in t and "version 2.0" in t:
        found = "Apache-2.0"
    elif "mozilla public license" in t and "2.0" in t:
        found = "MPL-2.0"
    elif m := re.search(r"gnu (affero |lesser |library )?general public license(?:,? version| as published by the "
                        r"free software foundation,? either version) (\d(?:\.\d)?)", t):
        words = ["gnu", *(m.group(1) or "").split(), "general", "public", "license", m.group(2)]
        hit = _gnu([*words, *(["later"] if "any later version" in t else [])])
        found = hit[0] if hit else None
    elif "permission to use, copy, modify, and/or distribute this software for any purpose" in t:
        found = "ISC" if "provided that the above copyright notice" in t else "0BSD"
    return (found, "Licence identified from its full text; verify it manually") if found else None


def _clean(s: str) -> str:
    s = s.strip().strip("'\"`").strip()
    s = re.sub(r"^(?:license\s*::\s*)?osi approved\s*::\s*|^license\s*::\s*", "", s, flags=re.I)  # classifier
    s = re.sub(r",?\s*\bor\s+(?:\(at your option\)\s+)?(?:any\s+)?later(?:\s+version)?\b", " or later", s, flags=re.I)
    s = re.sub(r"^(?:dual|multi)[\s-]*licen[cs]ed\s*(?:under\s*)?[-:]?\s*", "", s, flags=re.I)
    s = re.sub(r"\(\s*with\s+([^)]*)\)", r" WITH \1", s, flags=re.I)              # "GPLv2 (with X)"
    s = re.sub(r"\+\s*CE\b", " WITH Classpath-exception-2.0", s)                  # Java: "GPLv2+CE"
    if not _URL.fullmatch(s):
        s = re.sub(r"[(<]\s*" + _URL.pattern + r"\s*[)>]|" + _URL.pattern, " ", s, flags=re.I)
    s = re.sub(r"(?<=\S)(?<!\bOR)(?<!\bAND)(?:\s+-\s+|\s*[,;(]\s*|\s+)see\b.*$", "", s, flags=re.I)  # "BSD - See …"
    s = re.sub(r"(?<=\S)[\s,;]+copyright\b.*$", "", s, flags=re.I)
    s = re.sub(r",?\s*as found in\b.*$", "", s, flags=re.I)
    s = re.sub(rf",?\s*\b(?:\d{{1,2}}\s+)?(?:{_MONTHS})\s+(?:\d{{1,2}},?\s+)?\d{{4}}\b", "", s, flags=re.I)
    s = re.sub(r",\s*(?=(?:version|ver\.?|v\.?)\s*\d|\d|with\b)", " ", s, flags=re.I)
    s = re.sub(r"\(\s*\)", " ", s)
    # "General Public License (GPL), Version 2": an abbreviation restating the name, not a sub-expression
    s = re.sub(r"(\w+)\s*\(([A-Za-z]+\d*(?:\.\d+)?)\)", lambda m: m.group(0) if m.group(1) in ("AND", "OR", "WITH")
               else m.group(1), s)
    return re.sub(r"\s+", " ", s).strip(" ,;:-")


def parse(raw: str | None) -> ParsedLicense:
    """Parse a licence string, SPDX expression, classifier, URL or pasted licence text."""
    if raw is None or raw.strip().lower() in _NO_LICENSE:
        return ParsedLicense()
    warnings: list[str] = []
    text = raw.strip()

    if m := re.search(r"SPDX-License-Identifier:\s*([^\n]+?)(?:\s{2,}|\n|$)", text):
        return parse(m.group(1))
    expression_like = re.fullmatch(r"[\w.+:()\s-]+", text) and re.search(r"\s(AND|OR)\s", text)
    if (len(text) > 150 or "\n" in text) and not expression_like:
        if hit := _from_text(text):
            return ParsedLicense([[hit[0]]], [hit[1]])
        return ParsedLicense([[_custom("text")]], ["A custom licence text was given; review it manually"])

    text = _clean(text)
    if re.match(r"see\b", text, re.I):
        return ParsedLicense([[_custom("see-license")]],
                             [f"Licence given as ‘{raw.strip()}’; read the referenced file before reusing"])

    ok, lic, warn = _resolve(text, True)
    if ok:
        return ParsedLicense([[lic]] if lic else [], [warn] if warn else [])
    try:
        alternatives = _Parser(_tokens(text), warnings).parse()
    except ValueError:  # not an expression after all: one (unrecognised) licence
        warnings.clear()
        _, lic, warn = _resolve(text, False)
        alternatives = [[lic]] if lic else []
        warnings += [warn] if warn else []
    return ParsedLicense(alternatives, list(dict.fromkeys(warnings)))


def known_ids() -> set[str]:
    """Every SPDX licence id in the bundled list, plus the pseudo-ids the normaliser produces."""
    return set(_LICENSES) | set(_PSEUDO.values())


def base(lic: str) -> str:
    """The licence without its exception: 'GPL-2.0-only WITH Classpath-exception-2.0' -> 'GPL-2.0-only'."""
    return lic.split(" WITH ", 1)[0]


def category(spdx_id: str) -> C:
    lic = base(spdx_id)
    if lic == "UNLICENSED":
        return C.NONE
    return CATEGORIES.get(lic, CATEGORIES.get(lic.removesuffix("+"), C.UNKNOWN))
