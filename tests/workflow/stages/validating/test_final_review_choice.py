# Copyright 2026 Geser Dugarov
# SPDX-License-Identifier: Apache-2.0
"""Which reviewer a round launches, the spec its launch records, and the room kept for both."""

from __future__ import annotations

import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from orchestrator import config
from orchestrator.github.pinned_state import PinnedState
from orchestrator.github.pull_request_reports import ReportLocation
from orchestrator.workflow.engine.review_subjects import ReviewReport, ReviewSubject
from orchestrator.workflow.stages.validating import (
    final_review,
    handoff as _handoff,
    review_comment as _review_comment,
    review_records as _review_records,
    review_writes as _review_writes,
)
from tests.workflow.stages.validating import validating_review_test_support as review_support

COMMIT_WIDTH = 40
DIGEST_WIDTH = 64
PR = 11
HEAD = "a" * COMMIT_WIDTH
REQS = "b" * DIGEST_WIDTH
DIGEST = "c" * DIGEST_WIDTH
SUBJECT = ReviewSubject(pr_number=PR, commit=HEAD, requirements_revision=REQS, report=ReviewReport(
    text="", report_revision=1, content_revision=DIGEST, source_sha=HEAD,
    requirements_revision=REQS, location=ReportLocation(pr_number=PR)))
FINAL_SPEC = "agy --model gemini-4-neon-high"
FINAL_ARGS = ("--model", "gemini-4-neon-high")
PRIMARY = final_review.PRIMARY_APPROVED_SUBJECT
PR_MEMBER = "pr"
CODEX = "codex"
AGY = "agy"
REVIEW_AGENT = "review_agent"
ISSUE = review_support.FRESH_REVIEW_ISSUE
RUN_AGENT = review_support.RUN_AGENT
# Every member a recorded subject carries, each moved to a value it does not hold.
MOVED_MEMBERS = (
    (PR_MEMBER, 12),
    ("sha", "d" * COMMIT_WIDTH),
    ("requirements", "e" * DIGEST_WIDTH),
    ("report_revision", 2),
    ("report_content", "f" * DIGEST_WIDTH),
)
# Records that read as no primary approval of SUBJECT: none, no object, an
# empty one, and the pull request spelled as Python's `==` alone calls 11.
UNREADABLE_RECORDS = (
    None,
    "garbage",
    {},
    {**SUBJECT.recorded(), PR_MEMBER: True},
    {**SUBJECT.recorded(), PR_MEMBER: 11.0},
)


class _Roles:
    def roles(self, final_spec: str = FINAL_SPEC) -> ExitStack:
        final = (AGY, FINAL_ARGS) if final_spec else ("", ())
        stack = ExitStack()
        for name, role_value in (
            ("REVIEW_AGENT", CODEX),
            ("REVIEW_AGENT_SPEC", CODEX),
            ("REVIEW_AGENT_ARGS", ()),
            ("FINAL_REVIEW_AGENT", final[0]),
            ("FINAL_REVIEW_AGENT_SPEC", final_spec),
            ("FINAL_REVIEW_AGENT_ARGS", final[1]),
        ):
            stack.enter_context(patch.object(config, name, role_value))
        return stack


class ReviewerChoiceTest(unittest.TestCase, _Roles):
    def test_off_launches_primary_over_a_match(self) -> None:
        with self.roles(final_spec=""):
            chosen = final_review.reviewer_for({PRIMARY: SUBJECT.recorded()}, SUBJECT)
        self.assertEqual(chosen, final_review.Reviewer(CODEX, CODEX, (), False))

    def test_matching_record_launches_final(self) -> None:
        with self.roles():
            chosen = final_review.reviewer_for({PRIMARY: SUBJECT.recorded()}, SUBJECT)
        self.assertEqual(chosen, final_review.Reviewer(FINAL_SPEC, AGY, FINAL_ARGS, True))

    def test_any_member_moved_launches_primary(self) -> None:
        for member, other in MOVED_MEMBERS:
            with self.subTest(member=member), self.roles():
                record = {**SUBJECT.recorded(), member: other}
                self.assertFalse(final_review.reviewer_for({PRIMARY: record}, SUBJECT).final)

    def test_unreadable_record_launches_primary(self) -> None:
        for record in UNREADABLE_RECORDS:
            with self.subTest(record=record), self.roles():
                self.assertFalse(final_review.reviewer_for({PRIMARY: record}, SUBJECT).final)

    def test_owes_final_review_reads_live_config(self) -> None:
        with self.roles():
            self.assertTrue(final_review.owes_final_review({}, SUBJECT))
            self.assertFalse(final_review.owes_final_review({PRIMARY: SUBJECT.recorded()}, SUBJECT))
        with self.roles(final_spec=""):
            self.assertFalse(final_review.owes_final_review({}, SUBJECT))


class LaunchRecordTest(unittest.TestCase, _Roles):
    def test_launch_records_the_spec_it_ran(self) -> None:
        state = PinnedState(state_data={})
        _review_records._records_the_launch(state, SUBJECT, FINAL_SPEC)
        self.assertEqual(state.get(REVIEW_AGENT), FINAL_SPEC)

    def test_launch_without_spec_records_primary(self) -> None:
        state = PinnedState(state_data={})
        with self.roles():
            _review_records._records_the_launch(state, SUBJECT)
        self.assertEqual(state.get(REVIEW_AGENT), CODEX)

    def test_reservation_covers_record_and_spec(self) -> None:
        state = PinnedState(state_data={})
        with self.roles():
            _review_records.reserves_the_round(state)
        self.assertEqual(state.get(PRIMARY), ReviewSubject.widest().recorded())
        self.assertEqual(state.get(REVIEW_AGENT), FINAL_SPEC)

    def test_reservation_without_final_unchanged(self) -> None:
        state = PinnedState(state_data={})
        with self.roles(final_spec=""):
            _review_records.reserves_the_round(state)
        self.assertNotIn(PRIMARY, state.state_data)
        self.assertEqual(state.get(REVIEW_AGENT), CODEX)

    def test_launch_is_decided_on_the_primary_record(self) -> None:
        self.assertIn(PRIMARY, _review_writes._LAUNCH.decided_on)

    def test_launch_owns_the_primary_record(self) -> None:
        self.assertIn(PRIMARY, _review_writes._LAUNCH.owned)


class PrimaryRecordLaunchTest(unittest.TestCase, _Roles, review_support.FreshReviewFixtureMixin):
    def test_primary_launch_retires_a_stale_record(self) -> None:
        github, issue = self._seeded(**{PRIMARY: {PR_MEMBER: 999}})
        with self.roles():
            mocks = self._run_validating(github, issue, run_agent=review_support._agent(timed_out=True))
        launched = [call.args[0] for call in mocks[RUN_AGENT].call_args_list]
        self.assertEqual(launched, [CODEX])
        self.assertIsNone(github.pinned_data(ISSUE).get(PRIMARY))

    def test_final_launch_keeps_the_primary_record(self) -> None:
        reviewer = final_review.Reviewer(FINAL_SPEC, AGY, FINAL_ARGS, True)
        pinned = self._launched_over({PRIMARY: SUBJECT.recorded()}, reviewer)
        self.assertEqual(pinned[REVIEW_AGENT], FINAL_SPEC)
        self.assertEqual(pinned[PRIMARY], SUBJECT.recorded())

    def test_primary_launch_adds_no_record(self) -> None:
        reviewer = final_review.Reviewer(CODEX, CODEX, (), False)
        pinned = self._launched_over({}, reviewer)
        self.assertEqual(pinned[REVIEW_AGENT], CODEX)
        self.assertNotIn(PRIMARY, pinned)

    def _launched_over(self, seeded: dict, reviewer: final_review.Reviewer) -> dict:
        github = review_support.FakeGitHubClient()
        issue = review_support.make_issue(ISSUE, label=review_support.LABEL_VALIDATING)
        github.add_issue(issue)
        github.seed_state(ISSUE, pr_number=PR, **seeded)
        state = github.read_pinned_state(issue)
        handover = _review_comment._ResolvedSubject(SUBJECT, dict(state.state_data))
        self.assertIsNotNone(_review_writes.lands_the_launch(github, issue, state, handover, reviewer))
        return github.pinned_data(ISSUE)



class ApprovalCommentTest(unittest.TestCase):
    def test_approval_names_recorded_reviewer(self) -> None:
        body = self._body_for({REVIEW_AGENT: FINAL_SPEC})
        self.assertTrue(body.startswith(":white_check_mark: agy review approved."))

    def test_approval_names_codex_when_recorded(self) -> None:
        body = self._body_for({REVIEW_AGENT: CODEX})
        self.assertTrue(body.startswith(":white_check_mark: codex review approved."))

    def _body_for(self, recorded: dict) -> str:
        posted: list[str] = []
        with patch.object(
            _handoff._comments, "_post_pr_comment", side_effect=lambda *args: posted.append(args[3]),
        ):
            _handoff._post_approval_comment(
                MagicMock(), MagicMock(), PinnedState(state_data=recorded), SimpleNamespace(pr_number=PR),
            )
        return posted[0]


if __name__ == "__main__":
    unittest.main()
