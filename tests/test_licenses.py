import pytest

from wheeling.licenses import check_combination, evaluate, parse
from wheeling.models import LicenseCategory as C
from wheeling.models import ReuseMode as M


@pytest.mark.parametrize("raw,expected", [
    ("MIT", "MIT"),
    ("MIT License", "MIT"),
    ("Apache 2.0", "Apache-2.0"),
    ("License :: OSI Approved :: BSD License", "BSD-3-Clause"),
    ("GPL-3.0", "GPL-3.0-only"),              # GitHub's ambiguous id -> stricter reading
    ("GPL-2.0-only WITH Classpath-exception-2.0", "GPL-2.0-only WITH Classpath-exception-2.0"),
    ("mit", "MIT"),
    # version spellings
    ("GPLv3+", "GPL-3.0-or-later"),
    ("GNU LGPL v2.1", "LGPL-2.1-only"),
    ("LGPL-3.0-or-newer", "LGPL-3.0-or-later"),
    ("License :: OSI Approved :: GNU Affero General Public License v3", "AGPL-3.0-only"),
    ("Apache2", "Apache-2.0"),
    ("The Apache Software License, Version 2.0", "Apache-2.0"),
    ("2-clause BSD", "BSD-2-Clause"),
    ("Modified BSD (3-clause) License", "BSD-3-Clause"),
    ("MPLv2.0", "MPL-2.0"),
    ("Eclipse Public License - v 2.0", "EPL-2.0"),     # SPDX licence name, any punctuation
    ("Universal Permissive License, Version 1.0", "UPL-1.0"),
    ("(GPLv3+)", "GPL-3.0-or-later"),                  # brackets around a classifier-style name
    ("EUPL 1.1+", "EUPL-1.1+"),
    ("BSL-1.1", "BUSL-1.1"),
    # informal exceptions
    ("GPLv2+CE", "GPL-2.0-only WITH Classpath-exception-2.0"),
    ("Apache-2.0 with LLVM exception", "Apache-2.0 WITH LLVM-exception"),
    ("The GNU General Public License (GPL), Version 2, With Classpath Exception",
     "GPL-2.0-only WITH Classpath-exception-2.0"),
    # names containing "and" stay whole
    ("W3C SOFTWARE NOTICE AND LICENSE", "W3C"),
    ("Oracle Free Use Terms and Conditions (FUTC)", "Proprietary"),
    ("MIT License\n\nPermission is hereby granted, free of charge, to any person obtaining a copy", "MIT"),
    ("pemrouz.mit-license.org", "MIT"),
])
def test_normalise(raw, expected):
    assert parse(raw).alternatives == [[expected]]


def test_or_and_expressions():
    assert parse("MIT OR Apache-2.0").alternatives == [["MIT"], ["Apache-2.0"]]
    assert parse("(MIT AND BSD-3-Clause)").alternatives == [["MIT", "BSD-3-Clause"]]
    assert parse(None).alternatives == []
    assert parse("NOASSERTION").alternatives == []


@pytest.mark.parametrize("raw,expected", [
    ("MIT/Apache-2.0", [["MIT"], ["Apache-2.0"]]),                   # Cargo
    ("GPLv2 | EPLv1", [["GPL-2.0-only"], ["EPL-1.0"]]),
    ("MIT -or- Apache License 2.0", [["MIT"], ["Apache-2.0"]]),
    ("(MIT or CC0 1.0)", [["MIT"], ["CC0-1.0"]]),
    ("MIT and MPL-2.0", [["MIT", "MPL-2.0"]]),
    ("MIT, BSD", [["MIT", "BSD-3-Clause"]]),                         # a comma list: all apply
    ("(MIT OR Apache-2.0) AND Unicode-3.0", [["MIT", "Unicode-3.0"], ["Apache-2.0", "Unicode-3.0"]]),
    ("MIT AND (BSD-2-Clause OR LGPL-2.1-or-later)", [["MIT", "BSD-2-Clause"], ["MIT", "LGPL-2.1-or-later"]]),
    ("CDDL/GPLv2+CE", [["CDDL-1.1"], ["GPL-2.0-only WITH Classpath-exception-2.0"]]),
    ("Apache-2.0 WITH Commons-Clause", [["Apache-2.0", "Commons-Clause"]]),  # a restriction, not an exception
    ("Dual Licensed - GNU AFFERO GPL 3.0 or Artifex Commercial License", [["AGPL-3.0-only"], ["Proprietary"]]),
    ("BSD-3-Clause, Apache-2.0, dependency licenses", [["BSD-3-Clause", "Apache-2.0"]]),
    ("Apache-2.0, http://www.apache.org/licenses/LICENSE-2.0", [["Apache-2.0"]]),
])
def test_expressions(raw, expected):
    assert parse(raw).alternatives == expected


@pytest.mark.parametrize("raw", ["SEE LICENSE IN LICENSE.md", "https://example.com/license", "LICENSE.txt",
                                 "Bernier LLC", "BSD-like", "MIT*", "Hippocratic-3.0"])
def test_custom_licences_are_licenseref_and_reference_only(raw):
    p = parse(raw)
    assert len(p.alternatives) == 1 and p.alternatives[0][0].startswith("LicenseRef-")
    assert p.warnings
    assert evaluate(raw, "MIT").allowed_modes == [M.REFERENCE]


def test_unknown_exception_is_dropped_with_warning():
    p = parse("GPLv2 with linking exception")
    assert p.alternatives == [["GPL-2.0-only"]] and "isn't an SPDX exception" in p.warnings[0]


def test_linking_exceptions_allow_depend_not_vendor():
    for raw in ("GPL-2.0-only WITH Classpath-exception-2.0", "GPL-3.0-or-later WITH GCC-exception-3.1"):
        for target in ("MIT", "Proprietary"):
            v = evaluate(raw, target)
            assert v.allowed_modes == [M.DEPEND, M.REFERENCE], (raw, target)
            assert v.category == C.STRONG_COPYLEFT and "link to it unchanged" in v.warnings[0]
    # Universal FOSS exception: only for open-source projects
    foss = "GPL-2.0-only WITH Universal-FOSS-exception-1.0"
    assert evaluate(foss, "MIT").allowed_modes == [M.DEPEND, M.REFERENCE]
    assert evaluate(foss, "Proprietary").allowed_modes == [M.REFERENCE]
    # a compatible copyleft project may still copy it
    assert evaluate("GPL-2.0-only WITH Classpath-exception-2.0", "GPL-2.0-only").allowed_modes[1] == M.VENDOR


def test_other_exceptions_judged_by_base_licence():
    v = evaluate("GPL-2.0-only WITH Autoconf-exception-2.0", "MIT")
    assert v.allowed_modes == [M.REFERENCE] and any("isn't taken into account" in w for w in v.warnings)
    assert evaluate("MIT", "GPL-2.0-only WITH Classpath-exception-2.0").allowed_modes[0] == M.DEPEND


def test_llvm_exception_removes_gpl2_conflict():
    assert evaluate("Apache-2.0", "GPL-2.0-only").allowed_modes == [M.REFERENCE]
    assert evaluate("Apache-2.0 WITH LLVM-exception", "GPL-2.0-only").allowed_modes == [M.DEPEND, M.VENDOR, M.REFERENCE]
    assert check_combination([("a", "Apache-2.0 WITH LLVM-exception"), ("b", "GPL-2.0-only")], "GPL-2.0-only") == []


def test_combination_linking_exception_is_a_warning():
    issues = check_combination([("jdk", "GPL-2.0-only WITH Classpath-exception-2.0")], "MIT")
    assert len(issues) == 1 and issues[0].severity == "warning" and "unchanged" in issues[0].message


def test_permissive_allows_everything():
    v = evaluate("MIT", "Apache-2.0")
    assert v.allowed_modes == [M.DEPEND, M.VENDOR, M.REFERENCE]
    assert v.category == C.PERMISSIVE
    assert any("copyright notice" in o for o in v.obligations)


def test_no_license_is_reference_only():
    v = evaluate(None, "MIT")
    assert v.allowed_modes == [M.REFERENCE]
    assert v.category == C.NONE
    assert "all rights reserved" in v.warnings[0]


def test_gpl_blocked_for_mit_project_but_fine_for_gpl_project():
    assert evaluate("GPL-3.0-only", "MIT").allowed_modes == [M.REFERENCE]
    assert evaluate("GPL-3.0-only", "GPL-3.0-or-later").allowed_modes == [M.DEPEND, M.VENDOR, M.REFERENCE]
    assert evaluate("GPL-2.0-or-later", "GPL-3.0-only").allowed_modes[0] == M.DEPEND
    assert evaluate("GPL-3.0-only", "GPL-2.0-only").allowed_modes == [M.REFERENCE]


def test_agpl_only_for_agpl():
    assert evaluate("AGPL-3.0-only", "MIT").allowed_modes == [M.REFERENCE]
    assert evaluate("AGPL-3.0-only", "Proprietary").allowed_modes == [M.REFERENCE]
    assert evaluate("AGPL-3.0-only", "AGPL-3.0-only").allowed_modes[0] == M.DEPEND


def test_lgpl_depend_yes_vendor_no():
    v = evaluate("LGPL-3.0-only", "Proprietary")
    assert v.allowed_modes == [M.DEPEND, M.REFERENCE]


def test_mpl_is_file_level():
    assert M.VENDOR in evaluate("MPL-2.0", "MIT").allowed_modes


def test_apache_into_gpl2_only_is_blocked():
    v = evaluate("Apache-2.0", "GPL-2.0-only")
    assert v.allowed_modes == [M.REFERENCE]


def test_dual_licence_picks_best_option():
    v = evaluate("GPL-3.0-only OR MIT", "Proprietary")
    assert v.chosen == "MIT"
    assert M.VENDOR in v.allowed_modes


def test_source_available_never_reused():
    v = evaluate("BUSL-1.1", "MIT")
    assert v.category == C.SOURCE_AVAILABLE and v.allowed_modes == [M.REFERENCE]


def test_combination_conflicts():
    issues = check_combination([("auth", "Apache-2.0"), ("pdf", "GPL-2.0-only")], "GPL-2.0-only")
    assert any(i.severity == "error" and set(i.licenses) == {"Apache-2.0", "GPL-2.0-only"} for i in issues)


def test_combination_copyleft_vs_target():
    issues = check_combination([("charts", "GPL-3.0-only")], "MIT")
    assert any("compatible licence" in i.message for i in issues)


def test_combination_clean():
    assert check_combination([("a", "MIT"), ("b", "Apache-2.0"), ("c", "MIT OR Apache-2.0")], "MIT") == []


@pytest.mark.parametrize("target", ["MIT", "GPL-2.0-only", "Proprietary"])
def test_zope_licence_is_permissive(target):
    v = evaluate("ZPL-2.1", target)
    assert M.DEPEND in v.allowed_modes and v.obligations
