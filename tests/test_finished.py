"""Finished vs abandoned (task 2.9): each rule, and the pipeline paths that feed it repository data."""

from datetime import timedelta

from wheeling.models import Candidate, Component, Decomposition, RepoInfo, Source, utcnow
from wheeling.models import ReuseMode as M
from wheeling.pipeline import build_plan
from wheeling.report import to_markdown
from wheeling.trust import TrustPolicy, assess


def ago(days):
    return utcnow() - timedelta(days=days)


def pkg(name="lib", release=1000, downloads=5_000_000, repo="https://github.com/o/lib", rank=0):
    return Candidate(source=Source.PYPI, name=name, url=f"https://pypi.org/project/{name}/", license_raw="MIT",
                     repository=repo, monthly_downloads=downloads, last_activity=ago(release), is_package=True,
                     latest_version="1.0", search_rank=rank)


def info(push=1000, open_issues=5, stars=300, archived=False, name="o/lib"):
    return RepoInfo(full_name=name, license="MIT", archived=archived, pushed_at=ago(push), stars=stars,
                    open_issues=open_issues)


def test_recent_commits_mean_active():
    t = assess(pkg(), repo=info(push=30))
    assert t.status == "active" and t.flags == ["no release for 1000 days, but commits 30 days ago"]


def test_widely_used_with_few_issues_is_finished():
    t = assess(pkg(), repo=info(open_issues=12))
    assert t.status == "finished" and "only 12 open issues" in t.flags[0]
    assert 0.4 < t.score < assess(pkg(release=10)).score     # healthy, but not as healthy as active


def test_issue_share_scales_with_stars():
    assert assess(pkg(), repo=info(open_issues=90, stars=3000)).status == "finished"   # 3%
    assert assess(pkg(), repo=info(open_issues=90, stars=500)).status == "stale"       # 18%


def test_little_used_or_many_issues_is_stale():
    assert assess(pkg(downloads=50_000), repo=info()).status == "stale"
    assert assess(pkg(), repo=info(open_issues=200)).status == "stale"


def test_archived_wins():
    t = assess(pkg(release=10), repo=info(push=5, archived=True))
    assert t.status == "archived" and t.flags == ["archived"]


def test_without_a_repository_only_very_high_usage_counts():
    assert assess(pkg(downloads=80_000_000, repo=None)).status == "finished"
    assert assess(pkg(downloads=20_000_000, repo=None)).status == "stale"


def test_github_candidates_use_stars_and_their_own_issue_count():
    repo = Candidate(source=Source.GITHUB, name="o/r", url="https://github.com/o/r", stars=4000, open_issues=30,
                     last_activity=ago(900), is_package=False)
    assert assess(repo).status == "finished"
    assert assess(repo.model_copy(update={"stars": 200})).status == "stale"


def test_recent_activity_is_unchanged():
    assert assess(pkg(release=30)).status == "active"
    assert assess(pkg(release=500)).status == "slow"


def test_policy_max_age_applies_to_the_quiet_window():
    p = TrustPolicy(stale_days=365, slow_days=180)
    assert assess(pkg(release=400), p, info(push=200)).status == "active"
    assert assess(pkg(release=400), p, info(push=400, open_issues=500)).status == "stale"


# --------------------------------------------------------------------------- #
# Pipeline
# --------------------------------------------------------------------------- #
class FakeProvider:
    name = "fake"

    def __init__(self, cands):
        self.cands = cands

    async def search(self, component, stack, limit=5):
        return self.cands


DECOMP = Decomposition(idea="x", stack="python", components=[
    Component(id="sort", name="Sorted collections", description="sorted list", keywords=["sorted"])])
REPO_ONLY = {"check_advisories": False, "check_dependencies": False}


def repo_json(push_days, archived=False, open_issues=4, stars=3000):
    return {"full_name": "o/x", "license": {"spdx_id": "MIT"}, "archived": archived,
            "pushed_at": ago(push_days).isoformat().replace("+00:00", "Z"), "stargazers_count": stars,
            "open_issues_count": open_issues}


async def test_finished_library_is_picked_over_a_weaker_active_one(respx_mock):
    respx_mock.get("https://api.github.com/repos/o/done").respond(200, json=repo_json(1500))
    respx_mock.get("https://api.github.com/repos/o/young").respond(200, json=repo_json(3, stars=40))
    cands = [pkg("done", release=1500, downloads=90_000_000, repo="https://github.com/o/done"),
             pkg("young", release=20, downloads=3_000, repo="https://github.com/o/young", rank=3)]
    plan = await build_plan(DECOMP, "MIT", providers=[FakeProvider(cands)], **REPO_ONLY)
    pick = plan.components[0].pick
    assert pick.candidate.name == "done" and pick.reuse_mode == M.DEPEND and pick.trust.status == "finished"
    assert "finished (1500 days without changes" in to_markdown(plan)


async def test_archived_repository_replaces_a_recently_released_pick(respx_mock):
    respx_mock.get("https://api.github.com/repos/o/gone").respond(200, json=repo_json(100, archived=True))
    respx_mock.get("https://api.github.com/repos/o/kept").respond(200, json=repo_json(5))
    cands = [pkg("gone", release=200, repo="https://github.com/o/gone"),
             pkg("kept", release=40, repo="https://github.com/o/kept", rank=1)]
    plan = await build_plan(DECOMP, "MIT", providers=[FakeProvider(cands)], **REPO_ONLY)
    comp = plan.components[0]
    assert comp.pick.candidate.name == "kept"
    gone = comp.alternatives[0]
    assert gone.candidate.name == "gone" and gone.reuse_mode == M.REFERENCE and gone.trust.status == "archived"


async def test_quiet_candidates_are_looked_up_once(respx_mock):
    route = respx_mock.get("https://api.github.com/repos/o/done").respond(200, json=repo_json(1500))
    await build_plan(DECOMP, "MIT", providers=[FakeProvider([pkg("done", release=1500, downloads=90_000_000,
                                                                repo="https://github.com/o/done")])], **REPO_ONLY)
    assert route.call_count == 1      # the pre-ranking look and the verify step share it


async def test_without_the_repo_check_quiet_packages_stay_stale(respx_mock):
    route = respx_mock.get(host="api.github.com")
    plan = await build_plan(DECOMP, "MIT", providers=[FakeProvider([pkg("done", release=1500)])],
                            check_repo_licences=False, **REPO_ONLY)
    assert plan.components[0].status == "write" and not route.called
