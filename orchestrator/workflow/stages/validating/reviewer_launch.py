# Copyright 2026 Geser Dugarov
# SPDX-License-Identifier: Apache-2.0
"""The launch of one reviewer round: which reviewer, its record ahead of the spawn, and the charged run.

A round launches the primary reviewer (`REVIEW_AGENT`) or, over a subject the
primary approved, the final one (`FINAL_REVIEW_AGENT`), chosen off the reading
the subject was bound to (`final_review.reviewer_for`) and launched with that
reviewer's own backend, spec, and arguments.

Its spec is persisted BEFORE the spawn, and the subject the reviewer is handed
beside it, in a guarded commit of their own ahead of the launch
(`review_writes.lands_the_launch`), decided on the report records, the pull
request, and the returned-verdict record the subject was bound over, on the
recorded primary approval the reviewer was chosen by, and on the spec and
subject themselves as that reading spelled them, so a launch repeated over a
subject already recorded never runs beside another road's. A primary launch
retires the primary approval in that same commit, and a final launch keeps it.
A backend hiccup that yields no session id, or a round that dies mid-review,
still leaves a durable record of which spec ran that round and what it was
shown, and a config flip mid-flight cannot retroactively rewrite the history.
Overwriting both every round is correct here precisely because the reviewer is
spawned fresh each time rather than resumed. A commit that does not land -- one
of those records moved, a comment that will not read, an edit nobody confirmed
-- spawns no reviewer that tick. Whatever the commit landed over, measured
from the binding reading, is carried onto the state in hand
(`review_comment._ResolvedSubject.lays_over`). The workflow verification
evidence current for that subject is asked behind the commit
(`review_evidence`), since evidence is held to the subject the launch records,
and handed over beside the report. The launch charge the run circuit writes
behind them is the round's own write as well, and is taken into the reading
the round's return is measured against (`_runs_charged`), so a run another
road charges while the reviewer runs is kept the same way.

The final reviewer is handed the very prompt the primary would be: nothing
tells it the primary approved.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from pathlib import Path

from github.Issue import Issue

from orchestrator import config
from orchestrator.config import models as _config_models
from orchestrator.github.client import GitHubClient
from orchestrator.github.pinned_state import PinnedState
from orchestrator.workflow.engine import (
    prompt_delivery as _prompt_delivery,
    review_prompts as _review_prompts,
    run_charge_state as _run_charge_state,
    usage as _usage,
)
from orchestrator.workflow.stages.implementing import session_read as _dev_session_read
from orchestrator.workflow.stages.validating import (
    final_review as _final_review,
    models as _models,
    review_comment as _review_comment,
    review_evidence as _review_evidence,
    review_writes as _review_writes,
)

log = logging.getLogger("orchestrator.workflow")


@dataclass(frozen=True)
class RoundLaunch:
    """What one round launches its reviewer over: the checkout, the round, the thread read, and the subject bound."""

    wt: Path
    round_n: int
    # The pull request the tick read the issue pointed at, as it read it.
    pr_number: object
    delivery: _prompt_delivery.PromptDeliverySnapshot
    # The subject, bound and laid over the state in hand.
    handover: _review_comment._ResolvedSubject


def launches(
    gh: GitHubClient,
    spec: _config_models.RepoSpec,
    issue: Issue,
    state: PinnedState,
    launch: RoundLaunch,
) -> _models._ReviewerRun | None:
    """Choose `launch`'s reviewer, record it ahead of the spawn, and run it; the run, or None where nothing ran.

    None where the launch's commit did not land, and no reviewer is spawned
    this tick.
    """
    reviewer = _final_review.reviewer_for(launch.handover.resolved_over, launch.handover.subject)
    handover = _writes_the_launch(gh, issue, state, launch.handover, reviewer)
    if handover is None:
        return None
    log.info(
        "issue=#%d launches its %s reviewer (%s) for round %d", issue.number,
        "final" if reviewer.final else "primary", reviewer.backend, launch.round_n,
    )
    handover = replace(
        handover, evidence=_review_evidence.handed_evidence(gh, spec, issue, state, handover.subject),
    )
    agent_result, handover = _runs_charged(
        gh, issue, state, handover,
        agent_role="reviewer",
        stage="validating",
        backend=reviewer.backend,
        prompt=_review_prompt(
            spec, issue, state, launch.delivery.rendered_text, handover,
        ),
        cwd=launch.wt,
        agent_spec=reviewer.spec,
        timeout=config.REVIEW_TIMEOUT,
        extra_args=reviewer.args,
        review_round=launch.round_n,
        retry_count=state.get("retry_count"),
    )
    return _models._ReviewerRun(
        wt=launch.wt,
        round_n=launch.round_n,
        pr_number=launch.pr_number,
        agent_result=agent_result,
        delivery=launch.delivery,
        subject=handover.subject,
        resolved_over=handover.resolved_over,
        evidence=handover.evidence,
    )


def _writes_the_launch(
    gh: GitHubClient,
    issue: Issue,
    state: PinnedState,
    handover: _review_comment._ResolvedSubject,
    reviewer: _final_review.Reviewer,
) -> _review_comment._ResolvedSubject | None:
    """Commit `reviewer`'s spec and its subject BEFORE the spawn; the subject over that commit.

    The launch charge writes only the fields it took, so without a write of
    their own nothing would put these two down until the reviewer returned,
    and a round that died mid-review would leave no record of which spec ran
    or what it was shown. They are committed over the comment as
    `review_report` bound it an instant ago -- carrying the report records,
    the pull request, and the verdict record in hand -- rather than as the
    state in hand (`review_writes.lands_the_launch`): that state carries what
    this tick staged for the round's own write, a cleared park and a cap
    grant's round reset among them, and a launch the run circuit refuses
    discards those, which is what lets the grant be honored again once an
    agent-run grant hands the park back. Whatever the commit landed over -- a
    run another road charged since the binding, say -- is carried onto the
    state in hand with the launch's own fields, measured from the binding
    reading (`review_comment._ResolvedSubject.lays_over`). None where the
    commit did not land: a record the round was decided on moved, the comment
    would not read, or the edit was never confirmed, and no reviewer is
    spawned this tick.

    The evidence the reviewer is handed is asked only behind that, by the
    caller, since the proof holds evidence this orchestrator executed to the
    subject the launch records, and reviewer-reported evidence to the subject
    the last returned reviewer read -- this one's only where nothing moved
    since.
    """
    landed = _review_writes.lands_the_launch(gh, issue, state, handover, reviewer)
    if landed is None:
        return None
    launched = replace(handover, resolved_over=landed)
    launched.lays_over(state, handover.resolved_over)
    return launched


def _runs_charged(
    gh: GitHubClient,
    issue: Issue,
    state: PinnedState,
    handover: _review_comment._ResolvedSubject,
    **request,
) -> tuple[_models.AgentResult, _review_comment._ResolvedSubject]:
    """Run the reviewer `request` describes, charged; its result, and the reading its return is measured against.

    The run circuit charges the launch on the comment behind the launch's
    write, and merges onto `state` only the fields the charge moved. Those are
    the round's own write as well, so the comment the verdict's return is
    measured against is the launch's write with them taken into it
    (`review_comment._ResolvedSubject.carrying`): left out of it, the count
    would read as a field this tick staged and never wrote, and a reading that
    keeps this tick's own moves over records that stand would keep this
    charge's count over a newer one another road's charge wrote meanwhile, and
    write it back.
    """
    before = dict(state.state_data)
    ran = _usage._run_agent_tracked(
        gh, _run_charge_state.AgentRunBudget(issue=issue, state=state), **request,
    )
    return ran, handover.carrying(before, state)


def _review_prompt(
    spec: _config_models.RepoSpec,
    issue: Issue,
    state: PinnedState,
    thread_text: str,
    handover: _review_comment._ResolvedSubject,
) -> str:
    """The prompt one round's reviewer is handed, over the subject and evidence the round resolved."""
    _, dev_backend, _, _ = _dev_session_read._read_dev_session(state)
    return _review_prompts._build_review_prompt(
        spec, issue, thread_text, config.default_repo_specs(),
        _review_prompts.ReviewHandover(
            dev_backend=dev_backend, subject=handover.subject, evidence=handover.evidence,
        ),
    )
