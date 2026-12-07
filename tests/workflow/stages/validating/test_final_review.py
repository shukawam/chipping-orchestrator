# Copyright 2026 Geser Dugarov
# SPDX-License-Identifier: Apache-2.0
"""A primary approval handed to the final reviewer, and only both approvals reaching the approval arc."""

from __future__ import annotations

import unittest
from contextlib import ExitStack
from unittest.mock import MagicMock, patch

from orchestrator import config
from orchestrator.github.pinned_state import PinnedState
from orchestrator.workflow.stages.validating import (
    final_review,
    final_review_handoff,
    review_verdicts as _verdicts,
)
from tests.support.publication import LandingPush
from tests.workflow.agent_failure_values import agy_quota_stop
from tests.workflow.stages.validating import validating_review_test_support as review_support

PRIMARY = final_review.PRIMARY_APPROVED_SUBJECT
FINAL_SPEC = "agy --model gemini-4-neon-high"
FINAL_ARGS = ("--model", "gemini-4-neon-high")
TRUSTED_LOGIN = "geserdugarov"
ISSUE = review_support.FRESH_REVIEW_ISSUE
PR = review_support.FRESH_REVIEW_PR
RUN_AGENT = review_support.RUN_AGENT
CODEX = "codex"
AGY = "agy"
NOTICE = ":arrow_right:"
PARK_REASON = "park_reason"
CONTINUE_ID = 1400
LAST_ROUND = 2
ROUND_CAP = 3
# The fix loop holds a completed run to the report contract, so a run that
# commits here says what it did the way a developer does.
FIXED_MESSAGE = review_support._reported("fixed")
# The write a refused handoff is refused against, as the module defines it.
REAL_LANDS = final_review_handoff._review_writes.lands


def _approval():
    """A reviewer run that approves."""
    return review_support._agent(last_message=review_support.REVIEW_APPROVED_MESSAGE)


def _final_role(final_spec: str) -> tuple[tuple[str, object], ...]:
    """The final reviewer's settings as `final_spec` configures it, empty where it is."""
    final = (AGY, FINAL_ARGS) if final_spec else ("", ())
    return (
        ("FINAL_REVIEW_AGENT", final[0]),
        ("FINAL_REVIEW_AGENT_SPEC", final_spec),
        ("FINAL_REVIEW_AGENT_ARGS", final[1]),
    )


def _launched(mocks) -> list[str]:
    """The backend of every agent one tick launched, in order."""
    return [call.args[0] for call in mocks[RUN_AGENT].call_args_list]


class _TwoStageTicks(review_support.FreshReviewFixtureMixin):
    """Ticks over one validating issue, with codex the primary reviewer and `final_spec` the final one."""

    final_spec = FINAL_SPEC

    def _seeds(self, **state) -> None:
        github, issue = self._seeded(**state)
        self.github = github
        self.issue = issue

    def _ticks(self, **run_options):
        """One validating tick under both reviewer roles as configured now."""
        with ExitStack() as stack:
            for name, role_value in (
                ("REVIEW_AGENT", CODEX),
                ("REVIEW_AGENT_SPEC", CODEX),
                ("REVIEW_AGENT_ARGS", ()),
                ("ALLOWED_ISSUE_AUTHORS", (TRUSTED_LOGIN,)),
                *_final_role(self.final_spec),
            ):
                stack.enter_context(patch.object(config, name, role_value))
            return self._run_validating(self.github, self.issue, **run_options)

    def _approve(self, run_agent=None):
        """One tick whose reviewer approves the head the pull request stands on."""
        return self._ticks(run_agent=run_agent or _approval(), head_shas=(review_support.BEFORE_FIX_SHA,))

    def _documenting(self) -> bool:
        return (ISSUE, review_support.LABEL_DOCUMENTING) in self.github.label_history

    def _pinned(self) -> dict:
        return self.github.pinned_data(ISSUE)

    def _posted(self, opening: str) -> list[str]:
        """The pull request comments that open with `opening`."""
        return [body for _, body in self.github.posted_pr_comments if body.startswith(opening)]

    def _assert_final_approved(self, mocks) -> None:
        """`mocks` launched the final reviewer alone, and its approval reached the approval arc."""
        self.assertEqual(_launched(mocks), [AGY])
        self.assertTrue(self._documenting())


class FinalReviewJourneyTest(unittest.TestCase, _TwoStageTicks):
    def test_primary_then_final_reaches_documenting(self):
        self._seeds()
        first = self._approve()
        self.assertEqual(_launched(first), [CODEX])
        self.assertFalse(self._documenting())
        pinned = self._pinned()
        self.assertEqual(pinned[PRIMARY], pinned["review_returned_subject"])
        self.assertIsNone(pinned.get("review_returned_verdict"))
        self.assertTrue(any(
            ":arrow_right: codex review approved." in body and "final review (agy)" in body
            for body in self._posted(NOTICE)
        ))
        self._assert_final_round(self._approve())

    def test_final_change_request_restarts_primary(self):
        self._seeds()
        self._approve()
        fixed = self._ticks(
            run_agent=[
                review_support._agent(
                    session_id="rev-sess", last_message=review_support.REVIEW_CHANGES_REQUESTED_MESSAGE,
                ),
                review_support._agent(session_id=review_support.DEV_SESSION, last_message=FIXED_MESSAGE),
            ],
            dirty_files=(), push_branch=LandingPush(self.github, PR), head_shas=review_support.FIX_HEAD_SHAS,
        )
        self.assertEqual(_launched(fixed)[0], AGY)
        self.assertTrue(self._posted(":eyes: agy review (round 1/"))
        self.assertEqual(self._pinned()["review_round"], 1)
        self.assertFalse(self._documenting())
        # The fix's report is still owed in this world, so no reviewer runs
        # next; the primary approval names the head the push replaced, so the
        # next round over the pushed head is the primary's.
        self.assertEqual(self._pinned()[PRIMARY]["sha"], review_support.BEFORE_FIX_SHA)
        self.assertEqual(self.github.get_pr(PR).head.sha, review_support.AFTER_FIX_SHA)

    def test_final_failures_never_reach_the_arc(self):
        for failure, reason in (
            (review_support._agent(timed_out=True), "reviewer_timeout"),
            (agy_quota_stop(), "reviewer_usage_limit"),
            (review_support._agent(last_message="", exit_code=1), "reviewer_failed"),
        ):
            with self.subTest(reason=reason):
                self._seeds()
                self._approve()
                recorded = self._pinned()[PRIMARY]
                failed = self._ticks(run_agent=failure)
                self.assertEqual(_launched(failed), [AGY])
                self.assertEqual(self._pinned()[PARK_REASON], reason)
                self.assertEqual(self._pinned()[PRIMARY], recorded)
                if reason == "reviewer_usage_limit":
                    latest = self.github.posted_comments[-1][1]
                    self.assertIn("reviewer (agy)", latest)
                    self.assertIn("Antigravity account quota", latest)
                self.assertFalse(self._documenting())

    def test_final_no_verdict_never_reaches_the_arc(self):
        self._seeds()
        self._approve()
        recorded = self._pinned()[PRIMARY]
        unread = self._ticks(run_agent=review_support._agent(last_message="I'm not sure what to think"))
        self.assertEqual(_launched(unread), [AGY])
        # A verdict nobody can read parks for a human, under no kept reason.
        self.assertTrue(self._pinned()["awaiting_human"])
        self.assertEqual(self._pinned()[PRIMARY], recorded)
        self.assertFalse(self._documenting())

    def test_final_quota_continue_relaunches_final(self):
        self._seeds()
        self._approve()
        self._ticks(run_agent=agy_quota_stop())
        self.issue.comments.append(review_support.FakeComment(
            id=CONTINUE_ID, body="/orchestrator continue", user=review_support.FakeUser(TRUSTED_LOGIN),
        ))
        self._assert_final_approved(self._approve())

    def test_transient_final_park_retries_final(self):
        self._seeds()
        self._approve()
        self._ticks(run_agent=review_support._agent(timed_out=True))
        # The transient recovery clears the park on a tick of its own, which launches nothing.
        cleared = self._approve()
        self.assertEqual(_launched(cleared), [])
        self.assertFalse(self._documenting())
        self._assert_final_approved(self._approve())

    def _assert_final_round(self, second) -> None:
        """`second` launched the final reviewer as configured, unprimed, and its approval moved on."""
        self.assertEqual(_launched(second), [AGY])
        launch = second[RUN_AGENT].call_args
        self.assertEqual(launch.kwargs["options"].extra_args, FINAL_ARGS)
        # The final reviewer is never told the primary approved: its prompt is the primary's.
        self.assertNotIn("review approved", launch.args[1])
        pinned = self._pinned()
        self.assertEqual(pinned["review_agent"], FINAL_SPEC)
        self.assertEqual(pinned["review_round"], 0)
        self.assertTrue(self._documenting())
        self.assertTrue(self._posted(":white_check_mark: agy review approved."))


class FinalReviewRecoveryTest(unittest.TestCase, _TwoStageTicks):
    def test_unlanded_handoff_finishes_next_tick(self):
        self._seeds()
        with patch.object(final_review_handoff._review_writes, "lands", side_effect=self._refuses_the_handoff):
            first = self._approve()
        self.assertEqual(_launched(first), [CODEX])
        self.assertNotIn(PRIMARY, self._pinned())
        self._assert_approval_waits()
        # The verdict left waiting is only finished: no reviewer is launched.
        finished = self._approve()
        self.assertEqual(_launched(finished), [])
        self.assertIn(PRIMARY, self._pinned())
        self.assertEqual(len(self._posted(NOTICE)), 1)
        self._assert_final_approved(self._approve())
        self.assertEqual(len(self._posted(NOTICE)), 1)

    def test_kept_verdict_hands_nothing(self):
        state = MagicMock()
        with ExitStack() as stack:
            stack.enter_context(patch.object(
                final_review_handoff._handoff._Held, "of_the_approval", return_value=MagicMock(verdict=object()),
            ))
            stack.enter_context(patch.object(final_review_handoff._verdicts, "drops_the_verdict", return_value=False))
            lands = stack.enter_context(patch.object(final_review_handoff._review_writes, "lands"))
            notice = stack.enter_context(patch.object(final_review_handoff, "_posts_the_notice"))
            handed = final_review_handoff.hands_to_final_review(MagicMock(), MagicMock(), state, MagicMock())
        self.assertFalse(handed)
        state.set.assert_not_called()
        lands.assert_not_called()
        notice.assert_not_called()

    def test_notice_failure_still_hands_over_once(self):
        self._seeds()
        self.posts = self.github.pr_comment
        with patch.object(self.github, "pr_comment", side_effect=self._refuses_the_notice):
            self._approve()
        self.assertIn(PRIMARY, self._pinned())
        self._assert_final_approved(self._approve())
        # The notice GitHub refused is never posted again.
        self.assertEqual(self._posted(NOTICE), [])

    def test_last_round_still_gets_its_final_review(self):
        self._seeds(review_round=LAST_ROUND)
        with patch.object(config, "MAX_REVIEW_ROUNDS", ROUND_CAP):
            self._approve()
            final = self._approve()
        self.assertEqual(_launched(final), [AGY])
        self.assertNotEqual(self._pinned().get(PARK_REASON), "review_cap")
        self.assertTrue(self._documenting())

    def _assert_approval_waits(self) -> None:
        """The approved verdict is still waiting, and no handoff notice has been posted."""
        waiting = _verdicts.read_returned_verdict(PinnedState(state_data=self._pinned()))
        self.assertEqual(waiting.verdict, _verdicts.APPROVED)
        self.assertEqual(self._posted(NOTICE), [])

    def _refuses_the_handoff(self, gh, target, state, write):
        """`review_writes.lands`, refusing the handoff alone as a commit that did not land."""
        if write is final_review_handoff.HANDOFF:
            return False
        return REAL_LANDS(gh, target, state, write)

    def _refuses_the_notice(self, pr_number, body):
        """`pr_comment`, refusing the handoff notice alone."""
        if body.startswith(NOTICE):
            raise RuntimeError("GitHub refused the comment")
        return self.posts(pr_number, body)


class FinalReviewToggleTest(unittest.TestCase, _TwoStageTicks):
    def test_turning_final_off_mid_flight(self):
        self._seeds()
        self._approve()
        self.final_spec = ""
        single = self._approve()
        self.assertEqual(_launched(single), [CODEX])
        self.assertTrue(self._documenting())

    def test_off_writes_no_primary_record(self):
        self.final_spec = ""
        self._seeds()
        self._approve()
        self.assertNotIn(PRIMARY, self._pinned())
        self.assertTrue(self._documenting())

    def test_final_back_on_mid_primary_owes_final(self):
        self._seeds()
        self._approve()
        recorded = self._pinned()[PRIMARY]
        self.final_spec = ""
        primary = self._approve(run_agent=MagicMock(side_effect=self._turns_final_back_on))
        # Off at the launch, the primary ran and retired the record; back on by
        # its approval, that approval is the primary's and owes the final one.
        self.assertEqual(_launched(primary), [CODEX])
        self.assertFalse(self._documenting())
        self.assertEqual(self._pinned()[PRIMARY], recorded)
        self.assertEqual(len(self._posted(NOTICE)), 2)
        self.final_spec = FINAL_SPEC
        self._assert_final_approved(self._approve())

    def _turns_final_back_on(self, *_launch, **_options):
        """A primary run during which the final reviewer is configured again; it approves.

        Set inside the tick's own patches of the roles, which restore them as the tick ends.
        """
        for name, role_value in _final_role(FINAL_SPEC):
            setattr(config, name, role_value)
        return _approval()


if __name__ == "__main__":
    unittest.main()
