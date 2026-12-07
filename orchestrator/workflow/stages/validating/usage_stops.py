# Copyright 2026 Geser Dugarov
# SPDX-License-Identifier: Apache-2.0
"""The park a reviewer its account's usage limit or quota stopped takes.

A Codex turn its account's usage limit stopped, and an Antigravity run its
account quota stopped (named by `terminal_failure.quota_exhausted`), both
leave no final message a verdict could be read from. Read as one they would
park as a crash the next quiet tick retries -- a launch spent finding out the
quota has not reset -- so both park under `reviewer_usage_limit`, which only a
trusted `/orchestrator continue` releases.
"""
from __future__ import annotations

import logging

from github.Issue import Issue

from orchestrator import config
from orchestrator.agents import models as _agent_models, provider_failures as _provider_failures
from orchestrator.github.client import GitHubClient
from orchestrator.github.pinned_state import PinnedState
from orchestrator.workflow.engine import agent_diagnostics as _agent_diagnostics, guards as _guards
from orchestrator.workflow.stages.validating import (
    models as _models,
    review_records as _review_records,
    review_writes as _review_writes,
    state as _state,
)

log = logging.getLogger("orchestrator.workflow")


def _notice(
    issue: Issue, review: _agent_models.AgentResult, state: PinnedState,
) -> str | None:
    """The park notice for a reviewer its account's usage limit stopped, else None.

    A Codex limit keeps its own wording. An Antigravity reviewer whose failure
    record names the exhausted account quota is named by the backend the round
    ran under, with the reset the CLI gave.
    """
    stopped = _provider_failures.codex_usage_limit_failure(review)
    if stopped is not None:
        return (
            f"{config.HITL_MENTIONS} reviewer stopped on the exhausted Codex "
            "usage limit, so this round produced no review. Once the limit "
            "resets, a trusted `/orchestrator continue` retries the "
            "reviewer; no later poll or other reply does, and the pull "
            "request, worktree, and review round stay as they are."
            f"{_agent_diagnostics._format_usage_limit_diagnostics(stopped)}"
        )
    failure = review.terminal_failure
    if failure is None or not failure.quota_exhausted:
        return None
    log.warning(
        "#%s reviewer stopped on the Antigravity account quota: quota_reset=%s exit_code=%s",
        issue.number, failure.quota_reset, review.exit_code,
    )
    backend = _review_records.reviewer_backend(state)
    return (
        f"{config.HITL_MENTIONS} reviewer ({backend}) stopped on its exhausted "
        "Antigravity account quota, so this round produced no review. Once "
        "the quota resets, a trusted `/orchestrator continue` retries the "
        "reviewer; no later poll or other reply does, and the pull request, "
        "worktree, and review round stay as they are."
        f"{_agent_diagnostics._format_quota_diagnostics(review)}"
    )


def _parks(
    gh: GitHubClient,
    issue: Issue,
    state: PinnedState,
    reviewer_run: _models._ReviewerRun,
    notice: str,
) -> None:
    """Park the round under `reviewer_usage_limit` with `notice`, recording the return."""
    review = reviewer_run.agent_result
    _review_writes.parks_the_return(gh, issue, state, reviewer_run, (
        _state._REASON_REVIEWER_USAGE_LIMIT,
        lambda: _guards._park_awaiting_human(
            gh, issue, state, notice,
            reason=_state._REASON_REVIEWER_USAGE_LIMIT,
            agent_role="reviewer",
            session_id=review.session_id,
            review_round=reviewer_run.round_n,
            retry_count=_guards._safe_int(state.get("retry_count")),
            pr_number=_guards._safe_int(reviewer_run.pr_number),
            bounded=True,
        ),
    ))


def parks_a_usage_stop(
    gh: GitHubClient,
    issue: Issue,
    state: PinnedState,
    reviewer_run: _models._ReviewerRun,
) -> bool:
    """Park the round when the reviewer was stopped by its account's limit; whether it did."""
    stop_notice = _notice(issue, reviewer_run.agent_result, state)
    if stop_notice is None:
        return False
    _parks(gh, issue, state, reviewer_run, stop_notice)
    return True
