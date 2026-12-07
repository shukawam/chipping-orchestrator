# Copyright 2026 Geser Dugarov
# SPDX-License-Identifier: Apache-2.0
"""An Antigravity reviewer its account quota stopped parks under reviewer_usage_limit."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from orchestrator import config
from orchestrator.agents import models as _agent_models
from orchestrator.agents.backends import agy as _agy
from orchestrator.github.pinned_state import PinnedState
from orchestrator.workflow.stages.validating import review_records as _review_records
from tests.support import agy_stream as stream
from tests.workflow.agent_failure_values import agy_quota_stop
from tests.workflow.stages.validating import validating_review_test_support as review_support

AGY = "agy"
PARK_REASON = "park_reason"
CONTINUE_ID = 1400
AGY_SPEC = "agy --model gemini-4-neon-high"
AGY_ARGS = ("--model", "gemini-4-neon-high")
TRUSTED_LOGIN = "geserdugarov"
USAGE_LIMIT = "reviewer_usage_limit"
RUN_AGENT = review_support.RUN_AGENT
ISSUE = review_support.FRESH_REVIEW_ISSUE


class _AgyReviewTicks(review_support.FreshReviewFixtureMixin):
    def _ticks(self, github, issue, **run_options):
        run_options.setdefault(RUN_AGENT, agy_quota_stop())
        with (
            patch.object(config, "REVIEW_AGENT", AGY),
            patch.object(config, "REVIEW_AGENT_SPEC", AGY_SPEC),
            patch.object(config, "REVIEW_AGENT_ARGS", AGY_ARGS),
            patch.object(config, "ALLOWED_ISSUE_AUTHORS", (TRUSTED_LOGIN,)),
        ):
            return self._run_validating(github, issue, **run_options)


class AgyReviewerQuotaTest(unittest.TestCase, _AgyReviewTicks):
    def test_quota_parks_until_a_trusted_continue(self) -> None:
        github, issue = self._seeded()
        self._ticks(github, issue)[RUN_AGENT].assert_called_once()
        pinned = github.pinned_data(ISSUE)
        self.assertEqual((pinned["awaiting_human"], pinned[PARK_REASON]), (True, USAGE_LIMIT))
        self._assert_notice(github.posted_comments[-1][1])
        verdicts = [event for event in github.recorded_events if event["event"] == "review_verdict"]
        self.assertEqual(verdicts, [])
        # The next poll does not launch again.
        self._ticks(github, issue)[RUN_AGENT].assert_not_called()
        self.assertEqual(github.pinned_data(ISSUE)[PARK_REASON], USAGE_LIMIT)
        # A trusted continue launches one fresh agy reviewer.
        issue.comments.append(review_support.FakeComment(
            id=CONTINUE_ID, body="/orchestrator continue", user=review_support.FakeUser(TRUSTED_LOGIN),
        ))
        bought = self._ticks(github, issue)[RUN_AGENT]
        bought.assert_called_once()
        self.assertEqual(bought.call_args.args[0], AGY)

    def test_timeout_beside_quota_parks_as_timeout(self) -> None:
        github, issue = self._seeded()
        self._ticks(github, issue, run_agent=agy_quota_stop(timed_out=True))
        self.assertEqual(github.pinned_data(ISSUE)[PARK_REASON], "reviewer_timeout")

    def test_other_agy_failure_stays_reviewer_failed(self) -> None:
        failed = _agy.agy_result(_agent_models.AgentRunOptions(), _agent_models.SubprocessResult(
            stream.terminal(stream.FAILURE, response=None, error="internal error"),
            "error: internal error", 1, False, False,
        ))
        github, issue = self._seeded()
        self._ticks(github, issue, run_agent=failed)
        self.assertEqual(github.pinned_data(ISSUE)[PARK_REASON], "reviewer_failed")

    def _assert_notice(self, notice: str) -> None:
        for said in (
            "reviewer (agy)",
            "Antigravity account quota",
            f"The quota resets in {stream.QUOTA_RESET}",
            "trusted `/orchestrator continue` retries the reviewer",
        ):
            self.assertIn(said, notice)
        self.assertNotIn("Codex", notice)


class ReviewerBackendTest(unittest.TestCase):
    def test_backend_of_the_recorded_spec(self) -> None:
        for recorded, expected in ((AGY_SPEC, AGY), ("AGY", AGY), ("codex", "codex")):
            with self.subTest(recorded=recorded):
                state = PinnedState(state_data={"review_agent": recorded})
                self.assertEqual(_review_records.reviewer_backend(state), expected)

    def test_unreadable_record_falls_back_to_config(self) -> None:
        for recorded in (None, "", "gemini --x", 42, "   "):
            with self.subTest(recorded=recorded):
                state = PinnedState(state_data={"review_agent": recorded})
                self.assertEqual(_review_records.reviewer_backend(state), config.REVIEW_AGENT)


if __name__ == "__main__":
    unittest.main()
