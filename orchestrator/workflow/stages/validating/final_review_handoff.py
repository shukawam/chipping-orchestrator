# Copyright 2026 Geser Dugarov
# SPDX-License-Identifier: Apache-2.0
"""A primary reviewer's approval handed to the final reviewer in place of the approval arc.

With `FINAL_REVIEW_AGENT` set, an approval the primary reviewer returned --
proved over the evidence it relies on (`unverified_approvals.approves`) --
does not reach the approval arc. It is handed over instead: the verdict it
was persisted as is retired, and the subject it approved is recorded under
`final_review.PRIMARY_APPROVED_SUBJECT`, in ONE guarded commit (`HANDOFF`)
decided on the records the verdict stands on (`review_writes.VERDICT_STANDS_ON`).
The label stays `workflow:validating`, and the next round over that very
subject launches the final reviewer (`final_review.reviewer_for`).

A commit that does not land writes nothing and leaves the verdict waiting, so
a later tick finishes it through the same road (`review_resume`) with no
reviewer launched, and hands it over then; an approval is never carried on
without the record that says the final reviewer is owed. Only once the commit
lands is the notice posted on the pull request. It is no record anything reads:
a notice GitHub refuses is logged and lost, never posted again, since a retry
would have to be decided on whether the first one landed.
"""
from __future__ import annotations

import logging

from github.Issue import Issue

from orchestrator import config
from orchestrator.github.client import GitHubClient
from orchestrator.github.pinned_state import PinnedState
from orchestrator.workflow.engine import comments as _comments, report_commits as _commits
from orchestrator.workflow.stages.validating import (
    final_review as _final_review,
    handoff as _handoff,
    models as _models,
    review_records as _review_records,
    review_verdicts as _verdicts,
    review_writes as _review_writes,
)

log = logging.getLogger("orchestrator.workflow")

# The handoff: the primary's verdict retired beside the subject it approved,
# decided on everything that verdict stands on.
HANDOFF = _commits.ReportWrite(
    owned=frozenset((_verdicts.RETURNED_VERDICT, _final_review.PRIMARY_APPROVED_SUBJECT)),
    decided_on=_review_writes.VERDICT_STANDS_ON,
)


def hands_to_final_review(
    gh: GitHubClient, issue: Issue, state: PinnedState, run: _models._ReviewerRun,
) -> bool:
    """Hand the approval `run` returned to the final reviewer; whether the handoff landed.

    The approval handed is the one `state` has waiting where that is `run`'s
    (`handoff._Held.of_the_approval`); none waiting hands nothing. Retired,
    and its subject recorded as the primary's approval, in one guarded commit;
    a commit that did not land leaves the verdict waiting. The notice behind
    it is posted once, and a failure to post it changes nothing.
    """
    held = _handoff._Held.of_the_approval(state, run).verdict
    if held is None:
        return False
    if not _verdicts.drops_the_verdict(state, only=held):
        return False
    state.set(_final_review.PRIMARY_APPROVED_SUBJECT, run.subject.recorded())
    if not _review_writes.lands(gh, issue, state, HANDOFF):
        return False
    _posts_the_notice(gh, issue, state, run)
    log.info(
        "issue=#%d handed its %s reviewer's approval of round %d to the final reviewer (%s)",
        issue.number, _review_records.reviewer_backend(state), run.round_n, config.FINAL_REVIEW_AGENT,
    )
    return True


def _posts_the_notice(gh: GitHubClient, issue: Issue, state: PinnedState, run: _models._ReviewerRun) -> None:
    """Say on the pull request that the primary approved and the final reviewer is next; a failure is logged."""
    if run.pr_number is None:
        return
    primary = _review_records.reviewer_backend(state)
    try:
        _comments._post_pr_comment(
            gh,
            int(run.pr_number),
            state,
            f":arrow_right: {primary} review approved. Handing the same head to the final review "
            f"({config.FINAL_REVIEW_AGENT}) before it moves on.",
        )
    except Exception:
        log.exception("issue=#%s could not post its final-review handoff to PR #%s", issue.number, run.pr_number)
