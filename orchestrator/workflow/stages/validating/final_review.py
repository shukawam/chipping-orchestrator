# Copyright 2026 Geser Dugarov
# SPDX-License-Identifier: Apache-2.0
"""Which reviewer a round launches: the primary `REVIEW_AGENT`, or the final `FINAL_REVIEW_AGENT`.

With `FINAL_REVIEW_AGENT` set, an approval moves on only once both reviewers
have approved one subject -- pull request, head, requirements, and report. The
primary's approval is recorded under `PRIMARY_APPROVED_SUBJECT` in place of the
approval arc, and a round handing over that very subject launches the final
reviewer. Whether a round is the primary's or the final's is never recorded
beside its verdict: it is read off that record against the subject the round
hands over, so any member of the subject moving -- a push, a later report,
moved requirements -- puts the next round back on the primary. A primary
launch retires the record (`review_writes.lands_the_launch`), so it stands
only between a primary approval and the next primary launch.

The record is compared as the comment's JSON spells it, never with Python's
`==`, which calls `true` the pull request `1` and `11.0` the pull request `11`:
a record spelling either names a subject the primary never approved. A record
that is missing or no object at all is no primary approval either.

With `FINAL_REVIEW_AGENT` empty every round is the primary's, as it was before
the role existed. The configuration is read when asked, never at import.
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from orchestrator import config
from orchestrator.workflow.engine import review_subjects as _review_subjects

# The subject the primary reviewer approved, which the final reviewer is
# launched over and the approval arc waits on.
PRIMARY_APPROVED_SUBJECT = "review_primary_approved_subject"


@dataclass(frozen=True)
class Reviewer:
    """One reviewer a round can launch: its spec as configured, its backend and CLI arguments, and which role it is."""

    spec: str
    backend: str
    args: tuple[str, ...]
    final: bool


def reviewer_for(comment: Mapping[str, Any], subject: _review_subjects.ReviewSubject) -> Reviewer:
    """The reviewer a round handing `subject` over launches, as `comment` records the primary approval.

    The final reviewer only where one is configured and the primary approved
    exactly `subject`; the primary everywhere else.
    """
    if config.FINAL_REVIEW_AGENT_SPEC and _primary_approved(comment, subject):
        return Reviewer(
            config.FINAL_REVIEW_AGENT_SPEC, config.FINAL_REVIEW_AGENT, config.FINAL_REVIEW_AGENT_ARGS, final=True,
        )
    return Reviewer(config.REVIEW_AGENT_SPEC, config.REVIEW_AGENT, config.REVIEW_AGENT_ARGS, final=False)


def owes_final_review(comment: Mapping[str, Any], subject: _review_subjects.ReviewSubject) -> bool:
    """Whether an approval of `subject` still owes the final reviewer's: one is configured, and has not been launched.

    True where a final reviewer is configured and `comment` records no primary
    approval of exactly `subject`, so the approval in hand is the primary's.
    """
    return bool(config.FINAL_REVIEW_AGENT_SPEC) and not _primary_approved(comment, subject)


def widest_reviewer_spec() -> str:
    """The configured reviewer spec whose record is the widest, as the comment's JSON spells it.

    The primary's where the two are as wide, and where no final reviewer is
    configured.
    """
    return max(
        (config.REVIEW_AGENT_SPEC, config.FINAL_REVIEW_AGENT_SPEC),
        key=lambda spec: len(json.dumps(spec)),
    )


def _primary_approved(comment: Mapping[str, Any], subject: _review_subjects.ReviewSubject) -> bool:
    """Whether `comment` records a primary approval of exactly `subject`, compared as JSON spells both."""
    recorded = comment.get(PRIMARY_APPROVED_SUBJECT)
    if not isinstance(recorded, dict):
        return False
    handed = json.dumps(subject.recorded(), sort_keys=True)
    return json.dumps(recorded, sort_keys=True) == handed
