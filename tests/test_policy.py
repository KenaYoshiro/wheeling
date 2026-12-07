"""Policy file (task 2.8): loading, clear errors, and its effect on licences, health and the plan."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from wheeling import cli
from wheeling.licenses import LicenseRules, check_combination, evaluate
from wheeling.models import Candidate, Component, Decomposition, Dependency, DependencyCheck, Source
from wheeling.models import ReuseMode as M
from wheeling.pipeline import build_plan
from wheeling.policy import PolicyError, find_policy, load_policy, policy_from_dict
from wheeling.report import to_markdown
from wheeling.reuse import evaluate_candidate

FULL = """
[project]
license = "Apache-2.0"
internal_only = true

[licenses]
allow = ["MIT", "BSD-*", "Apache-2.0", "GPL-*"]
deny = ["AGPL-*", "SSPL-1.0"]

[health]
min_stars = 100
min_monthly_downloads = 10000
max_age_days = 540
"""


def write(tmp_path: Path, text: str, name: str = "wheeling.toml") -> Path:
    p = tmp_path / name
    p.write_text(text)
    return p


# --------------------------------------------------------------------------- #
# Loading
# --------------------------------------------------------------------------- #
def test_full_policy(tmp_path):
    p = load_policy(write(tmp_path, FULL))
    assert p.license == "Apache-2.0" and p.rules.internal_only
    assert p.rules.allow == ("MIT", "BSD-*", "Apache-2.0", "GPL-*") and p.rules.deny == ("AGPL-*", "SSPL-1.0")
    assert (p.trust.required_stars, p.trust.required_monthly_downloads) == (100, 10000)
    assert (p.trust.stale_days, p.trust.slow_days) == (540, 270)
    assert p.summary() == ("internal-only project; allowed licences: MIT, BSD-*, Apache-2.0, GPL-*; "
                           "banned licences: AGPL-*, SSPL-1.0; at least 100 stars; at least 10,000 downloads/month; "
                           "active in the last 540 days")


def test_empty_policy_changes_nothing(tmp_path):
    p = load_policy(write(tmp_path, ""))
    assert p.rules == LicenseRules() and p.trust.required_stars is None and p.summary() == "no changes to the defaults"


def test_pyproject_table(tmp_path):
    path = write(tmp_path, '[project]\nname = "app"\n\n[tool.wheeling.licenses]\ndeny = ["GPL-*"]\n', "pyproject.toml")
    assert find_policy(tmp_path) == path
    assert load_policy(path).rules.deny == ("GPL-*",)


def test_find_policy_prefers_wheeling_toml(tmp_path):
    write(tmp_path, '[tool.wheeling]\n', "pyproject.toml")
    assert find_policy(tmp_path) is not None and find_policy(tmp_path).name == "pyproject.toml"
    write(tmp_path, "")
    assert find_policy(tmp_path).name == "wheeling.toml"


def test_no_policy_found(tmp_path):
    write(tmp_path, '[project]\nname = "app"\n', "pyproject.toml")   # no [tool.wheeling]
    assert find_policy(tmp_path) is None


# --------------------------------------------------------------------------- #
# Clear errors
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("text,message", [
    ("[health]\nmin_star = 5\n", "[health] min_star: unknown setting. Did you mean 'min_stars'?"),
    ("[helth]\nmin_stars = 5\n", "[helth]: unknown setting. Did you mean 'health'?"),
    ('[health]\nmin_stars = "lots"\n', "[health] min_stars: Input should be a valid integer"),
    ("[health]\nmin_stars = -1\n", "[health] min_stars: Input should be greater than or equal to 0"),
    ("[health]\nmax_age_days = 7\n", "[health] max_age_days: Input should be greater than or equal to 30"),
    ('[licenses]\ndeny = ["MTI"]\n', "[licenses] deny: 'MTI' matches no SPDX licence id. Did you mean 'MIT'?"),
    ('[licenses]\nallow = "MIT"\n', "[licenses] allow: Input should be a valid list"),
    ('[project]\nlicense = "my own licence"\n', "[project] license: 'my own licence' isn't a licence wheeling"),
    ("[project]\ninternal_only = maybe\n", "not valid TOML"),
])
def test_clear_errors(tmp_path, text, message):
    path = write(tmp_path, text)
    with pytest.raises(PolicyError) as e:
        load_policy(path)
    assert str(e.value).startswith(f"{path}: ") and message in str(e.value)


def test_every_problem_is_listed():
    with pytest.raises(PolicyError) as e:
        policy_from_dict({"health": {"min_stars": -1, "min_monthly_downloads": "x"}, "extra": 1})
    assert len(str(e.value).splitlines()) == 3


def test_pyproject_errors_name_the_table(tmp_path):
    path = write(tmp_path, '[tool.wheeling.licenses]\ndeny = ["NOPE-9"]\n', "pyproject.toml")
    with pytest.raises(PolicyError, match=r"\[tool.wheeling.licenses\] deny"):
        load_policy(path)


def test_glob_patterns_are_checked_too():
    with pytest.raises(PolicyError, match="'XYZ-\\*' matches no SPDX licence id"):
        policy_from_dict({"licenses": {"deny": ["XYZ-*"]}})
    assert policy_from_dict({"licenses": {"deny": ["agpl-*"]}}).rules.deny == ("agpl-*",)


# --------------------------------------------------------------------------- #
# Licence rules
# --------------------------------------------------------------------------- #
DENY_GPL = LicenseRules(deny=("GPL-*",))


def test_deny_makes_a_licence_reference_only():
    v = evaluate("GPL-3.0-only", "GPL-3.0-or-later", DENY_GPL)   # fine by licence, banned by policy
    assert v.allowed_modes == [M.REFERENCE] and "banned by your policy" in v.warnings[0]


def test_deny_matches_without_the_exception():
    v = evaluate("GPL-2.0-only WITH Classpath-exception-2.0", "MIT", DENY_GPL)
    assert v.allowed_modes == [M.REFERENCE]


def test_another_option_of_a_dual_licence_can_still_be_used():
    v = evaluate("GPL-3.0-only OR MIT", "MIT", DENY_GPL)
    assert v.chosen == "MIT" and M.DEPEND in v.allowed_modes


def test_allow_list():
    rules = LicenseRules(allow=("MIT", "BSD-*"))
    assert M.DEPEND in evaluate("BSD-3-Clause", "MIT", rules).allowed_modes
    v = evaluate("Apache-2.0", "MIT", rules)
    assert v.allowed_modes == [M.REFERENCE] and "isn't on your policy's allow list" in v.warnings[0]


def test_deny_wins_over_allow():
    assert evaluate("MIT", "MIT", LicenseRules(allow=("MIT",), deny=("MIT",))).allowed_modes == [M.REFERENCE]


INTERNAL = LicenseRules(internal_only=True)


def test_internal_only_allows_gpl():
    v = evaluate("GPL-3.0-only", "MIT", INTERNAL)
    assert M.DEPEND in v.allowed_modes and M.VENDOR in v.allowed_modes
    assert "internal-only" in v.warnings[0] and "distribute" in v.warnings[0]
    assert evaluate("GPL-3.0-only", "MIT").allowed_modes == [M.REFERENCE]   # unchanged without the switch


def test_internal_only_does_not_lift_agpl():
    v = evaluate("AGPL-3.0-only", "MIT", INTERNAL)
    assert v.allowed_modes == [M.REFERENCE] and any("network use" in w for w in v.warnings)


def test_internal_only_turns_distribution_conflicts_into_warnings():
    picks = [("Auth", "GPL-3.0-only"), ("HTTP", "Apache-2.0"), ("Old", "GPL-2.0-only")]
    strict = check_combination(picks, "MIT")
    relaxed = check_combination(picks, "MIT", INTERNAL)
    assert any(i.severity == "error" for i in strict)
    assert relaxed and all(i.severity == "warning" for i in relaxed)
    assert any("internal-only" in i.message for i in relaxed)
    agpl = check_combination([("DB", "AGPL-3.0-only")], "MIT", INTERNAL)
    assert agpl[0].severity == "error"


# --------------------------------------------------------------------------- #
# Health minimums and dependencies
# --------------------------------------------------------------------------- #
def pkg(name, lic="MIT", downloads=5_000_000, rank=0, stars=None, source=Source.PYPI):
    return Candidate(source=source, name=name, url=f"https://example.com/{name}", license_raw=lic, stars=stars,
                     monthly_downloads=downloads, is_package=True, latest_version="1.0", search_rank=rank)


def test_health_minimums_are_enforced():
    policy = policy_from_dict({"health": {"min_monthly_downloads": 10_000, "min_stars": 500}})
    small = evaluate_candidate(pkg("small", downloads=3_000), "python", "MIT", policy)
    assert small.reuse_mode == M.REFERENCE and "Below your policy's minimum adoption" in small.reasons[0]
    assert any("3,000 downloads/month < 10,000" in f for f in small.trust.flags)
    big = evaluate_candidate(pkg("big"), "python", "MIT", policy)    # no stars known: judged on downloads
    assert big.reuse_mode == M.DEPEND
    repo = evaluate_candidate(pkg("repo", downloads=None, stars=120, source=Source.GITHUB), "python", "MIT", policy)
    assert repo.reuse_mode == M.REFERENCE


def test_default_thresholds_only_flag():
    e = evaluate_candidate(pkg("small", downloads=300), "python", "MIT")
    assert e.reuse_mode == M.DEPEND and any(f.startswith("low adoption") for f in e.trust.flags)


def test_max_age_makes_older_projects_reference_only():
    from datetime import timedelta

    from wheeling.models import utcnow
    c = pkg("old")
    c.last_activity = utcnow() - timedelta(days=400)
    assert evaluate_candidate(c, "python", "MIT").reuse_mode == M.DEPEND
    policy = policy_from_dict({"health": {"max_age_days": 365}})
    assert evaluate_candidate(c, "python", "MIT", policy).reuse_mode == M.REFERENCE


def test_banned_dependency_blocks_the_pick():
    deps = DependencyCheck(version="1.0", source="deps.dev",
                           dependencies=[Dependency(name="lgpl-thing", version="2.0", direct=True,
                                                    license="LGPL-3.0-only")])
    policy = policy_from_dict({"licenses": {"deny": ["LGPL-*"]}})
    e = evaluate_candidate(pkg("x"), "python", "MIT", policy, dependencies=deps)
    assert e.reuse_mode == M.REFERENCE
    assert e.reasons == ["Depends on lgpl-thing 2.0 (LGPL-3.0-only), which your policy doesn't allow: reference only."]
    assert evaluate_candidate(pkg("x"), "python", "MIT", dependencies=deps).reuse_mode == M.DEPEND


# --------------------------------------------------------------------------- #
# The plan
# --------------------------------------------------------------------------- #
class FakeProvider:
    name = "fake"

    def __init__(self, cands):
        self.cands = cands

    async def search(self, component, stack, limit=5):
        return self.cands


DECOMP = Decomposition(idea="x", stack="python", components=[
    Component(id="pdf", name="PDF", description="PDF rendering", keywords=["pdf"])])
OFFLINE = {"check_repo_licences": False, "check_advisories": False, "check_dependencies": False}


async def test_policy_changes_the_plan():
    cands = [pkg("apache-lib", "Apache-2.0"), pkg("mit-lib", "MIT", rank=1)]
    without = await build_plan(DECOMP, "MIT", providers=[FakeProvider(cands)], **OFFLINE)
    assert without.components[0].pick.candidate.name == "apache-lib" and without.policy is None

    policy = policy_from_dict({"licenses": {"deny": ["Apache-*"]}}, source="wheeling.toml")
    plan = await build_plan(DECOMP, "MIT", providers=[FakeProvider(cands)], policy=policy, **OFFLINE)
    assert plan.components[0].pick.candidate.name == "mit-lib"
    assert plan.policy == {"source": "wheeling.toml", "summary": "banned licences: Apache-*",
                           "licenses": {"deny": ["Apache-*"]}}
    assert "**Policy:** wheeling.toml: banned licences: Apache-*" in to_markdown(plan)


async def test_internal_only_plan_can_pick_gpl():
    cands = [pkg("gpl-lib", "GPL-3.0-only")]
    strict = await build_plan(DECOMP, "MIT", providers=[FakeProvider(cands)], **OFFLINE)
    assert strict.components[0].status == "write"
    policy = policy_from_dict({"project": {"internal_only": True}}, source="wheeling.toml")
    plan = await build_plan(DECOMP, "MIT", providers=[FakeProvider(cands)], policy=policy, **OFFLINE)
    assert plan.components[0].pick.candidate.name == "gpl-lib"
    assert plan.compatibility and all(i.severity == "warning" for i in plan.compatibility)


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
runner = CliRunner()
EXAMPLE = Path(__file__).parent.parent / "examples" / "invoicing-saas.yaml"


@pytest.fixture
def seen(monkeypatch):
    got = {}

    async def fake_build_plan(d, target_license="MIT", **kw):
        got.update(license=target_license, policy=kw.get("policy"))
        return await build_plan(d, target_license, providers=[FakeProvider([])], **OFFLINE)

    monkeypatch.setattr(cli, "build_plan", fake_build_plan)
    return got


def test_plan_finds_the_policy_in_the_current_folder(tmp_path, monkeypatch, seen):
    monkeypatch.chdir(tmp_path)
    write(tmp_path, FULL)
    r = runner.invoke(cli.app, ["plan", "--components", str(EXAMPLE)])
    assert r.exit_code == 0, r.output
    assert seen["license"] == "Apache-2.0" and seen["policy"].rules.internal_only
    assert "Policy: wheeling.toml (internal-only project" in r.output
    runner.invoke(cli.app, ["plan", "--components", str(EXAMPLE), "--license", "MIT"])
    assert seen["license"] == "MIT"                                 # --license wins
    runner.invoke(cli.app, ["plan", "--components", str(EXAMPLE), "--no-policy"])
    assert seen["policy"] is None and seen["license"] == "MIT"


def test_plan_with_a_broken_policy_stops_with_a_clear_error(tmp_path, monkeypatch, seen):
    monkeypatch.chdir(tmp_path)
    bad = write(tmp_path, "[health]\nmin_star = 5\n", "strict.toml")
    r = runner.invoke(cli.app, ["plan", "--components", str(EXAMPLE), "--policy", str(bad)])
    assert r.exit_code == 1 and "min_star: unknown setting. Did you mean 'min_stars'?" in r.output
    assert seen == {}
    r = runner.invoke(cli.app, ["plan", "--components", str(EXAMPLE), "--policy", "nope.toml"])
    assert r.exit_code == 1 and "policy file nope.toml not found" in r.output


def test_policy_check(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    r = runner.invoke(cli.app, ["policy", "check"])
    assert r.exit_code == 1 and "No policy file here" in r.output
    write(tmp_path, FULL)
    r = runner.invoke(cli.app, ["policy", "check"])
    assert r.exit_code == 0 and "OK: wheeling.toml" in r.stdout and "Your licence: Apache-2.0" in r.stdout
    write(tmp_path, '[licenses]\ndeny = ["MTI"]\n')
    r = runner.invoke(cli.app, ["policy", "check"])
    assert r.exit_code == 1 and "Did you mean 'MIT'?" in r.output
