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
    ("GPL-2.0-only WITH Classpath-exception-2.0", "GPL-2.0-only"),
    ("mit", "MIT"),
])
def test_normalise(raw, expected):
    assert parse(raw).alternatives == [[expected]]


def test_or_and_expressions():
    assert parse("MIT OR Apache-2.0").alternatives == [["MIT"], ["Apache-2.0"]]
    assert parse("(MIT AND BSD-3-Clause)").alternatives == [["MIT", "BSD-3-Clause"]]
    assert parse(None).alternatives == []
    assert parse("NOASSERTION").alternatives == []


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
