# Copyright 2026 Geser Dugarov
# SPDX-License-Identifier: Apache-2.0
"""What a reviewer round writes onto the pinned comment, and the room kept for it.

A round writes onto the comment the developer report it reviews settled on,
at three points. Before the spawn it writes the spec of the reviewer it
launches -- the primary or the final one (`final_review.reviewer_for`) -- and
the subject the reviewer is handed (`_records_the_launch`), durably and ahead
of the launch, so a round that dies mid-review still says what it was shown;
the launch of a primary one retires the record of a primary approval in that
same write (`_retires_the_primary_approval`).
At the launch the circuit writes the lifetime run charge, and as the reviewer
returns the tracked boundary accounts its usage in a commit of its own
(`usage_checkpoint`). On the return the round writes the session the reviewer
ran as, when it returned, and the subject it was handed, again, as the one a
reviewer really read (`_records_the_return`) -- and, where it approves, the
subject the approval covers in that same write. The writers here only stage;
the launch and the return land through guarded commits (`review_writes`).

A developer report is accepted only where the comment its settlement leaves
has room for every one of those (`reserves_the_round`). Otherwise a report
accepted at the ceiling is followed by a launch whose charge GitHub refuses on
every tick, or by an approval refused after the reviewer it cost has run. Each
is replayed through the writer that makes it, at the widest it can be written:
the subject at `ReviewSubject.widest`, the reviewer spec as the wider of the
two configured (`final_review.widest_reviewer_spec`), the charge at the widest
count this domain records with a fingerprint as wide as the digest a launch is
named by, and the session at the width of the UUID every session id is read
as. Where a final reviewer is configured, the primary approval its handoff
records is reserved too, at the widest subject; where none is, nothing ever
writes that record, and no room is kept for it. Each REPLACES what stands under
its key, so the widest of each bounds what any number of later rounds leaves.

The usage accounting is no part of the round's writes, and is not reserved
here. Its counters are running totals every agent run on the issue adds to,
put down by the developer run whose report this is wherever its usage parsed,
and a run grows them by digits rather than by a record -- which no measurement
in this repository models for any run.
"""
from __future__ import annotations

import hashlib
from uuid import UUID

from orchestrator import config
from orchestrator.github.pinned_state import PinnedState
from orchestrator.workflow.engine import (
    report_record_values as _record_values,
    review_subjects as _review_subjects,
    run_ledger as _run_ledger,
    run_ledger_values as _run_ledger_values,
    usage as _usage,
)
from orchestrator.workflow.stages.validating import final_review as _final_review

_REVIEW_AGENT = "review_agent"

_BACKENDS = ("codex", "claude", "agy")

_LAST_REVIEW_SESSION_ID = "last_review_session_id"

_LAST_REVIEW_AT = "last_review_at"

# A launch is charged under the SHA-256 hex digest of what it is, so this is as
# wide as any fingerprint the charge records.
_WIDEST_FINGERPRINT = "f" * len(hashlib.sha256().hexdigest())

# A reviewer never resumes, so the session id it is recorded with is the one
# read off its output, which is always a UUID -- and every UUID is spelled at
# this one width.
_WIDEST_SESSION_ID = str(UUID(int=0))


def _records_the_launch(
    state: PinnedState,
    subject: _review_subjects.ReviewSubject,
    reviewer_spec: str | None = None,
) -> None:
    """Stage the spec of the reviewer launched and the subject it is handed.

    `reviewer_spec` is the spec the round launches (`final_review.Reviewer`);
    None records the configured `REVIEW_AGENT`. The reviewer is spawned fresh
    every round with no resume, so both are overwritten every round, and a
    config flip mid-flight cannot rewrite which spec ran a round or what it
    was shown. The caller writes.
    """
    state.set(_REVIEW_AGENT, config.REVIEW_AGENT_SPEC if reviewer_spec is None else reviewer_spec)
    _review_subjects.record_reviewed(state, subject)


def _retires_the_primary_approval(state: PinnedState) -> None:
    """Stage the end of the recorded primary approval, where the comment has the record; the caller writes.

    A primary reviewer's launch starts the two-stage review over, so the
    record lives only between a primary approval and the next primary launch.
    Left standing, a primary launched over the very subject it names -- with
    `FINAL_REVIEW_AGENT` off at the launch and back on by the approval --
    would return an approval that reads as the final reviewer's, and the
    approval arc would run with no final review. Only where the key is
    present, so an issue that never carried one is not given it.
    """
    if state.carries(_final_review.PRIMARY_APPROVED_SUBJECT):
        state.set(_final_review.PRIMARY_APPROVED_SUBJECT, None)


def reviewer_backend(state: PinnedState) -> str:
    """The backend the reviewer of the recorded round ran under.

    The first word of the spec `_records_the_launch` recorded, lowercased. A
    record that is missing, not a string, or names no known backend reads as
    the configured `REVIEW_AGENT`.
    """
    recorded = state.get(_REVIEW_AGENT)
    words = recorded.split() if isinstance(recorded, str) else []
    backend = words[0].lower() if words else ""
    return backend if backend in _BACKENDS else config.REVIEW_AGENT


def _records_the_return(
    state: PinnedState,
    session_id: str | None,
    subject: _review_subjects.ReviewSubject,
) -> None:
    """Stage what a returned reviewer leaves: its session, when, and what it read.

    The subject is the one the launch wrote, recorded again because only this
    write says a reviewer was really handed it: the launch's own goes down
    before the run budget is asked, so a launch that budget refused leaves it
    beside a reviewer nobody invoked. A run that yielded no session id leaves
    the last one standing. Its usage is not staged: the tracked boundary
    accounted it as the reviewer returned. The caller writes.
    """
    if session_id:
        state.set(_LAST_REVIEW_SESSION_ID, session_id)
    state.set(_LAST_REVIEW_AT, _usage._now_iso())
    state.set(_review_subjects.RETURNED_SUBJECT, subject.recorded())


def reserves_the_round(state: PinnedState) -> None:
    """Stage every record a reviewer round writes, each at its widest.

    For a measurement, never for a write: `report_record_state` asks it of the
    comment a settlement would leave. The approval goes down without the
    stamps it retires, since the docs pass and the ready ping behind it write
    them back. The primary approval is reserved only where a final reviewer
    is configured to hand it to, so a comment without one keeps exactly the
    room it had before that role existed.
    """
    widest = _review_subjects.ReviewSubject.widest()
    _records_the_launch(state, widest, _final_review.widest_reviewer_spec())
    # The charge adds one to the count it finds, so it is left one short of
    # the widest and charged through the ledger's own writer.
    state.set(
        _run_ledger_values.AGENT_RUNS_USED, _record_values.MAX_RECORDED_NUMBER - 1,
    )
    _run_ledger._reserve_run(state, _WIDEST_FINGERPRINT)
    _records_the_return(state, _WIDEST_SESSION_ID, widest)
    state.set(_review_subjects.APPROVED_SUBJECT, widest.recorded())
    if config.FINAL_REVIEW_AGENT_SPEC:
        state.set(_final_review.PRIMARY_APPROVED_SUBJECT, widest.recorded())
