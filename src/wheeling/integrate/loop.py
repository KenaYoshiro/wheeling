"""The integration loop (tasks 4.2 to 4.4, ADR 002 section 5).

Each `depend` pick is installed, imported and, with an LLM, smoke-tested in the sandbox. When a pick
fails any step, the component's next alternative is tried, if it's a `depend` candidate from the
same registry. Before it's tried, an alternative gets the checks a pick gets (repository licence,
advisories, dependency licences), so a replacement is never less vetted than the original. The
loop works in rounds: one install, import and test pass covers every component's current
candidate, with the picks that already passed installed alongside so a conflict with them shows.

Every attempt is recorded in the component's ``integration``. A component whose candidates all fail
(or that runs out of attempts or time) becomes "write": nothing found works.
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from wheeling.integrate.checks import CallOutcome, call_picks, check_picks, kit_for
from wheeling.integrate.sandbox import Sandbox
from wheeling.integrate.smoke import TestWriter
from wheeling.models import BuildPlan, ComponentPlan, Evaluation, Integration, IntegrationAttempt, ReuseMode
from wheeling.pipeline import licence_summary
from wheeling.policy import Policy

Verify = Callable[[Evaluation], Awaitable[Evaluation]]

NO_LLM = "Call test skipped: no LLM (install and import only)."


@dataclass
class _Slot:
    """One component going through the loop."""

    cp: ComponentPlan
    current: Evaluation
    queue: list[Evaluation]
    attempts: list[IntegrationAttempt] = field(default_factory=list)
    fallbacks: int = 0
    done: bool = False
    out_of_time: bool = False

    @property
    def passed(self) -> bool:
        return bool(self.attempts) and self.attempts[-1].ok


def _name(e: Evaluation) -> str:
    return e.candidate.name


def _with_call(attempt: IntegrationAttempt, call: CallOutcome | None, writer: TestWriter | None
               ) -> tuple[IntegrationAttempt, str | None]:
    """The attempt after its call step, and a note when the call step didn't run."""
    if not attempt.ok:
        return attempt, None
    if writer is None:
        return attempt, NO_LLM
    if call is None:
        return attempt, None
    if call.test is None:
        return attempt, f"Call test skipped: {call.reason}"
    return attempt.model_copy(update={
        "step": "call", "ok": call.ok, "reason": None if call.ok else call.reason,
        "seconds": round(attempt.seconds + call.seconds, 2), "smoke_test": call.test}), None


async def _next(slot: _Slot, results: dict[str, IntegrationAttempt], limit: int,
                verify: Verify | None) -> Evaluation | None:
    """The next alternative worth trying, verified first; None when there's none left."""
    while slot.queue and slot.fallbacks < limit:
        e = slot.queue.pop(0)
        known = results.get(_name(e))
        if known is not None and not known.ok:
            continue                                  # already failed for another component
        if verify is not None and e.advisories is None and e.dependencies is None:
            e = await verify(e)
            if e.reuse_mode != ReuseMode.DEPEND:
                continue
        slot.fallbacks += 1
        return e
    return None


def _finish(slot: _Slot, notes: dict[str, str], history: list[IntegrationAttempt]) -> bool:
    """Write the slot's outcome into its component plan. True if the pick changed. ``history``: the
    attempts of earlier runs, kept when the pick was swapped by hand (integration "pending")."""
    cp, original = slot.cp, slot.cp.pick
    assert original is not None
    name = _name(slot.current)
    note = notes.get(name)
    slot.attempts = history + slot.attempts
    if slot.passed:
        if slot.current is original:
            cp.integration = Integration(status="passed", attempts=slot.attempts, note=note)
            return False
        first = slot.attempts[len(history)]
        replaced = f"Replaced {_name(original)}, which failed at the {first.step} step."
        cp.integration = Integration(status="passed", attempts=slot.attempts,
                                     note=f"{replaced} {note}" if note else replaced)
        cp.alternatives = [original] + [a for a in cp.alternatives if _name(a) != name]
        cp.pick = slot.current
        return True
    tried = len(slot.attempts) - len(history)
    why = ("The integration time limit was reached." if slot.out_of_time else
           f"No candidate passed ({tried} tried).")
    cp.integration = Integration(status="failed", attempts=slot.attempts,
                                 note=f"{why} Write this part, or choose a package by hand.")
    cp.alternatives = [original] + [a for a in cp.alternatives if _name(a) != _name(original)]
    cp.pick = None
    cp.status = "write"
    return True


async def integrate_plan(plan: BuildPlan, sandbox: Sandbox, writer: TestWriter | None = None, *,
                         verify: Verify | None = None, policy: Policy | None = None) -> BuildPlan:
    """Run the loop on every `depend` pick of ``plan``; results (and replacements) go into the plan.

    ``writer`` writes the smoke tests (none: install and import only). ``verify`` re-checks an
    alternative before it's tried (none: alternatives are tried as planned). ``policy`` is used to
    recompute the plan's licence summary when a pick changes.

    `vendor` picks are copied rather than installed (task 4.6), and `reference` picks are links, so
    they're marked skipped.
    """
    kit = kit_for(plan.stack)
    limits = sandbox.limits
    targets = [cp for cp in plan.components if cp.pick and cp.pick.reuse_mode == ReuseMode.DEPEND]
    for cp in plan.components:
        if cp.pick and cp not in targets:
            cp.integration = Integration(status="skipped",
                                         note=f"{cp.pick.reuse_mode.value} picks aren't installed.")
    if not targets:
        return plan
    ensure = getattr(sandbox, "ensure_image", None)
    if ensure is not None:
        await ensure(kit.image)

    history = {id(cp): cp.integration.attempts for cp in targets
               if cp.integration is not None and cp.integration.status == "pending"}
    deadline = time.monotonic() + limits.run_seconds
    slots = [_Slot(cp, cp.pick, [a for a in cp.alternatives                      # type: ignore[arg-type]
                                 if a.reuse_mode == ReuseMode.DEPEND and a.candidate.source == kit.source])
             for cp in targets]
    results: dict[str, IntegrationAttempt] = {}
    notes: dict[str, str] = {}
    while pending := [s for s in slots if not s.done]:
        new = list(dict.fromkeys((_name(s.current), s.current.candidate.latest_version) for s in pending
                                 if _name(s.current) not in results))
        if new:
            kept = [(_name(s.current), s.current.candidate.latest_version) for s in slots if s.done and s.passed]
            attempts = await check_picks(sandbox, kit, new, also_install=kept)
            calls: dict[str, CallOutcome] = {}
            imported = [(n, v) for n, v in new if attempts[n].ok]
            if writer is not None and imported:
                calls = await call_picks(sandbox, kit, imported, writer)
            for n, _ in new:
                results[n], note = _with_call(attempts[n], calls.get(n), writer)
                if note:
                    notes[n] = note
        for s in pending:
            s.attempts.append(results[_name(s.current)])
            if s.passed:
                s.done = True
            elif time.monotonic() > deadline:
                s.done = s.out_of_time = True
            elif (nxt := await _next(s, results, limits.fallbacks, verify)) is None:
                s.done = True
            else:
                s.current = nxt

    changed = [_finish(s, notes, list(history.get(id(s.cp), []))) for s in slots]
    if any(changed):
        plan.compatibility, plan.obligations = licence_summary(plan.components, plan.target_license, policy)
    return plan
