"""Hand labels for the licence dataset (task 2.2).

Each entry maps a raw licence string, exactly as a provider passes it to the normaliser, to:

    (expected, accept, note)

- expected: the correct reading as an SPDX expression. Special values:
    NONE               no licence information at all
    Proprietary        closed or commercial terms (wheeling's own pseudo-id)
    LicenseRef-custom  a licence exists but isn't an SPDX licence (custom text, "see file", a URL…)
  Any `LicenseRef-…` token counts as `LicenseRef-custom` when scoring.
- accept: other readings that are also acceptable, separated by ";" (for ambiguous strings,
  e.g. an unversioned "GPL"). Scoring reports exact and acceptable matches separately.
- note: why, for anything that isn't obvious.

Labelling rules:
1. Use the SPDX meaning when the string is an SPDX id, including deprecated ids
   ("GPL-2.0" means GPL-2.0-only in SPDX).
2. A version without "or later" is labelled "-only"; "-or-later" is accepted only when the
   string is ambiguous.
3. Unversioned GPL/LGPL/AGPL: label the "-only" of the newest version, accept every version.
4. Unqualified "BSD" (including the PyPI classifier): BSD-3-Clause, accept BSD-2-Clause.
5. A list joined by commas or "and" is AND (all apply) unless it plainly says "or".
6. Exceptions: label with WITH when the exception is in the SPDX exception list; ignoring an
   exception is accepted, because that reading is stricter, never looser.
7. Custom and proprietary strings: expected is whichever the string says; the other is accepted,
   since both mean "don't reuse without reading the terms".

These labels are one maintainer's reading, not legal advice. Corrections welcome (open an
issue with a source).
"""

from __future__ import annotations

ANY_GPL = "GPL-2.0-only;GPL-2.0-or-later;GPL-3.0-only;GPL-3.0-or-later"
ANY_LGPL = "LGPL-2.0-only;LGPL-2.1-only;LGPL-2.1-or-later;LGPL-3.0-only;LGPL-3.0-or-later"
ANY_AGPL = "AGPL-3.0-or-later"
BSD = ("BSD-3-Clause", "BSD-2-Clause", "Unqualified BSD; 3-clause assumed (rule 4)")
CUSTOM = ("LicenseRef-custom", "Proprietary", "Custom licence: read the referenced terms")
PROPRIETARY = ("Proprietary", "LicenseRef-custom", "Closed or commercial terms")
NONE = ("NONE", "", "No licence information")

LABELS: dict[str, tuple[str, str, str]] = {
    # --- no licence information -----------------------------------------------------------
    "": NONE,
    "UNKNOWN": NONE,
    "(specified using classifiers)": ("NONE", "", "Placeholder text; the provider should read the classifiers"),
    "UNLICENSED": ("NONE", "UNLICENSED;Proprietary", "npm: explicitly not licensed for use (all rights reserved)"),

    # --- plain SPDX ids ---------------------------------------------------------------------
    "MIT": ("MIT", "", ""), "Apache-2.0": ("Apache-2.0", "", ""), "ISC": ("ISC", "", ""),
    "BSD-3-Clause": ("BSD-3-Clause", "", ""), "BSD-2-Clause": ("BSD-2-Clause", "", ""),
    "MPL-2.0": ("MPL-2.0", "", ""), "GPL-2.0-or-later": ("GPL-2.0-or-later", "", ""),
    "Unlicense": ("Unlicense", "", ""), "MIT-0": ("MIT-0", "", ""),
    "GPL-3.0-or-later": ("GPL-3.0-or-later", "", ""), "LGPL-3.0-or-later": ("LGPL-3.0-or-later", "", ""),
    "LGPL-2.1-or-later": ("LGPL-2.1-or-later", "", ""), "OFL-1.1": ("OFL-1.1", "", ""),
    "LGPL-3.0-only": ("LGPL-3.0-only", "", ""), "PSF-2.0": ("PSF-2.0", "", ""),
    "Unicode-3.0": ("Unicode-3.0", "", ""), "0BSD": ("0BSD", "", ""), "AGPL-3.0-only": ("AGPL-3.0-only", "", ""),
    "CC0-1.0": ("CC0-1.0", "", ""), "FSL-1.1-MIT": ("FSL-1.1-MIT", "", "Functional Source License: source-available"),
    "AGPL-3.0-or-later": ("AGPL-3.0-or-later", "", ""), "BUSL-1.1": ("BUSL-1.1", "", "Source-available"),
    "CC-BY-4.0": ("CC-BY-4.0", "", ""), "ZPL-2.1": ("ZPL-2.1", "", ""), "EUPL-1.2": ("EUPL-1.2", "", ""),
    "Elastic-2.0": ("Elastic-2.0", "", "Source-available"), "GPL-3.0-only": ("GPL-3.0-only", "", ""),
    "LGPL-2.1-only": ("LGPL-2.1-only", "", ""), "WTFPL": ("WTFPL", "", ""),
    "BSD-3-Clause-Clear": ("BSD-3-Clause-Clear", "", ""), "EPL-2.0": ("EPL-2.0", "", ""),
    "Zlib": ("Zlib", "", ""), "Artistic-2.0": ("Artistic-2.0", "", ""), "AFL-2.0": ("AFL-2.0", "", ""),
    "BSD-2-Clause-Patent": ("BSD-2-Clause-Patent", "", ""), "BSD-3-Clause-LBNL": ("BSD-3-Clause-LBNL", "", ""),
    "CC-BY-NC-4.0": ("CC-BY-NC-4.0", "", "Non-commercial: not open source"),
    "CC-BY-NC-ND-4.0": ("CC-BY-NC-ND-4.0", "", "Non-commercial, no derivatives"),
    "CC-BY-NC-SA-4.0": ("CC-BY-NC-SA-4.0", "", "Non-commercial: not open source"),
    "CC-BY-SA-3.0": ("CC-BY-SA-3.0", "", ""), "CC-BY-SA-4.0": ("CC-BY-SA-4.0", "", ""),
    "CDLA-Permissive-2.0": ("CDLA-Permissive-2.0", "", ""), "EPL-1.0": ("EPL-1.0", "", ""),
    "GPL-2.0-only": ("GPL-2.0-only", "", ""), "Hippocratic-2.1": ("Hippocratic-2.1", "", "Ethical licence: not open source"),
    "Info-ZIP": ("Info-ZIP", "", ""), "LPPL-1.3c": ("LPPL-1.3c", "", ""), "MIT-CMU": ("MIT-CMU", "", ""),
    "MITNFA": ("MITNFA", "", ""), "MulanPSL-2.0": ("MulanPSL-2.0", "", ""), "ODbL-1.0": ("ODbL-1.0", "", ""),
    "OGL-UK-3.0": ("OGL-UK-3.0", "", ""), "OLDAP-2.8": ("OLDAP-2.8", "", ""), "OSL-3.0": ("OSL-3.0", "", ""),
    "PDDL-1.0": ("PDDL-1.0", "", ""), "PolyForm-Small-Business-1.0.0": ("PolyForm-Small-Business-1.0.0", "", ""),
    "UPL-1.0": ("UPL-1.0", "", ""), "W3C-20150513": ("W3C-20150513", "", ""), "Beerware": ("Beerware", "", ""),

    # --- deprecated SPDX ids (rule 1) -----------------------------------------------------
    "GPL-3.0": ("GPL-3.0-only", "", "Deprecated SPDX id = GPL-3.0-only"),
    "GPL-2.0": ("GPL-2.0-only", "", "Deprecated SPDX id = GPL-2.0-only"),
    "AGPL-3.0": ("AGPL-3.0-only", "", "Deprecated SPDX id = AGPL-3.0-only"),
    "LGPL-3.0": ("LGPL-3.0-only", "", "Deprecated SPDX id = LGPL-3.0-only"),
    "LGPL-2.1": ("LGPL-2.1-only", "", "Deprecated SPDX id = LGPL-2.1-only"),
    "LGPL-2.1+": ("LGPL-2.1-or-later", "", "Deprecated SPDX form"),

    # --- SPDX expressions ----------------------------------------------------------------
    "MIT OR Apache-2.0": ("MIT OR Apache-2.0", "", ""), "Apache-2.0 OR MIT": ("Apache-2.0 OR MIT", "", ""),
    "(UPL-1.0 OR Apache-2.0)": ("UPL-1.0 OR Apache-2.0", "", ""),
    "LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only": ("LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only", "", ""),
    "(MIT OR GPL-3.0)": ("MIT OR GPL-3.0-only", "", ""),
    "(MIT OR Apache-2.0)": ("MIT OR Apache-2.0", "", ""),
    "(BSD-2-Clause OR GPL-2.0-only)": ("BSD-2-Clause OR GPL-2.0-only", "", ""),
    "(MIT AND Apache-2.0)": ("MIT AND Apache-2.0", "", ""),
    "(MIT OR CC0-1.0)": ("MIT OR CC0-1.0", "", ""),
    "(MIT OR GPL-3.0-or-later)": ("MIT OR GPL-3.0-or-later", "", ""),
    "Apache-2.0 AND MIT": ("Apache-2.0 AND MIT", "", ""),
    "Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT": (
        "Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT", "Apache-2.0 OR MIT", ""),
    "MIT AND BSD-3-Clause": ("MIT AND BSD-3-Clause", "", ""),
    "Unlicense OR MIT": ("Unlicense OR MIT", "", ""), "(Apache-2.0 OR MIT)": ("Apache-2.0 OR MIT", "", ""),
    "0BSD OR CC0-1.0": ("0BSD OR CC0-1.0", "", ""),
    "Apache-2.0 OR ISC OR MIT": ("Apache-2.0 OR ISC OR MIT", "", ""),
    "Apache-2.0 WITH LLVM-exception": ("Apache-2.0 WITH LLVM-exception", "Apache-2.0", ""),
    "BSD-2-Clause OR Apache-2.0 OR MIT": ("BSD-2-Clause OR Apache-2.0 OR MIT", "", ""),
    "BSD-3-Clause OR Apache-2.0": ("BSD-3-Clause OR Apache-2.0", "", ""),
    "(AFL-2.1 OR BSD-3-Clause)": ("AFL-2.1 OR BSD-3-Clause", "", ""),
    "(Apache-2.0 OR UPL-1.0)": ("Apache-2.0 OR UPL-1.0", "", ""),
    "(MIT AND LGPL-2.1-only)": ("MIT AND LGPL-2.1-only", "", ""),
    "(MIT OR Apache-2.0) AND Unicode-3.0": ("(MIT OR Apache-2.0) AND Unicode-3.0", "", "Nested expression"),
    "(MIT OR EUPL-1.1+)": ("MIT OR EUPL-1.1+", "", ""),
    "(MIT OR GPL-2.0)": ("MIT OR GPL-2.0-only", "", ""),
    "(MIT OR MPL-2.0)": ("MIT OR MPL-2.0", "", ""),
    "(OFL-1.1 AND MIT)": ("OFL-1.1 AND MIT", "", ""),
    "Apache-2.0 AND Apache-2.0 WITH LLVM-exception AND BSD-2-Clause AND BSD-3-Clause AND BSL-1.0 AND ISC AND MIT AND Zlib": (
        "Apache-2.0 AND Apache-2.0 WITH LLVM-exception AND BSD-2-Clause AND BSD-3-Clause AND BSL-1.0 AND ISC AND MIT AND Zlib",
        "Apache-2.0 AND BSD-2-Clause AND BSD-3-Clause AND BSL-1.0 AND ISC AND MIT AND Zlib", ""),
    "Apache-2.0 AND BSD-2-Clause": ("Apache-2.0 AND BSD-2-Clause", "", ""),
    "Apache-2.0 AND BSD-2-Clause AND BSD-3-Clause AND ISC AND MIT": (
        "Apache-2.0 AND BSD-2-Clause AND BSD-3-Clause AND ISC AND MIT", "", ""),
    "Apache-2.0 AND BSD-3-Clause": ("Apache-2.0 AND BSD-3-Clause", "", ""),
    "Apache-2.0 AND CNRI-Python": ("Apache-2.0 AND CNRI-Python", "", ""),
    "Apache-2.0 AND ISC": ("Apache-2.0 AND ISC", "", ""),
    "Apache-2.0 AND LicenseRef-LiveKit-Model": ("Apache-2.0 AND LicenseRef-custom", "", "Custom model licence"),
    "Apache-2.0 AND Python-2.0": ("Apache-2.0 AND Python-2.0", "", ""),
    "Apache-2.0 OR BSD-2-Clause": ("Apache-2.0 OR BSD-2-Clause", "", ""),
    "Apache-2.0 OR BSD-3-Clause": ("Apache-2.0 OR BSD-3-Clause", "", ""),
    "Apache-2.0 OR BSL-1.0": ("Apache-2.0 OR BSL-1.0", "", ""),
    "Apache-2.0 OR GPL-2.0-or-later": ("Apache-2.0 OR GPL-2.0-or-later", "", ""),
    "BSD-2-Clause AND Apache-2.0 WITH LLVM-exception": (
        "BSD-2-Clause AND Apache-2.0 WITH LLVM-exception", "BSD-2-Clause AND Apache-2.0", ""),
    "BSD-2-Clause AND Unlicense AND MIT": ("BSD-2-Clause AND Unlicense AND MIT", "", ""),
    "BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0": ("BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0", "", ""),
    "BSD-3-Clause AND ISC": ("BSD-3-Clause AND ISC", "", ""),
    "BSD-3-Clause AND MIT": ("BSD-3-Clause AND MIT", "", ""),
    "BSD-3-Clause AND TCL": ("BSD-3-Clause AND TCL", "", ""),
    "CC0-1.0 OR Apache-2.0": ("CC0-1.0 OR Apache-2.0", "", ""),
    "EPL-2.0 OR BSD-3-Clause": ("EPL-2.0 OR BSD-3-Clause", "", ""),
    "EPL-2.0 OR GPL-2.0-only WITH Classpath-exception-2.0": (
        "EPL-2.0 OR GPL-2.0-only WITH Classpath-exception-2.0", "EPL-2.0 OR GPL-2.0-only", ""),
    "EPL-2.0 OR GPL-2.0-or-later": ("EPL-2.0 OR GPL-2.0-or-later", "", ""),
    "GPL-2.0-or-later OR LGPL-2.1-or-later OR MPL-1.1": ("GPL-2.0-or-later OR LGPL-2.1-or-later OR MPL-1.1", "", ""),
    "LGPL-2.1-only OR MIT": ("LGPL-2.1-only OR MIT", "", ""),
    "LGPL-2.1-only OR MPL-1.1": ("LGPL-2.1-only OR MPL-1.1", "", ""),
    "LGPL-3.0-only AND MIT": ("LGPL-3.0-only AND MIT", "", ""),
    "MIT AND (BSD-2-Clause OR LGPL-2.1-or-later)": ("MIT AND (BSD-2-Clause OR LGPL-2.1-or-later)", "", "Nested"),
    "MIT AND BSD-3-Clause AND Apache-2.0": ("MIT AND BSD-3-Clause AND Apache-2.0", "", ""),
    "MIT AND LGPL-2.0-or-later AND Apache-2.0": ("MIT AND LGPL-2.0-or-later AND Apache-2.0", "", ""),
    "MIT AND LGPL-2.1-or-later": ("MIT AND LGPL-2.1-or-later", "", ""),
    "MIT AND PSF-2.0": ("MIT AND PSF-2.0", "", ""),
    "MIT AND Python-2.0.1 AND Apache-2.0": ("MIT AND Python-2.0.1 AND Apache-2.0", "", ""),
    "MIT AND TU-Berlin-2.0": ("MIT AND TU-Berlin-2.0", "", ""),
    "MIT OR AFL-2.1": ("MIT OR AFL-2.1", "", ""),
    "MIT OR Zlib OR Apache-2.0": ("MIT OR Zlib OR Apache-2.0", "", ""),
    "Zlib OR Apache-2.0 OR MIT": ("Zlib OR Apache-2.0 OR MIT", "", ""),
    "MPL-1.1 OR GPL-2.0-only OR LGPL-2.1-or-later": ("MPL-1.1 OR GPL-2.0-only OR LGPL-2.1-or-later", "", ""),
    "MPL-1.1 OR GPL-2.0-or-later OR LGPL-2.1-or-later": ("MPL-1.1 OR GPL-2.0-or-later OR LGPL-2.1-or-later", "", ""),
    "MPL-2.0 AND (Apache-2.0 OR MIT)": ("MPL-2.0 AND (Apache-2.0 OR MIT)", "", "Nested"),
    "MPL-2.0 AND MIT": ("MPL-2.0 AND MIT", "", ""),
    "UPL-1.0 OR Apache-2.0": ("UPL-1.0 OR Apache-2.0", "", ""),
    "Unlicense AND MIT AND ISC": ("Unlicense AND MIT AND ISC", "", ""),
    "PolyForm-Small-Business-1.0.0 OR PolyForm-Noncommercial-1.0.0 OR LicenseRef-SIMAI-Commercial": (
        "PolyForm-Small-Business-1.0.0 OR PolyForm-Noncommercial-1.0.0 OR LicenseRef-custom", "", "Source-available"),
    "AGPL-3.0 OR PROPRIETARY": ("AGPL-3.0-only OR Proprietary", "", "Dual: AGPL or a paid licence"),
    "GPL-3.0 OR PROPRIETARY": ("GPL-3.0-only OR Proprietary", "", "Dual: GPL or a paid licence"),
    "Apache-2.0 WITH Commons-Clause": (
        "Apache-2.0 AND LicenseRef-custom", "Apache-2.0 AND Commons-Clause",
        "Commons Clause forbids selling; not an SPDX exception, so this is NOT plain Apache-2.0"),

    # --- legacy crates.io "/" (means OR) and other separators -----------------------------
    "MIT/Apache-2.0": ("MIT OR Apache-2.0", "", "Old Cargo syntax: '/' means OR"),
    "Unlicense/MIT": ("Unlicense OR MIT", "", "Old Cargo syntax: '/' means OR"),
    "Apache-2.0 / MIT": ("Apache-2.0 OR MIT", "", "Old Cargo syntax: '/' means OR"),
    "GPLv2 | EPLv1": ("GPL-2.0-only OR EPL-1.0", "GPL-2.0-or-later OR EPL-1.0", ""),
    "MIT -or- Apache License 2.0": ("MIT OR Apache-2.0", "", ""),
    "(MIT or CC0 1.0)": ("MIT OR CC0-1.0", "", ""),
    "MIT, BSD": ("MIT AND BSD-3-Clause", "MIT AND BSD-2-Clause;MIT OR BSD-3-Clause;MIT OR BSD-2-Clause",
                 "Comma list, unqualified BSD (rules 4, 5)"),
    "MIT License, Apache License, Version 2.0": ("MIT AND Apache-2.0", "MIT OR Apache-2.0", "Comma list (rule 5)"),
    "BSD, Public Domain": ("BSD-3-Clause AND LicenseRef-custom",
                           "BSD-3-Clause AND Unlicense;BSD-2-Clause AND Unlicense;BSD-2-Clause AND LicenseRef-custom",
                           "Public domain isn't a licence; Unlicense accepted"),
    "BSD-3-Clause and Public-Domain": ("BSD-3-Clause AND LicenseRef-custom", "BSD-3-Clause AND Unlicense", ""),
    "BSD-3-Clause, Apache-2.0, dependency licenses": (
        "BSD-3-Clause AND Apache-2.0", "", "'dependency licenses' refers to bundled third-party notices"),
    "BSD 3-Clause License; partially licensed under the Python Software Foundation License": (
        "BSD-3-Clause AND PSF-2.0", "", ""),
    "MIT and MPL-2.0": ("MIT AND MPL-2.0", "", ""),
    "BSD 3-Clause OR Apache-2.0": ("BSD-3-Clause OR Apache-2.0", "", ""),
    "MIT, Anti-996": ("MIT AND LicenseRef-custom", "", "Anti-996 adds labour conditions; not SPDX"),

    # --- PyPI classifiers -------------------------------------------------------------------
    "License :: OSI Approved :: MIT License": ("MIT", "", ""),
    "License :: OSI Approved :: Apache Software License": ("Apache-2.0", "", "Classifier has no version; 2.0 assumed"),
    "License :: OSI Approved :: BSD License": BSD,
    "License :: OSI Approved :: ISC License (ISCL)": ("ISC", "", ""),
    "License :: OSI Approved :: Mozilla Public License 2.0 (MPL 2.0)": ("MPL-2.0", "", ""),
    "License :: OSI Approved :: GNU Lesser General Public License v3 (LGPLv3)": ("LGPL-3.0-only", "LGPL-3.0-or-later", ""),
    "License :: OSI Approved :: GNU Library or Lesser General Public License (LGPL)": ("LGPL-3.0-only", ANY_LGPL, "Unversioned"),
    "License :: OSI Approved :: GNU General Public License v3 or later (GPLv3+)": ("GPL-3.0-or-later", "", ""),
    "License :: OSI Approved :: Python Software Foundation License": ("PSF-2.0", "Python-2.0", ""),
    "License :: OSI Approved :: The Unlicense (Unlicense)": ("Unlicense", "", ""),
    "License :: OSI Approved :: GNU Affero General Public License v3": ("AGPL-3.0-only", ANY_AGPL, ""),
    "License :: OSI Approved :: GNU General Public License v2 (GPLv2)": ("GPL-2.0-only", "GPL-2.0-or-later", ""),
    "License :: OSI Approved :: GNU General Public License v2 or later (GPLv2+)": ("GPL-2.0-or-later", "", ""),
    "License :: OSI Approved :: GNU Lesser General Public License v2 or later (LGPLv2+)": (
        "LGPL-2.1-or-later", "LGPL-2.0-or-later", "LGPLv2 usually means 2.1"),
    "License :: OSI Approved :: GNU Lesser General Public License v3 or later (LGPLv3+)": ("LGPL-3.0-or-later", "", ""),
    "Other/Proprietary License": ("Proprietary", "LicenseRef-custom", "Classifier text"),

    # --- MIT spellings ----------------------------------------------------------------------
    "MIT License": ("MIT", "", ""), "MIT license": ("MIT", "", ""), "The MIT License": ("MIT", "", ""),
    "MIT Licence": ("MIT", "", ""), "MIT License (MIT)": ("MIT", "", ""), "mit": ("MIT", "", ""),
    "Expat": ("MIT", "", "Expat = MIT"), "Expat license": ("MIT", "", "Expat = MIT"),
    "MIT/X11": ("MIT", "X11", ""),
    "MIT (ricardo.mit-license.org)": ("MIT", "", "mit-license.org serves the MIT text"),
    "pemrouz.mit-license.org": ("MIT", "", "mit-license.org serves the MIT text"),
    "The MIT License: http://www.opensource.org/licenses/mit-license.php": ("MIT", "", ""),
    "MIT licensed, as found in the LICENSE file": ("MIT", "", ""),
    "MIT style": ("LicenseRef-custom", "MIT", "'style' = not necessarily the MIT text"),
    "MIT*": ("LicenseRef-custom", "MIT", "Modified MIT, unknown changes"),

    # --- Apache spellings -------------------------------------------------------------------
    "Apache 2.0": ("Apache-2.0", "", ""), "Apache License 2.0": ("Apache-2.0", "", ""),
    "Apache License, Version 2.0": ("Apache-2.0", "", ""), "The Apache Software License, Version 2.0": ("Apache-2.0", "", ""),
    "Apache 2": ("Apache-2.0", "", ""), "Apache": ("Apache-2.0", "", "Unversioned; 2.0 assumed"),
    "Apache-2.0 license": ("Apache-2.0", "", ""), "Apache Software License": ("Apache-2.0", "", "Unversioned; 2.0 assumed"),
    "Apache License Version 2.0": ("Apache-2.0", "", ""), "Apache 2.0 License": ("Apache-2.0", "", ""),
    "Apache Software License 2.0": ("Apache-2.0", "", ""), "The Apache License, Version 2.0": ("Apache-2.0", "", ""),
    "APACHE": ("Apache-2.0", "", "Unversioned; 2.0 assumed"), "Apache License v2.0": ("Apache-2.0", "", ""),
    "Apache Software License (Apache 2.0)": ("Apache-2.0", "", ""), "Apache-2": ("Apache-2.0", "", ""),
    "Apache-2.0, http://www.apache.org/licenses/LICENSE-2.0": ("Apache-2.0", "", ""),
    "apache-2.0": ("Apache-2.0", "", ""), "AL 2.0": ("Apache-2.0", "", ""), "ASL": ("Apache-2.0", "", "ASL = Apache Software License"),
    "ASL (Apache 2.0)": ("Apache-2.0", "", ""), "Apache Licence, Version 2.0": ("Apache-2.0", "", ""),
    "Apache License": ("Apache-2.0", "", "Unversioned; 2.0 assumed"), "Apache License, 2.0": ("Apache-2.0", "", ""),
    "Apache Public License 2.0": ("Apache-2.0", "", ""), "Apache Software License, Version 2.0": ("Apache-2.0", "", ""),
    "Apache Software License, Version 2.0, http://www.apache.org/licenses/LICENSE-2.0": ("Apache-2.0", "", ""),
    "Apache licensed, as found in the LICENSE file": ("Apache-2.0", "", "Unversioned; 2.0 assumed"),
    "Apache v2": ("Apache-2.0", "", ""), "Apache-v2": ("Apache-2.0", "", ""), "Apache2": ("Apache-2.0", "", ""),
    "Apache2.0": ("Apache-2.0", "", ""),
    "Apache-2.0 with LLVM exception": ("Apache-2.0 WITH LLVM-exception", "Apache-2.0", ""),

    # --- BSD spellings ----------------------------------------------------------------------
    "BSD": BSD, "BSD License": BSD, "BSD license": BSD, "'BSD'": BSD,
    "BSD 3-Clause License": ("BSD-3-Clause", "", ""), "BSD 3-Clause": ("BSD-3-Clause", "", ""),
    "BSD 2-Clause License": ("BSD-2-Clause", "", ""), "3-Clause BSD License": ("BSD-3-Clause", "", ""),
    "BSD-3": ("BSD-3-Clause", "", ""), "BSD3": ("BSD-3-Clause", "", ""), "LICENSE.BSD3": ("BSD-3-Clause", "", "File name names the licence"),
    "BSD (3-clause)": ("BSD-3-Clause", "", ""), "BSD 3-clause": ("BSD-3-Clause", "", ""),
    "2-clause BSD": ("BSD-2-Clause", "", ""), "2-clause BSD License": ("BSD-2-Clause", "", ""),
    "Two-clause BSD license": ("BSD-2-Clause", "", ""), "FreeBSD": ("BSD-2-Clause", "", "FreeBSD licence = BSD-2-Clause"),
    "Modified BSD": ("BSD-3-Clause", "", "Modified/Revised/New BSD = 3-clause"),
    "modified BSD": ("BSD-3-Clause", "", ""), "Modified BSD (3-clause) License": ("BSD-3-Clause", "", ""),
    "Revised BSD License": ("BSD-3-Clause", "", ""), "New BSD": ("BSD-3-Clause", "", ""),
    "New BSD License": ("BSD-3-Clause", "", ""),
    "BSD - See ndg/httpsclient/LICENCE file for details": BSD,
    "BSD license (see license.txt for details), Copyright (c) 2000-2025, ReportLab Inc.": BSD,
    "BSD-like": ("LicenseRef-custom", "BSD-3-Clause;BSD-2-Clause", "'like' = not necessarily a BSD text"),
    "BSD-style": ("LicenseRef-custom", "BSD-3-Clause;BSD-2-Clause", "'style' = not necessarily a BSD text"),
    "BSD-derived (Repoze)": ("LicenseRef-custom", "BSD-3-Clause", "Repoze licence: BSD-derived, not in SPDX"),
    "BSD-derived (http://www.repoze.org/LICENSE.txt)": ("LicenseRef-custom", "BSD-3-Clause", "Repoze licence"),
    "BSD-like (http://repoze.org/license.html)": ("LicenseRef-custom", "BSD-3-Clause", "Repoze licence"),
    "LicenseRef-Repoze-BSD-derived": ("LicenseRef-custom", "", "Repoze licence"),
    "Eclipse Distribution License - v 1.0": ("BSD-3-Clause", "", "EDL-1.0 is the BSD-3-Clause text (SPDX)"),
    "HSQLDB License, a BSD open source license": ("LicenseRef-custom", "BSD-3-Clause", "HSQLDB's BSD-based licence"),

    # --- GPL family ------------------------------------------------------------------------
    "GPL": ("GPL-3.0-only", ANY_GPL, "Unversioned (rule 3)"),
    "GNU GENERAL PUBLIC LICENSE": ("GPL-3.0-only", ANY_GPL, "Unversioned (rule 3)"),
    "GNU General Public License (GPL)": ("GPL-3.0-only", ANY_GPL, "Unversioned (rule 3)"),
    "GNU-GPL": ("GPL-3.0-only", ANY_GPL, "Unversioned (rule 3)"),
    "GPLv3": ("GPL-3.0-only", "GPL-3.0-or-later", "Rule 2"), "GPL v3": ("GPL-3.0-only", "GPL-3.0-or-later", "Rule 2"),
    "GPL V3.0": ("GPL-3.0-only", "GPL-3.0-or-later", "Rule 2"), "GPL3": ("GPL-3.0-only", "GPL-3.0-or-later", "Rule 2"),
    "GNU GPLv3": ("GPL-3.0-only", "GPL-3.0-or-later", "Rule 2"),
    "GNU General Public License v3": ("GPL-3.0-only", "GPL-3.0-or-later", "Rule 2"),
    "GPLv3+": ("GPL-3.0-or-later", "", ""), "GNU GPLv3+": ("GPL-3.0-or-later", "", ""),
    "GPLv2": ("GPL-2.0-only", "GPL-2.0-or-later", "Rule 2"), "GPL2": ("GPL-2.0-only", "GPL-2.0-or-later", "Rule 2"),
    "GPL v2": ("GPL-2.0-only", "GPL-2.0-or-later", "Rule 2"), "GPLv2+": ("GPL-2.0-or-later", "", ""),
    "GPLv2 with linking exception": ("GPL-2.0-only", "GPL-2.0-or-later", "Unnamed exception: ignoring it is stricter"),
    "GNU GPLv2 (with FOSS License Exception)": (
        "GPL-2.0-only", "GPL-2.0-only WITH Universal-FOSS-exception-1.0",
        "MySQL's FOSS exception; ignoring it is stricter"),
    "GNU General Public License, version 2 with the GNU Classpath Exception": (
        "GPL-2.0-only WITH Classpath-exception-2.0", "GPL-2.0-only", ""),
    "The GNU General Public License (GPL), Version 2, With Classpath Exception": (
        "GPL-2.0-only WITH Classpath-exception-2.0", "GPL-2.0-only", ""),
    "The GNU General Public License, v2 with Universal FOSS Exception, v1.0": (
        "GPL-2.0-only WITH Universal-FOSS-exception-1.0", "GPL-2.0-only", ""),
    "GPL2 w/ CPE": ("GPL-2.0-only WITH Classpath-exception-2.0", "GPL-2.0-only", "CPE = Classpath Exception"),
    "GPLv2+CE": ("GPL-2.0-only WITH Classpath-exception-2.0", "GPL-2.0-only",
                 "Trap: '+CE' means 'plus Classpath Exception', not 'or later'"),
    "CDDL/GPLv2+CE": ("CDDL-1.1 OR GPL-2.0-only WITH Classpath-exception-2.0",
                      "CDDL-1.1 OR GPL-2.0-only;CDDL-1.0 OR GPL-2.0-only WITH Classpath-exception-2.0;CDDL-1.0 OR GPL-2.0-only",
                      "GlassFish dual licence; '+CE' = Classpath Exception"),
    "CDDL + GPLv2 with classpath exception": (
        "CDDL-1.1 OR GPL-2.0-only WITH Classpath-exception-2.0",
        "CDDL-1.1 OR GPL-2.0-only;CDDL-1.0 OR GPL-2.0-only WITH Classpath-exception-2.0;CDDL-1.0 OR GPL-2.0-only",
        "GlassFish dual licence (the '+' here means OR)"),

    # --- LGPL family -----------------------------------------------------------------------
    "LGPL": ("LGPL-3.0-only", ANY_LGPL, "Unversioned (rule 3)"), "lgpl": ("LGPL-3.0-only", ANY_LGPL, "Unversioned"),
    "GNU LGPL": ("LGPL-3.0-only", ANY_LGPL, "Unversioned"),
    "GNU Lesser General Public License": ("LGPL-3.0-only", ANY_LGPL, "Unversioned"),
    "GNU Lesser General Public Licence": ("LGPL-3.0-only", ANY_LGPL, "Unversioned"),
    "LGPL with exceptions": ("LGPL-3.0-only", ANY_LGPL, "Unversioned; unnamed exception ignored (stricter)"),
    "LGPLv3": ("LGPL-3.0-only", "LGPL-3.0-or-later", "Rule 2"), "LGPL v3": ("LGPL-3.0-only", "LGPL-3.0-or-later", "Rule 2"),
    "LGPL-3": ("LGPL-3.0-only", "LGPL-3.0-or-later", "Rule 2"),
    "LGPLv3+": ("LGPL-3.0-or-later", "", ""), "LGPL-3.0-or-newer": ("LGPL-3.0-or-later", "", ""),
    "GNU Lesser General Public License v3 or later (LGPLv3+)": ("LGPL-3.0-or-later", "", ""),
    "LGPLv2": ("LGPL-2.1-only", "LGPL-2.0-only;LGPL-2.1-or-later", "LGPLv2 usually means 2.1"),
    "LGPLv2+": ("LGPL-2.1-or-later", "LGPL-2.0-or-later", ""),
    "LGPL 2.1": ("LGPL-2.1-only", "LGPL-2.1-or-later", "Rule 2"),
    "GNU LGPL v2.1": ("LGPL-2.1-only", "LGPL-2.1-or-later", "Rule 2"),
    "GNU LESSER GENERAL PUBLIC LICENSE, Version 2.1": ("LGPL-2.1-only", "LGPL-2.1-or-later", "Rule 2"),
    "GNU Lesser General Public License Version 2.1, February 1999": ("LGPL-2.1-only", "LGPL-2.1-or-later", "Rule 2"),
    "GNU LGPL 2.1 with unRAR license restriction": (
        "LGPL-2.1-only AND LicenseRef-custom", "LGPL-2.1-or-later AND LicenseRef-custom",
        "unRAR restriction adds conditions"),

    # --- AGPL family -----------------------------------------------------------------------
    "AGPL 3.0": ("AGPL-3.0-only", ANY_AGPL, "Rule 2"), "AGPLv3": ("AGPL-3.0-only", ANY_AGPL, "Rule 2"),
    "GNU AFFERO GPL 3.0": ("AGPL-3.0-only", ANY_AGPL, "Rule 2"),
    "GNU Affero General Public License v3": ("AGPL-3.0-only", ANY_AGPL, "Rule 2"),
    "Dual Licensed - GNU AFFERO GPL 3.0 or Artifex Commercial License": (
        "AGPL-3.0-only OR Proprietary", "AGPL-3.0-or-later OR Proprietary", "Dual: AGPL or a paid licence"),

    # --- other open-source licences --------------------------------------------------------
    "MPL 2.0": ("MPL-2.0", "", ""), "MPLv2.0": ("MPL-2.0", "", ""),
    "Mozilla Public License, Version 2.0": ("MPL-2.0", "", ""), "MPL 1.1": ("MPL-1.1", "", ""),
    "Mozilla": ("MPL-2.0", "MPL-1.1", "Unversioned"),
    "PSF": ("PSF-2.0", "Python-2.0", ""), "Python Software Foundation License": ("PSF-2.0", "Python-2.0", ""),
    "PSF License": ("PSF-2.0", "Python-2.0", ""), "PSFL": ("PSF-2.0", "Python-2.0", ""),
    "Python Software Foundation License Version 2": ("PSF-2.0", "Python-2.0", ""),
    "Python": ("Python-2.0", "PSF-2.0", ""),
    "ZPL 2.1": ("ZPL-2.1", "", ""), "ISC License": ("ISC", "", ""), "ISC license": ("ISC", "", ""),
    "ISCL": ("ISC", "", ""), "zlib": ("Zlib", "", ""), "zlib/libpng": ("Zlib", "", ""), "wtfpl": ("WTFPL", "", ""),
    "UNLICENSE": ("Unlicense", "", ""), "The Unlicense (Unlicense)": ("Unlicense", "", ""),
    "CC0 1.0 Universal": ("CC0-1.0", "", ""),
    "Public Domain": ("LicenseRef-custom", "Unlicense;CC0-1.0", "Public domain isn't a licence; Unlicense accepted"),
    "Public domain": ("LicenseRef-custom", "Unlicense;CC0-1.0", "Public domain isn't a licence; Unlicense accepted"),
    "EPL": ("EPL-2.0", "EPL-1.0", "Unversioned"), "EPL 1.0": ("EPL-1.0", "", ""), "EPL 2.0": ("EPL-2.0", "", ""),
    "Eclipse Public License 1.0": ("EPL-1.0", "", ""), "Eclipse Public License (EPL) 2.0": ("EPL-2.0", "", ""),
    "Eclipse Public License - v 2.0": ("EPL-2.0", "", ""), "Eclipse Public License v. 2.0": ("EPL-2.0", "", ""),
    "Eclipse Public License v2.0": ("EPL-2.0", "", ""),
    "CDDL 1.1": ("CDDL-1.1", "", ""), "EUPL 1.1+": ("EUPL-1.1+", "", ""),
    "Universal Permissive License, Version 1.0": ("UPL-1.0", "", ""),
    "W3C SOFTWARE NOTICE AND LICENSE": ("W3C", "W3C-20150513", ""),
    "Artistic License": ("Artistic-1.0", "Artistic-2.0", "Unversioned"),
    "Bouncy Castle Licence": ("LicenseRef-custom", "MIT", "MIT-style text, not in SPDX"),
    "python-ldap": ("python-ldap", "", "SPDX has an id for the python-ldap licence"),

    # --- source-available / restrictive ------------------------------------------------------
    "SSPL": ("SSPL-1.0", "", "Source-available"), "Elastic License 2.0": ("Elastic-2.0", "", "Source-available"),
    "BSL-1.1": ("BUSL-1.1", "", "Trap: BSL-1.0 is Boost (permissive); 1.1 is the Business Source License"),
    "BSL 1.1": ("BUSL-1.1", "", "Trap: Business Source License, not Boost"),
    "FSL-1.1-Apache-2.0": ("FSL-1.1-ALv2", "", "Functional Source License; SPDX id is FSL-1.1-ALv2"),
    "FSL-1.1-ALv2": ("FSL-1.1-ALv2", "", "Functional Source License: source-available"),
    "Hippocratic-3.0": ("LicenseRef-custom", "", "Ethical licence, not in SPDX"),
    "Intel Simplified Software License": (
        "LicenseRef-custom", "Proprietary", "Not SPDX 'Intel' (that is the Intel Open Source License)"),
    "Oracle Free Use Terms and Conditions (FUTC)": PROPRIETARY,
    "International Program License Agreement (IPLA)": PROPRIETARY,

    # --- custom, "see file", URLs ----------------------------------------------------------
    "SEE LICENSE IN LICENSE.md": CUSTOM, "SEE LICENSE IN LICENSE": CUSTOM, "SEE LICENSE IN license": CUSTOM,
    "SEE LICENSE IN LICENSE.txt": CUSTOM, "SEE LICENSE IN README.md": CUSTOM, "SEE LICENSE IN license.txt": CUSTOM,
    "SEE LICENSE IN LICENSE.MD": CUSTOM, "SEE LICENCE IN LICENSE": CUSTOM, "SEE LICENSE IN License.txt": CUSTOM,
    "SEE LICENSE IN README.MD": CUSTOM, "SEE LICENSE.TXT": CUSTOM,
    "SEE LICENSE IN GEOLITE2_LICENSE AND GEOLITE2_EULA": CUSTOM,
    "SEE LICENSE IN SPREADJS-EULA.pdf": PROPRIETARY,
    "SEE LICENSE IN https://livekit.io/legal/terms-of-service": CUSTOM,
    "See license section": CUSTOM, "See license in LICENSE": CUSTOM, "See LICENSE.md": CUSTOM,
    "See License in the project root for license information.": CUSTOM,
    "See https://castlabs.com/legal/": CUSTOM,
    "LICENSE": ("LicenseRef-custom", "NONE", "Points at a file; the licence itself is unknown"),
    "LICENSE.txt": ("LicenseRef-custom", "NONE", "Points at a file; the licence itself is unknown"),
    "https://formvalidation.io/license": CUSTOM, "https://react-pdf-viewer.dev/license": CUSTOM,
    "https://aka.ms/jqueryunobtrusivelicense": CUSTOM, "https://aka.ms/spfx/license": CUSTOM,
    "https://github.com/ncounterspecialist/twick/blob/main/LICENSE.md": CUSTOM,
    "https://www.vonage.com/legal/communications-apis/terms-of-use/": CUSTOM,
    "https://vaadin.com/commercial-license-and-service-terms": PROPRIETARY,
    "https://www.flexmonster.com/software-license-agreement/": PROPRIETARY,
    "LicenseRef-Biopython-License-Agreement": ("LicenseRef-custom", "", ""),
    "LicenseRef-InterSystems-External-Repository": ("LicenseRef-custom", "Proprietary", ""),
    "LicenseRef-TOST-1.0": ("LicenseRef-custom", "", ""),
    "any-OSI": ("any-OSI", "", "SPDX id: any OSI-approved licence, at the licensee's choice"),
    "Adobe-2": ("LicenseRef-custom", "", "Not an SPDX id"), "CFOSS": ("LicenseRef-custom", "", "Not an SPDX id"),
    "Elis": ("LicenseRef-custom", "", "Not an SPDX id"), "appleple": ("LicenseRef-custom", "", "Not an SPDX id"),
    "Bernier LLC": ("LicenseRef-custom", "Proprietary", "A company name, not a licence"),
    "Remotion License": ("LicenseRef-custom", "Proprietary", "Free for some, paid for companies"),

    # --- proprietary -------------------------------------------------------------------------
    "Proprietary": PROPRIETARY, "Commercial": PROPRIETARY,
    "LicenseRef-NVIDIA-Proprietary": ("LicenseRef-custom", "Proprietary", ""),
    "LicenseRef-Proprietary": ("LicenseRef-custom", "Proprietary", ""),
    "NVIDIA Proprietary Software": PROPRIETARY, "Databricks Proprietary License": PROPRIETARY,
    "Univer Office SDK Licensing": PROPRIETARY,
    "Infragistics(R) Ultimate license (http://www.infragistics.com/legal/ultimate/license/)": PROPRIETARY,
    "SAP DEVELOPER LICENSE AGREEMENT": PROPRIETARY, "Teradata License Agreement": PROPRIETARY,
    "PayPal SDK License": PROPRIETARY,
}

# Whole licence texts pasted into the licence field, identified by an example package.
# Most are the MIT text; a sample is kept so they don't dominate the dataset.
TEXTS: dict[str, tuple[str, str, str]] = {
    "pandasql": ("MIT", "", "Full MIT text without a title"),
    "embreex": ("BSD-2-Clause", "", "Full BSD 2-clause text (no 'BSD' word in it)"),
    "polyline": ("MIT", "", "Full MIT text"),
    "python-on-whales": ("MIT", "", "Full MIT text with title"),
    "simple-parsing": ("MIT", "", "Full MIT text on one line"),
    "pytest-check": ("MIT", "", "Full MIT text, 'The MIT License (MIT)' title"),
}
