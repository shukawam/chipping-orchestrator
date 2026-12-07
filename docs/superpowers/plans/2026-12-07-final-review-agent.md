# v0.15.0 への載せ替えと `FINAL_REVIEW_AGENT` 実装計画

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 独自の 8 本を v0.15.0 に載せ替え、`agy` のレビュー役の利用上限を見分ける修正を加えて `v0.15.0-local.1` を出す。その上に `FINAL_REVIEW_AGENT`（一次が承認した同じ対象を最終のレビュー役がもう一度見る）を足して `v0.15.0-local.2` を出す。

**Architecture:** 承認後の工程に入る入口は `unverified_approvals.approves` の 1 か所だけである。ここで、一次の承認を受けた対象を状態コメント（`review_primary_approved_subject`）に記録し、その判定を片付ける guarded commit を 1 回行い、承認後の工程の代わりにする。次の巡回でレビューの回を起動するとき、記録した対象が今の対象と完全に同じなら最終のレビュー役を、違えば一次を起動する。一次か最終かを判定に持たせない。承認を受けたときに、記録と判定の対象を比べて決めるので、途中で落ちて再開する経路でも同じ答えになる。

**Tech Stack:** Python 3.12、Poetry 2.5.1、pytest、ruff、wemake-python-styleguide（flake8 `--select=WPS`）、gh CLI

**Spec:** `docs/superpowers/specs/2026-12-07-final-review-agent-design.md`（実装する人は計画と一緒に読むこと）

## Global Constraints

- 作業場所は worktree `/Users/shukawam/src/chipping-orchestrator-0.15`、ブランチ `local-extensions-0.15`。メインの checkout（`/Users/shukawam/src/chipping-orchestrator`、ブランチ `local-extensions`）と、タグ `v0.14.0-local.3` には触れない（戻すときのため）。
- Poetry のコマンドは、どれも `env -u VIRTUAL_ENV -u CONDA_PREFIX /Users/shukawam/.local/bin/poetry ...` で実行する。最初に一度 `poetry sync` を実行する。
- CI と同じ確認（以下、まとめて「**全体の確認**」と呼ぶ）:
  - `poetry run ruff check orchestrator tests fuzz .github/scripts`
  - `poetry run flake8 orchestrator tests fuzz .github/scripts --select=WPS`
  - `poetry run python -m pytest tests -q`
- **この Mac で、本家の v0.15.0 のままでも落ちる既知のテスト**（2026-12-07 に確かめた。macOS で通らないもの）があり、全体の確認の pytest では、これらだけが落ちていればよい：
  - `tests/apps/test_run_sh.py`（16 件）
  - `tests/scheduler/test_writer_claims.py`（4 件）
  - `tests/git/publication/test_rewrite.py::SquashRewriteRealGitTest::test_never_executes_planted_fsmonitor`
  - `tests/git/verification/test_probe_config.py::CommittedPathFlagOverrideTest::test_an_undecodable_path_is_reported`
  - `tests/git/measurement/test_fingerprint.py::ContributionCoverageTest::test_a_name_git_would_quote_is_taken_raw` の、名前を UTF-8 で読めないファイルの subtest
  
  これ以外が 1 件でも落ちたら失敗として扱う。
- 依存を増やさない。
- 新しいファイルは、既存の独自ファイルと同じ 2 行のヘッダーで始める：`# Copyright 2026 Geser Dugarov` と `# SPDX-License-Identifier: Apache-2.0`。
- 状態コメントへの書き込みは guarded commit だけで行う（`review_writes.lands` や、既存の `ReportCommit` の書き手）。状態全体を書き込む処理は足さない（C-01）。
- `FINAL_REVIEW_AGENT` が空で、かつレビュー役が `agy` でないときは、振る舞いを変えない。既存のテストは書き換えずに通す。例外は Task 2（`agy` のレビュー役が利用上限に達したとき）だけ。
- コミットメッセージは Conventional Commits にし、末尾に `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` を付ける。
- push してよいのは Task 3 と Task 8 の手順の中だけ。push 先はフォーク（`origin` = `shukawam/chipping-orchestrator`）だけで、`upstream`（chippingway）には push しない。
- `agent` ユーザーでの操作（`.env` の書き換え、`uv tool install`、`launchctl`）はユーザーが行う。計画は、そのコマンドを渡すところまで。
- 仕様が決めた名前：
  - 設定：`FINAL_REVIEW_AGENT`（`_SPEC`、`_ARGS` も）
  - park の理由：`reviewer_usage_limit`
  - タグ：`v0.15.0-local.1`、`v0.15.0-local.2`
  - 運用の値（仕様 6.1）：`FINAL_REVIEW_AGENT=agy --model gemini-4-neon-high`、`AGY_BIN=/Users/agent/.local/bin/agy`、`MAX_REVIEW_ROUNDS=5`

## Review Focus

1. **運用者が途中で `FINAL_REVIEW_AGENT` を入れたり外したりする。** 外したあとは、一次承認の記録が残っていても通常の 1 段に戻る（最終を待ち続けない）。入れたあとは、承認を受けるその時点の設定で判断する。テストは Task 7 の `test_turning_final_off_mid_flight` と、Task 5 の `test_owes_final_review_reads_config_when_asked`。
2. **一次承認の記録が手で壊されている、または形が違う**（`null`、文字列、要素の欠け、`pr` が `true`）。この場合は一次から始め、最終を飛ばさない。テストは Task 5 の `test_unreadable_record_launches_primary`。
3. **一次が最後の回（`review_round == MAX_REVIEW_ROUNDS - 1`）で承認する。** 最終のレビューは回数の上限で止まらずに起動する。テストは Task 7 の `test_last_round_still_gets_its_final_review`。
4. **最終へ回すことを知らせる PR コメントの投稿に失敗する。** 引き継ぎの記録は残り、次の巡回で最終が 1 回だけ起動する。テストは Task 7 の `test_notice_failure_still_hands_over_once`。
5. **状態コメントの容量。** 予約には、一次承認の記録と、2 つの指定のうち長いほうを含める。こうして、記録を足しても容量切れで書けなくならないようにする。テストは Task 5 の `test_reservation_covers_the_primary_record_and_longest_spec`。

---

## 段階 1：`v0.15.0-local.1`

### Task 1: 独自の 8 本を v0.15.0 に載せ替える

**Files:**
- 新しいコードは書かない。`cherry-pick` で 8 本を載せ、ぶつかったところを解く。

**Interfaces:**
- Consumes: タグ `v0.15.0`（`987be97a`）と、旧ブランチ `local-extensions` の 8 本。
- Produces: ブランチ `local-extensions-0.15` の、設計の文書と計画のコミットの上に 8 本が載った状態。以降のすべてのタスクはこの上で行う。

**2026-12-07 に使い捨ての worktree で試した結果：**
- ぶつかったのは 2 か所だけで、ほかの 6 本はそのまま載った。
  - `95a5c7bf` → `orchestrator/workflow/engine/community.py`：`_sweep_community_contribution_prs` の docstring を本家の文言のまま残し、その末尾に段落 `` `COMMUNITY_PR_SWEEP=off` turns the whole sweep off. `` を足す。ガードは `if not allowed or not config.COMMUNITY_PR_SWEEP:` にする。
  - `44023b60` → `tests/support/github/issues.py`：本家の `move_workflow_label` と、独自の `link_child_issue` を両方残す（順番は本家のメソッドが先）。
- 試しの全テストの結果：10,068 件が通り、24 件が落ちた。
  - 23 件は、Global Constraints に書いた、この Mac での既知の失敗。
  - 残る 1 件は `tests/workflow/stages/decomposition/test_child_links.py::SplitOrphanLinkTest::test_adopted_orphan_is_linked_when_enabled`。v0.15.0 で消えた `PinnedState.data` を読んでいるためで、`.state_data` に直すと通る（Step 4 の前に直す）。
  - 独自の 8 本の差分で、`.data` を使っているのはこの 1 か所だけ。

- [ ] **Step 1: 依存を入れる**

Run: `cd /Users/shukawam/src/chipping-orchestrator-0.15 && env -u VIRTUAL_ENV -u CONDA_PREFIX /Users/shukawam/.local/bin/poetry sync`
Expected: 終了コード 0

- [ ] **Step 2: 8 本を古い順に cherry-pick する**

Run: `git cherry-pick b091109a ee1fc4db 47f3214e 95a5c7bf 44023b60 9deb942d aa365315 d9d45570`
Expected: `95a5c7bf` と `44023b60` で止まる。それぞれ上の解き方で直し、`git add <file>` してから `git cherry-pick --continue` する。

- [ ] **Step 3: 解き残しが無いことを確かめる**

Run: `git log --oneline v0.15.0..HEAD | wc -l && grep -rn '^<<<<<<<\|^>>>>>>>' orchestrator tests docs | head`
Expected: コミットは 10 本（設計の文書、計画、8 本）。衝突の印は 0 件。

- [ ] **Step 3b: 子 Issue のリンクのテストを v0.15.0 に合わせる**

`tests/workflow/stages/decomposition/test_child_links.py:29` の `_support.record(None, split_attempt=_ATTEMPT).data` を `.state_data` に直す。

```bash
git add tests/workflow/stages/decomposition/test_child_links.py
git commit -m "test: read PinnedState.state_data in the child-link test"
```

- [ ] **Step 4: 独自の拡張のテストを流す**

Run: `env -u VIRTUAL_ENV -u CONDA_PREFIX /Users/shukawam/.local/bin/poetry run pytest -q tests/config/test_fork_switches.py tests/github/test_draft_pull_requests.py tests/github/test_sub_issue_links.py tests/runtime/test_stderr_level.py tests/workflow/engine/test_community_switch.py tests/workflow/engine/test_opt_in.py tests/workflow/engine/test_opt_in_logging.py tests/workflow/engine/test_opt_in_partition.py tests/workflow/engine/test_pickup.py tests/workflow/stages/decomposition/test_child_links.py`
Expected: 全件 PASS（`PICKUP_LABEL` の効き目はアンチゴールなので、ここで必ず確かめる）

- [ ] **Step 5: 全体の確認**

Run: Global Constraints の「全体の確認」の 3 つ。
Expected: ruff と flake8 は終了コード 0。pytest で落ちるのは、Global Constraints に書いた既知のものだけ。それ以外が落ちたら、載せ替えた 8 本には手を入れない（amend しない）。`fix: adapt <拡張の名前> to v0.15.0` という別のコミットで直してから、もう一度流す。

---

### Task 2: `agy` のレビュー役が利用上限に達したら `reviewer_usage_limit` で止める（仕様 5.4）

**Files:**
- Modify: `orchestrator/workflow/stages/validating/review_records.py`（`reviewer_backend` を足す）
- Modify: `orchestrator/workflow/stages/validating/reviewer.py`
  - `_dispatch_reviewer_result`
  - モジュールの docstring のうち、Codex の利用上限を述べた段落（「So does a Codex reviewer its account's usage limit stopped…」）
- Modify: `docs/workflow/roles.md:179`、`docs/state-machine/delivery-stages.md:5396`、`docs/state-machine/delivery-stages.md:5681`（`reviewer_usage_limit` を「Codex だけ」と書いている箇所に、Antigravity のレビュー役も同じく止まることを足す）
- Test: Create `tests/workflow/stages/validating/test_review_agy_quota.py`

**Interfaces:**
- Consumes: `AgentResult.terminal_failure.quota_exhausted` / `.quota_reset`（`agents/agy_failures.py` が埋める）、`agent_diagnostics._format_quota_diagnostics(agent_result) -> str`
- Produces: `review_records.reviewer_backend(state: PinnedState) -> str`
  - `review_agent` に記録された指定の最初の語を小文字にしたもの。
  - それが `codex` / `claude` / `agy` でない、または記録が無い・文字列でないときは `config.REVIEW_AGENT`。
  - Task 6・7 で使う。

- [ ] **Step 1: 失敗するテストを書く**

```python
from orchestrator.agents import models as _agent_models
from orchestrator.agents.backends import agy as _agy
from orchestrator.github.pinned_state import PinnedState
from orchestrator.workflow.stages.validating import review_records as _review_records
from tests.support import agy_stream as stream
from tests.workflow.agent_failure_values import agy_quota_stop
from tests.workflow.stages.validating import validating_review_test_support as review_support

AGY_SPEC = "agy --model gemini-4-neon-high"
AGY_ARGS = ("--model", "gemini-4-neon-high")
TRUSTED_LOGIN = "geserdugarov"
USAGE_LIMIT = "reviewer_usage_limit"
ISSUE = review_support.FRESH_REVIEW_ISSUE

class _AgyReviewTicks(review_support.FreshReviewFixtureMixin):
    def _ticks(self, github, issue, **run_options):
        run_options.setdefault(review_support.RUN_AGENT, agy_quota_stop())
        with (
            patch.object(config, "REVIEW_AGENT", "agy"),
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
        self.assertEqual((pinned["awaiting_human"], pinned["park_reason"]), (True, USAGE_LIMIT))
        notice = github.posted_comments[-1][1]
        for said in ("reviewer (agy)", "Antigravity account quota",
                     f"The quota resets in {stream.QUOTA_RESET}",
                     "trusted `/orchestrator continue` retries the reviewer"):
            self.assertIn(said, notice)
        self.assertNotIn("Codex", notice)
        self.assertEqual([e for e in github.recorded_events if e["event"] == "review_verdict"], [])
        # 次の巡回では起動しない
        self._ticks(github, issue)[RUN_AGENT].assert_not_called()
        self.assertEqual(github.pinned_data(ISSUE)["park_reason"], USAGE_LIMIT)
        # 信頼できる continue で、新しい agy のレビュー役が 1 回だけ起動する
        issue.comments.append(review_support.FakeComment(
            id=1400, body="/orchestrator continue", user=review_support.FakeUser(TRUSTED_LOGIN)))
        bought = self._ticks(github, issue)[RUN_AGENT]
        bought.assert_called_once()
        self.assertEqual(bought.call_args.args[0], "agy")

    def test_timeout_beside_quota_parks_as_timeout(self) -> None:
        github, issue = self._seeded()
        self._ticks(github, issue, run_agent=agy_quota_stop(timed_out=True))
        self.assertEqual(github.pinned_data(ISSUE)["park_reason"], "reviewer_timeout")

    def test_other_agy_failure_stays_reviewer_failed(self) -> None:
        failed = _agy.agy_result(_agent_models.AgentRunOptions(), _agent_models.SubprocessResult(
            stream.terminal(stream.FAILURE, response=None, error="internal error"),
            "error: internal error", 1, False, False,
        ))
        github, issue = self._seeded()
        self._ticks(github, issue, run_agent=failed)
        self.assertEqual(github.pinned_data(ISSUE)["park_reason"], "reviewer_failed")

class ReviewerBackendTest(unittest.TestCase):
    def test_backend_of_the_recorded_spec(self) -> None:
        cases = (("agy --model x", "agy"), ("AGY", "agy"), ("codex", "codex"))
        for recorded, expected in cases:
            with self.subTest(recorded=recorded):
                state = PinnedState(state_data={"review_agent": recorded})
                self.assertEqual(_review_records.reviewer_backend(state), expected)

    def test_unreadable_record_falls_back_to_config(self) -> None:
        for recorded in (None, "", "gemini --x", 42, "   "):
            with self.subTest(recorded=recorded):
                state = PinnedState(state_data={"review_agent": recorded})
                self.assertEqual(_review_records.reviewer_backend(state), config.REVIEW_AGENT)
```

- [ ] **Step 2: 失敗することを確かめる**

Run: `poetry run pytest tests/workflow/stages/validating/test_review_agy_quota.py -q`
Expected: FAIL
- `reviewer_backend` が無いので AttributeError になる。
- `test_quota_parks_until_a_trusted_continue` は、`park_reason` が `reviewer_failed` になって落ちる。

- [ ] **Step 3: 実装する**

- `review_records.reviewer_backend(state)` を、上の Interfaces のとおりに足す。
- `reviewer.py` で、使用上限による停止の判定と park を 1 つにまとめる。`_dispatch_reviewer_result` が wemake の複雑さの上限を超えないようにするため。
  - `_usage_stop_notice(review: AgentResult, state: PinnedState) -> str | None`：止まったときのコメントの本文を返す。止まっていなければ None。
    - Codex の利用上限なら、今の文言をそのまま返す（1 文字も変えない）。
    - `review.terminal_failure` が `quota_exhausted` なら、次の文言を返す：

      ```
      f"{config.HITL_MENTIONS} reviewer ({backend}) stopped on its exhausted Antigravity account quota, so this round produced no review. Once the quota resets, a trusted `/orchestrator continue` retries the reviewer; no later poll or other reply does, and the pull request, worktree, and review round stay as they are.{_agent_diagnostics._format_quota_diagnostics(review)}"
      ```

      `backend` は `_review_records.reviewer_backend(state)` で求める。
  - `_parks_on_a_usage_stop(gh, issue, state, reviewer_run, notice: str) -> None`：今の Codex のブロックが `parks_the_return` に渡している park を、`notice` を使って行う（理由は `_state._REASON_REVIEWER_USAGE_LIMIT`）。
  - 呼ぶ位置は、タイムアウトを判定したあと、判定（VERDICT）を読む前。今の Codex のブロックと同じ位置。
  - `agy` が利用上限で止まったときは `log.warning` を 1 行出す。`issue`、`quota_reset`、`exit_code` を含める。

- [ ] **Step 4: 通ることを確かめる**

Run: `poetry run pytest tests/workflow/stages/validating/test_review_agy_quota.py tests/workflow/stages/validating/test_review_usage_limit.py tests/workflow/stages/validating/test_review.py -q`
Expected: 全件 PASS（Codex のテストは書き換えずに通す）

- [ ] **Step 5: 文書を直し、全体の確認をしてからコミットする**

```bash
git add orchestrator/workflow/stages/validating/review_records.py orchestrator/workflow/stages/validating/reviewer.py tests/workflow/stages/validating/test_review_agy_quota.py docs/workflow/roles.md docs/state-machine/delivery-stages.md
git commit -m "fix: park an Antigravity reviewer stopped on its account quota under reviewer_usage_limit"
```

---

### Task 3: 移行の確認、タグ `v0.15.0-local.1`、配備の手順を渡す

**Files:** なし（読み取りの確認と、タグ、push）

**Interfaces:**
- Consumes: Task 1・2 のコミット
- Produces: フォークのタグ `v0.15.0-local.1`

- [ ] **Step 1: 進行中の作業が無いことを確かめる**

`REPOS` の 4 つそれぞれで、`docs/configuration/operations.md` の「Take an inventory」にある `gh api` の 3 つの一覧を実行する。対象は `sense-trust/tech-sis-professional`、`sense-trust/tech-sis-ledger`、`sense-trust/tech-sis-kjnetwork`、`sense-trust/tech-sis-avm`。

Expected: 次の 4 つが、どれも 0 件であること。
- 開いている Issue のうち、`workflow:` で始まるラベルが付いているもの
- 開いている Issue のうち、ラベルが `ready` や `fixing` など古い裸の段階名だけのもの
- 開いている Issue に付いている `<!--orchestrator-state` のコメント
- 開いている PR のうち、`orchestrator/` のブランチから出ているもの

1 件でもあれば、配備を止めてユーザーに知らせる。

分析用の PostgreSQL は使っていない（ユーザーが確認済み）。リリースノートにあるスキーマの更新と集計ビュー（rollup）の作り直しは行わない。

- [ ] **Step 2: ホスト側の記録の確認をユーザーに頼む**

`WORKTREES_DIR` は `agent` の持ち物で、こちらからは読めない。そこで、次のコマンドを `agent` で実行してもらい、結果をもらう。

```sh
ls -la "$WORKTREES_DIR" "$WORKTREES_DIR/.issue-writer-claims"
grep -L -x '{}' "$WORKTREES_DIR"/.issue-writer-claims/*.quota-retirement
```

Expected: 2 つ目のコマンドが何も出さないこと（決着していない quota retirement の記録が無い）。

- [ ] **Step 3: タグを切って push する**

```bash
git tag -a v0.15.0-local.1 -m "v0.15.0 + local extensions + agy reviewer quota park"
git push origin local-extensions-0.15 v0.15.0-local.1
git ls-remote origin refs/tags/v0.15.0-local.1
```
Expected: `ls-remote` がタグを 1 行出す。

- [ ] **Step 4: 配備の手順をユーザーに渡す（仕様 5.3）**

`agent` で順に実行してもらう：

```sh
uv tool install --force 'chipping-orchestrator @ git+https://github.com/shukawam/chipping-orchestrator@v0.15.0-local.1'
chipping-orchestrator check
sudo launchctl kickstart -k system/local.agent-orchestrator
```

再起動したあと、こちらで `/Users/agent/Library/Logs/agent-orchestrator/orchestrator.log` と `err.log` を読み、次を確かめる。
- 巡回が回っていること
- `agent-ready` の付いていない Issue を拾っていないこと
- 古い状態コメントについての警告がどれくらい出ているか

続けてユーザーに頼むこと：
1. 小さな Issue を 1 件、Codex のレビューのまま `in_review` まで通す。
2. Neon を一度試す。`.env` を `REVIEW_AGENT=agy --model gemini-4-neon-high` と `AGY_BIN=/Users/agent/.local/bin/agy` にして再起動し、Issue を 1 件通す。終わったら元に戻して、もう一度再起動する。

戻すとき（進行中の作業が無い間に限る）は、`v0.14.0-local.3` を同じコマンドで入れ直す。

段階 2 の実装（Task 4 以降）は、この確認を待たずに進めてよい。ただし Task 8 の配備は、ユーザーが段階 1 を確かめ終えてから行う。

---

## 段階 2：`v0.15.0-local.2`

### Task 4: `FINAL_REVIEW_AGENT` の設定と `check`

**Files:**
- Modify: `orchestrator/config/environment.py`（`_SettingsResolver._agents`、`_optional_agent` を足す）
- Modify: `orchestrator/config/__init__.py`（`__all__` に 3 つ足し、`REVIEW_AGENT_*` の下に定数を 3 つ足す。説明のコメントも付ける）
- Modify: `orchestrator/service/settings_report.py`（`_ROLES` に足す。空の役割は確かめない）
- Modify: `docs/configuration.md`
  - 「Agent roles」の `REVIEW_AGENT` の次の項目に足す。
  - `check` の説明（「each agent binary a role runs …」の行）に `FINAL_REVIEW_AGENT` を足す。
- Modify: `orchestrator/service/.env.example.advanced`（`PICKUP_LABEL` などの独自設定の並びに、コメントアウトした例を足す）
- Test: `tests/config/test_fork_switches.py`、`tests/service/test_check_problems.py`

**Interfaces:**
- Produces:
  - `config.FINAL_REVIEW_AGENT: str`：空なら無効。それ以外は backend 名。
  - `config.FINAL_REVIEW_AGENT_SPEC: str`：無効なら `""`。それ以外は、設定に書かれた文字列のまま。
  - `config.FINAL_REVIEW_AGENT_ARGS: tuple[str, ...]`
- 空白だけの値も、無効として扱う。
- 空でない値は、`parse_agent_spec("FINAL_REVIEW_AGENT", ...)` で他の役割と同じように解析する。

- [ ] **Step 1: 失敗するテストを書く**

```python
# tests/config/test_fork_switches.py
class FinalReviewAgentConfigTest(unittest.TestCase):
    def _role(self, config) -> tuple:
        return (config.FINAL_REVIEW_AGENT, config.FINAL_REVIEW_AGENT_SPEC, config.FINAL_REVIEW_AGENT_ARGS)

    def test_default_is_off(self) -> None:
        self.assertEqual(self._role(_reload.load_config()), ("", "", ()))

    def test_blank_is_off(self) -> None:
        self.assertEqual(self._role(_reload.load_config({"FINAL_REVIEW_AGENT": "   "})), ("", "", ()))

    def test_spec_parses_like_the_other_roles(self) -> None:
        config = _reload.load_config({"FINAL_REVIEW_AGENT": "agy --model gemini-4-neon-high"})
        self.assertEqual(self._role(config), (
            "agy", "agy --model gemini-4-neon-high", ("--model", "gemini-4-neon-high"),
        ))

    def test_unknown_backend_is_rejected(self) -> None:
        message = _reload.config_error_message({"FINAL_REVIEW_AGENT": "gemini --model x"})
        self.assertIn("FINAL_REVIEW_AGENT='gemini --model x' first token 'gemini' is invalid", message)

# tests/service/test_check_problems.py の AgentProblemsTest
    def test_final_reviewer_binary_is_checked(self) -> None:
        elsewhere = self.root / "elsewhere"
        install_agents(elsewhere, "codex-cli")
        missing_agy = elsewhere / "agy-cli"
        self.settings.update({
            "DEV_AGENT": CODEX, "REVIEW_AGENT": CODEX, "DECOMPOSE_AGENT": CODEX,
            "CODEX_BIN": str(elsewhere / "codex-cli"),
            "FINAL_REVIEW_AGENT": "agy --model gemini-4-neon-high",
            "AGY_BIN": str(missing_agy),
        })
        self.set_path()
        self.assert_refused(
            self.run_check(_support.LOCAL),
            f"FINAL_REVIEW_AGENT: AGY_BIN {str(missing_agy)!r} is not an executable on the service's PATH",
        )

    def test_unset_final_reviewer_is_not_checked(self) -> None:
        elsewhere = self.root / "elsewhere"
        install_agents(elsewhere, "codex-cli")
        self.settings.update({
            "DEV_AGENT": CODEX, "REVIEW_AGENT": CODEX, "DECOMPOSE_AGENT": CODEX,
            "CODEX_BIN": str(elsewhere / "codex-cli"),
        })
        self.set_path()
        checked = self.run_check(_support.LOCAL)
        self.assertEqual((checked.returncode, checked.stderr), (0, ""))
```

- [ ] **Step 2: 失敗することを確かめる**

Run: `poetry run pytest tests/config/test_fork_switches.py tests/service/test_check_problems.py -q`
Expected: FAIL
- `config.FINAL_REVIEW_AGENT` が無いので AttributeError になる。
- `check` のテストでは、何も報告されない。

- [ ] **Step 3: 実装する**

- `_optional_agent(self, setting_name: str) -> dict[str, Any]`：空白だけ、または未設定なら `{f"{name}_SPEC": "", name: "", f"{name}_ARGS": ()}` を返す。それ以外は `_one_agent` と同じ結果を返す。
- `_agents` から `resolved.update(self._optional_agent("FINAL_REVIEW_AGENT"))` を呼ぶ。
- `settings_report._agent_problems` は、`getattr(config, role)` が空の役割を飛ばす。
- 文書の項目の文言：
  - `FINAL_REVIEW_AGENT` — default empty (off)。
  - 一次のレビュー役（`REVIEW_AGENT`）が承認した同じ head・要件・報告を、もう一度レビューする役。両方が承認したときだけ承認後の工程へ進む。
  - 最終の役が修正を求めたら、修正の push のあと、一次からやり直す。
  - 時間の上限は `REVIEW_TIMEOUT`。
  - フォークの独自の設定であること。
  - 英語で、既存の項目と同じ調子で書く。
- 対話で設定を作る `init` / `configure`（`service/configure.py`、`service/agent_questions.py`、`service/commands.py`）には足さない。

- [ ] **Step 4: 通ることを確かめる**

Run: `poetry run pytest tests/config tests/service tests/repository/test_env_templates.py -q`
Expected: 全件 PASS

- [ ] **Step 5: 全体の確認をしてコミットする**

```bash
git add orchestrator/config/environment.py orchestrator/config/__init__.py orchestrator/service/settings_report.py orchestrator/service/.env.example.advanced docs/configuration.md tests/config/test_fork_switches.py tests/service/test_check_problems.py
git commit -m "feat: add FINAL_REVIEW_AGENT setting and check its binary"
```

---

### Task 5: 起動するレビュー役を対象で選び、実際の指定を記録し、容量を予約する

**Files:**
- Create: `orchestrator/workflow/stages/validating/final_review.py`
- Modify: `orchestrator/workflow/stages/validating/review_records.py`（`_records_the_launch`、`reserves_the_round`）
- Modify: `orchestrator/workflow/stages/validating/review_writes.py`（`lands_the_launch` の引数、`_LAUNCH.decided_on`）
- Modify: `orchestrator/workflow/stages/validating/reviewer.py`（`_run_reviewer_round`、`_writes_the_launch`）
- Test: Create `tests/workflow/stages/validating/test_final_review_choice.py`

**Interfaces:**
- Consumes: `config.FINAL_REVIEW_AGENT*`（Task 4）、`review_subjects.ReviewSubject.recorded()`
- Produces（`final_review.py`）：

```python
PRIMARY_APPROVED_SUBJECT = "review_primary_approved_subject"

@dataclass(frozen=True)
class Reviewer:
    spec: str
    backend: str
    args: tuple[str, ...]
    final: bool

def reviewer_for(comment: Mapping[str, Any], subject: ReviewSubject) -> Reviewer: ...
def owes_final_review(comment: Mapping[str, Any], subject: ReviewSubject) -> bool: ...
def widest_reviewer_spec() -> str: ...
```

- `final_review.py` は `config` と `engine.review_subjects` 以外の validating のモジュールを import しない（`review_records` と `review_writes` がこれを import するため、循環させない）。
- 「一次承認の記録が `subject` と同じ」は、`json.dumps(recorded, sort_keys=True) == json.dumps(subject.recorded(), sort_keys=True)` で判定する。
  - Python の `==` は使わない。`==` だと `True` と `1`、`1.0` と `1` が同じになる。
  - 記録が無い、または dict でないときは「同じでない」とする。
- `reviewer_for`：`config.FINAL_REVIEW_AGENT_SPEC` が空でなく、かつ記録が同じなら、`Reviewer(FINAL_REVIEW_AGENT_SPEC, FINAL_REVIEW_AGENT, FINAL_REVIEW_AGENT_ARGS, True)`。それ以外は `REVIEW_AGENT_*` で `final=False`。
- `owes_final_review`：`config.FINAL_REVIEW_AGENT_SPEC` が空でなく、かつ記録が同じでないとき True。設定は呼ばれた時点のものを読む。
- `widest_reviewer_spec`：`REVIEW_AGENT_SPEC` と `FINAL_REVIEW_AGENT_SPEC` のうち、UTF-8 で長いほう。
- `review_records._records_the_launch(state, subject, reviewer_spec: str | None = None)`：None なら `config.REVIEW_AGENT_SPEC`。既存のテストは 2 引数で呼んでいるので、既定値を残す。
- `review_records.reserves_the_round(state)`：`_records_the_launch(state, widest, final_review.widest_reviewer_spec())` にし、`state.set(final_review.PRIMARY_APPROVED_SUBJECT, widest.recorded())` を足す。
- `review_writes.lands_the_launch(gh, issue, state, handover, reviewer_spec: str)`。`_LAUNCH` の `decided_on` に `final_review.PRIMARY_APPROVED_SUBJECT` を足す。
- `reviewer._run_reviewer_round`：
  - `handover.lays_over(state, read)` のすぐあとで `reviewer = _final_review.reviewer_for(handover.resolved_over, handover.subject)` を求める。
  - これを `_writes_the_launch` に渡し、`_launches` には `backend=reviewer.backend`、`agent_spec=reviewer.spec`、`extra_args=reviewer.args` を渡す。
  - `log.info("issue=#%d launches its %s reviewer (%s) for round %d", ..., "final" if reviewer.final else "primary", reviewer.backend, round_n)` を出す。

- [ ] **Step 1: 失敗するテストを書く**

```python
from orchestrator.github.pull_request_reports import ReportLocation
from orchestrator.workflow.engine.review_subjects import ReviewReport, ReviewSubject

HEAD, REQS, DIGEST = "a" * 40, "b" * 64, "c" * 64
SUBJECT = ReviewSubject(pr_number=11, commit=HEAD, requirements_revision=REQS, report=ReviewReport(
    text="", report_revision=1, content_revision=DIGEST, source_sha=HEAD,
    requirements_revision=REQS, location=ReportLocation(pr_number=11)))
FINAL_SPEC = "agy --model gemini-4-neon-high"

class _Roles:
    def roles(self, final_spec=FINAL_SPEC):
        final = ("agy", ("--model", "gemini-4-neon-high")) if final_spec else ("", ())
        return ExitStack() ... patch REVIEW_AGENT/"codex", REVIEW_AGENT_SPEC/"codex", REVIEW_AGENT_ARGS/(),
                               FINAL_REVIEW_AGENT/final[0], FINAL_REVIEW_AGENT_SPEC/final_spec, FINAL_REVIEW_AGENT_ARGS/final[1]

class ReviewerChoiceTest(unittest.TestCase, _Roles):
    def test_off_launches_primary_even_over_a_matching_record(self):
        with self.roles(final_spec=""):
            chosen = final_review.reviewer_for({PRIMARY: SUBJECT.recorded()}, SUBJECT)
        self.assertEqual(chosen, final_review.Reviewer("codex", "codex", (), False))

    def test_matching_record_launches_final(self):
        with self.roles():
            chosen = final_review.reviewer_for({PRIMARY: SUBJECT.recorded()}, SUBJECT)
        self.assertEqual(chosen, final_review.Reviewer(FINAL_SPEC, "agy", ("--model", "gemini-4-neon-high"), True))

    def test_any_member_moved_launches_primary(self):
        for member, other in (("pr", 12), ("sha", "d" * 40), ("requirements", "e" * 64),
                              ("report_revision", 2), ("report_content", "f" * 64)):
            with self.subTest(member=member), self.roles():
                record = {**SUBJECT.recorded(), member: other}
                self.assertFalse(final_review.reviewer_for({PRIMARY: record}, SUBJECT).final)

    def test_unreadable_record_launches_primary(self):
        for record in (None, "garbage", {}, {**SUBJECT.recorded(), "pr": True}, {**SUBJECT.recorded(), "pr": 11.0}):
            with self.subTest(record=record), self.roles():
                self.assertFalse(final_review.reviewer_for({PRIMARY: record}, SUBJECT).final)

    def test_owes_final_review_reads_config_when_asked(self):
        with self.roles():
            self.assertTrue(final_review.owes_final_review({}, SUBJECT))
            self.assertFalse(final_review.owes_final_review({PRIMARY: SUBJECT.recorded()}, SUBJECT))
        with self.roles(final_spec=""):
            self.assertFalse(final_review.owes_final_review({}, SUBJECT))

class LaunchRecordTest(unittest.TestCase, _Roles):
    def test_launch_records_the_spec_it_ran(self):
        state = PinnedState(state_data={})
        _review_records._records_the_launch(state, SUBJECT, FINAL_SPEC)
        self.assertEqual(state.get("review_agent"), FINAL_SPEC)

    def test_launch_without_a_spec_records_the_primary(self):
        state = PinnedState(state_data={})
        with self.roles():
            _review_records._records_the_launch(state, SUBJECT)
        self.assertEqual(state.get("review_agent"), "codex")

    def test_reservation_covers_the_primary_record_and_longest_spec(self):
        state = PinnedState(state_data={})
        with self.roles():
            _review_records.reserves_the_round(state)
        self.assertEqual(state.get(PRIMARY), ReviewSubject.widest().recorded())
        self.assertEqual(state.get("review_agent"), FINAL_SPEC)

    def test_launch_is_decided_on_the_primary_record(self):
        self.assertIn(PRIMARY, _review_writes._LAUNCH.decided_on)
```

（`PRIMARY` は `final_review.PRIMARY_APPROVED_SUBJECT`。`roles()` は `contextlib.ExitStack` で 6 つの `patch.object(config, ...)` をまとめたもの。）

- [ ] **Step 2: 失敗することを確かめる**

Run: `poetry run pytest tests/workflow/stages/validating/test_final_review_choice.py -q`
Expected: FAIL（`final_review` のモジュールが無いので ImportError）

- [ ] **Step 3: 上の Interfaces のとおりに実装する**

- [ ] **Step 4: 通ることを確かめる**

Run: `poetry run pytest tests/workflow/stages/validating tests/workflow/engine -q`
Expected: 全件 PASS。`FINAL_REVIEW_AGENT` が空なら、起動も記録も今と同じになる。

- [ ] **Step 5: 全体の確認をしてコミットする**

```bash
git add orchestrator/workflow/stages/validating/final_review.py orchestrator/workflow/stages/validating/review_records.py orchestrator/workflow/stages/validating/review_writes.py orchestrator/workflow/stages/validating/reviewer.py tests/workflow/stages/validating/test_final_review_choice.py
git commit -m "feat: launch the final reviewer over a subject the primary reviewer approved"
```

---

### Task 6: PR のコメントに実際のレビュー役の名前を出す

**Files:**
- Modify: `orchestrator/workflow/stages/validating/feedback_posts.py`（`posted`）
- Modify: `orchestrator/workflow/stages/validating/requested_changes.py:235`（`posted` の呼び出し）
- Modify: `orchestrator/workflow/stages/validating/handoff.py:379-399`（`_post_approval_comment`）
- Test: `tests/workflow/stages/validating/test_feedback_posts.py` に足す。承認のコメントのテストは `test_final_review_choice.py` に足す。

**Interfaces:**
- Consumes: `review_records.reviewer_backend(state)`（Task 2）
- Produces: `feedback_posts.posted(round_n: int, feedback: str, *, reviewer: str | None = None) -> str`。None なら `config.REVIEW_AGENT`。既存の呼び出し（テストも含む）は書き換えない。
- 投稿済みのコメントを見つけ直す処理（`_HEAD_RE`、`finds`）は、名前を問わずに回数だけを読む。そのため変えない。

- [ ] **Step 1: 失敗するテストを書く**

```python
def test_post_names_the_reviewer_it_was_given(self) -> None:
    words = _feedback_posts.posted(0, "Fix typo", reviewer="agy")
    self.assertTrue(words.startswith(":eyes: agy review (round 1/"))
    self.assertIsNotNone(_feedback_posts._HEAD_RE.match(words))

def test_post_defaults_to_the_configured_reviewer(self) -> None:
    self.assertTrue(_feedback_posts.posted(0, "Fix typo").startswith(f":eyes: {config.REVIEW_AGENT} review"))

def test_approval_comment_names_the_recorded_reviewer(self) -> None:
    github = FakeGitHubClient()
    issue = make_issue(5, label=LABEL_VALIDATING)
    github.add_issue(issue)
    _open_pr_for(github, issue_number=5, pr_number=11)
    state = PinnedState(state_data={"review_agent": "agy --model gemini-4-neon-high"})
    _handoff._post_approval_comment(github, issue, state, SimpleNamespace(pr_number=11))
    self.assertTrue(any(body.startswith(":white_check_mark: agy review approved.")
                        for _, body in github.posted_pr_comments))
```

- [ ] **Step 2: 失敗することを確かめる**

Run: `poetry run pytest tests/workflow/stages/validating/test_feedback_posts.py tests/workflow/stages/validating/test_final_review_choice.py -q`
Expected: FAIL
- `posted` は `reviewer` を受け取れないので TypeError になる。
- 承認のコメントは `codex review approved.` になる。

- [ ] **Step 3: 実装する**

- `requested_changes._post_reviewer_feedback` は、`posted(..., reviewer=_review_records.reviewer_backend(context.state))` で呼ぶ。
- `_post_approval_comment` は、`config.REVIEW_AGENT` の代わりに `_review_records.reviewer_backend(state)` を使う。

- [ ] **Step 4: 通ることを確かめる**

Run: `poetry run pytest tests/workflow/stages/validating -q`
Expected: 全件 PASS。既存のテストにある `codex review approved` と `:eyes: codex review (round 1/` は、記録が `codex` なので変わらない。

- [ ] **Step 5: 全体の確認をしてコミットする**

```bash
git add orchestrator/workflow/stages/validating/feedback_posts.py orchestrator/workflow/stages/validating/requested_changes.py orchestrator/workflow/stages/validating/handoff.py tests/workflow/stages/validating/test_feedback_posts.py tests/workflow/stages/validating/test_final_review_choice.py
git commit -m "feat: name the reviewer that ran the round in its pull request comments"
```

---

### Task 7: 一次の承認を最終のレビューへ回す

**Files:**
- Create: `orchestrator/workflow/stages/validating/final_review_handoff.py`
- Modify: `orchestrator/workflow/stages/validating/unverified_approvals.py`（`approves`）
- Modify:
  - `docs/state-machine/delivery-stages.md`：レビューの回の節（`review_agent` を書く 5615 行目のあたり）に、`FINAL_REVIEW_AGENT` の引き継ぎを 1 段落で足す。
  - `docs/state-machine/labels-and-state.md`：1340 行目あたりの状態コメントのキーの一覧に、`review_primary_approved_subject` を足す。
  - `docs/workflow/roles.md`：レビュー役の説明に、最終のレビュー役を足す。
- Test: Create `tests/workflow/stages/validating/test_final_review.py`

**Interfaces:**
- Consumes:
  - `final_review.PRIMARY_APPROVED_SUBJECT` と `final_review.owes_final_review`（Task 5）
  - `review_records.reviewer_backend`（Task 2）
  - 既存のもの：`review_writes.lands`、`review_writes.VERDICT_STANDS_ON`、`review_verdicts.RETURNED_VERDICT`、`review_verdicts.drops_the_verdict(state, only=held)`、`handoff._Held.of_the_approval(state, run).verdict`、`engine.comments._post_pr_comment(gh, pr_number, state, body)`
- Produces:

```python
HANDOFF = _commits.ReportWrite(
    owned=frozenset((_verdicts.RETURNED_VERDICT, _final_review.PRIMARY_APPROVED_SUBJECT)),
    decided_on=_review_writes.VERDICT_STANDS_ON,
)

def hands_to_final_review(gh: GitHubClient, issue: Issue, state: PinnedState, run: _ReviewerRun) -> bool: ...
```

- `hands_to_final_review` の順番：
  1. 待っている承認（`_Held.of_the_approval(state, run).verdict`）を求める。無ければ何もせず False を返す。
  2. `state` の上で、その判定を片付け（`drops_the_verdict(state, only=held)`）、`PRIMARY_APPROVED_SUBJECT` に `run.subject.recorded()` を入れる。
  3. `review_writes.lands(gh, issue, state, HANDOFF)` で書く。書けなければ False を返す（判定は待ったまま残る）。
  4. 書けてから、PR に次のコメントを投稿する：

     ```
     f":arrow_right: {primary} review approved. Handing the same head to the final review ({final}) before it moves on."
     ```

     `primary` は `reviewer_backend(state)`、`final` は `config.FINAL_REVIEW_AGENT`。投稿の失敗は `log.exception` で記録するだけにし、結果は True のまま。知らせは補足の情報なので、落ちたときに失われても構わない。二重に投稿しないことのほうを優先する。
  5. `log.info` を 1 行出して True を返す。
- `approves`：`refusal == ""` のとき、`_final_review.owes_final_review(gate.state.state_data, run.subject)` が True なら `hands_to_final_review(gate.gh, gate.issue, gate.state, run)` を呼び、承認後の工程（`_approval._finalize_validating_approval`）には進まない。False なら今のまま。戻り値は `refusal` のまま（`""`）。

- [ ] **Step 1: 失敗するテストを書く**

共通の準備：

```python
PRIMARY = final_review.PRIMARY_APPROVED_SUBJECT
FINAL_SPEC = "agy --model gemini-4-neon-high"
FINAL_ARGS = ("--model", "gemini-4-neon-high")
TRUSTED_LOGIN = "geserdugarov"
ISSUE, PR = review_support.FRESH_REVIEW_ISSUE, review_support.FRESH_REVIEW_PR

class _TwoStageTicks(review_support.FreshReviewFixtureMixin):
    final_spec = FINAL_SPEC
    def _ticks(self, github, issue, **run_options):  # REVIEW_AGENT* = codex, FINAL_REVIEW_AGENT* = self.final_spec, ALLOWED_ISSUE_AUTHORS = (TRUSTED_LOGIN,)
    def _approve(self, github, issue):
        return self._ticks(github, issue, run_agent=_agent(last_message=REVIEW_APPROVED_MESSAGE),
                           head_shas=(DEFAULT_PR_HEAD_SHA,))
    def _launched(self, mocks) -> list[str]:
        return [call.args[0] for call in mocks[RUN_AGENT].call_args_list]
    def _documenting(self, github) -> bool:
        return (ISSUE, LABEL_DOCUMENTING) in github.label_history
```

テスト（1 つのクラス `FinalReviewJourneyTest(unittest.TestCase, _TwoStageTicks)` にまとめる）：

```python
def test_primary_then_final_approval_reaches_documenting(self):
    github, issue = self._seeded()
    first = self._approve(github, issue)
    self.assertEqual(self._launched(first), ["codex"])
    self.assertFalse(self._documenting(github))
    pinned = github.pinned_data(ISSUE)
    self.assertEqual(pinned[PRIMARY], pinned["review_returned_subject"])
    self.assertIsNone(pinned.get("review_returned_verdict"))
    self.assertTrue(any(":arrow_right: codex review approved." in body and "final review (agy)" in body
                        for _, body in github.posted_pr_comments))
    second = self._approve(github, issue)
    self.assertEqual(self._launched(second), ["agy"])
    self.assertEqual(second[RUN_AGENT].call_args.kwargs["options"].extra_args, FINAL_ARGS)
    # 最終のレビュー役には、一次が承認したことを伝えない（指示は一次と同じ作り）
    self.assertNotIn("review approved", second[RUN_AGENT].call_args.args[1])
    self.assertEqual(github.pinned_data(ISSUE)["review_agent"], FINAL_SPEC)
    self.assertEqual(github.pinned_data(ISSUE)["review_round"], 0)
    self.assertTrue(self._documenting(github))
    self.assertTrue(any(body.startswith(":white_check_mark: agy review approved.")
                        for _, body in github.posted_pr_comments))

def test_final_change_request_restarts_from_primary(self):
    github, issue = self._seeded()
    self._approve(github, issue)
    fixed = self._ticks(github, issue,
        run_agent=[_agent(session_id="rev-sess", last_message=REVIEW_CHANGES_REQUESTED_MESSAGE), _fixed()],
        dirty_files=(), push_branch=True, head_shas=FIX_HEAD_SHAS)
    self.assertEqual(self._launched(fixed)[0], "agy")
    self.assertTrue(any(":eyes: agy review (round 1/" in body for _, body in github.posted_pr_comments))
    self.assertEqual(github.pinned_data(ISSUE)["review_round"], 1)
    self.assertFalse(self._documenting(github))
    third = self._approve_on(github, issue, AFTER_FIX_SHA)
    self.assertEqual(self._launched(third), ["codex"])
```

`_fixed()` は `test_review.py` と同じ、報告付きの修正の実行。`_approve_on(github, issue, sha)` は `head_shas=(sha,)` を渡す `_approve`。

**決めておくこと：** このテストの準備のままだと、修正したあとの head の報告がまだ確定しておらず、3 回目の巡回でレビュー役が起動しないことがある。その場合は 3 回目の巡回をやめ、次の 2 つを確かめる形に置き換える。
- `github.pinned_data(ISSUE)[PRIMARY]["sha"] == BEFORE_FIX_SHA`
- `github.get_pr(PR).head.sha == AFTER_FIX_SHA`

これで足りる理由は、head が変われば一次から始まることを、Task 5 の `test_any_member_moved_launches_primary` が確かめているため。

```python
def test_final_failures_never_reach_the_arc(self):
    for failure, reason in ((_agent(timed_out=True), "reviewer_timeout"),
                            (agy_quota_stop(), "reviewer_usage_limit"),
                            (_agent(last_message="", exit_code=1), "reviewer_failed")):
        with self.subTest(reason=reason):
            github, issue = self._seeded()
            self._approve(github, issue)
            recorded = github.pinned_data(ISSUE)[PRIMARY]
            failed = self._ticks(github, issue, run_agent=failure)
            self.assertEqual(self._launched(failed), ["agy"])
            self.assertEqual(github.pinned_data(ISSUE)["park_reason"], reason)
            self.assertEqual(github.pinned_data(ISSUE)[PRIMARY], recorded)
            self.assertFalse(self._documenting(github))

def test_final_quota_continue_relaunches_final(self):
    github, issue = self._seeded()
    self._approve(github, issue)
    self._ticks(github, issue, run_agent=agy_quota_stop())
    issue.comments.append(FakeComment(id=1400, body="/orchestrator continue", user=FakeUser(TRUSTED_LOGIN)))
    resumed = self._approve(github, issue)
    self.assertEqual(self._launched(resumed), ["agy"])
    self.assertTrue(self._documenting(github))

def test_transient_final_park_retries_final(self):
    github, issue = self._seeded()
    self._approve(github, issue)
    self._ticks(github, issue, run_agent=_agent(timed_out=True))
    retried = self._approve(github, issue)
    self.assertEqual(self._launched(retried), ["agy"])
    self.assertTrue(self._documenting(github))

def test_handoff_not_landed_finishes_on_the_next_tick(self):
    github, issue = self._seeded()
    real = final_review_handoff._review_writes.lands
    refuse_handoff = lambda gh, issue_, state, write: False if write is final_review_handoff.HANDOFF else real(gh, issue_, state, write)
    with patch.object(final_review_handoff._review_writes, "lands", side_effect=refuse_handoff):
        first = self._approve(github, issue)
    self.assertEqual(self._launched(first), ["codex"])
    pinned = github.pinned_data(ISSUE)
    self.assertNotIn(PRIMARY, pinned)
    self.assertEqual(_verdicts.read_returned_verdict(PinnedState(state_data=pinned)).verdict, _verdicts.APPROVED)
    finished = self._approve(github, issue)       # 待っている判定を仕上げるだけで、起動しない
    self.assertEqual(self._launched(finished), [])
    self.assertIn(PRIMARY, github.pinned_data(ISSUE))
    final = self._approve(github, issue)
    self.assertEqual(self._launched(final), ["agy"])
    self.assertTrue(self._documenting(github))

def test_notice_failure_still_hands_over_once(self):
    github, issue = self._seeded()
    real = github.pr_comment
    def refuse_notice(pr_number, body):
        if body.startswith(":arrow_right:"):
            raise RuntimeError("GitHub refused the comment")
        return real(pr_number, body)
    with patch.object(github, "pr_comment", side_effect=refuse_notice):
        self._approve(github, issue)
    self.assertIn(PRIMARY, github.pinned_data(ISSUE))
    final = self._approve(github, issue)
    self.assertEqual(self._launched(final), ["agy"])
    self.assertTrue(self._documenting(github))

def test_last_round_still_gets_its_final_review(self):
    github, issue = self._seeded(review_round=2)
    with patch.object(config, "MAX_REVIEW_ROUNDS", 3):
        self._approve(github, issue)
        final = self._approve(github, issue)
    self.assertEqual(self._launched(final), ["agy"])
    self.assertNotEqual(github.pinned_data(ISSUE).get("park_reason"), "review_cap")
    self.assertTrue(self._documenting(github))

def test_turning_final_off_mid_flight(self):
    github, issue = self._seeded()
    self._approve(github, issue)
    self.final_spec = ""
    single = self._approve(github, issue)
    self.assertEqual(self._launched(single), ["codex"])
    self.assertTrue(self._documenting(github))

def test_off_writes_no_primary_record(self):
    self.final_spec = ""
    github, issue = self._seeded()
    self._approve(github, issue)
    self.assertNotIn(PRIMARY, github.pinned_data(ISSUE))
    self.assertTrue(self._documenting(github))
```

修正の実行（`_fixed`）は `test_review.py` のものを使う。

- [ ] **Step 2: 失敗することを確かめる**

Run: `poetry run pytest tests/workflow/stages/validating/test_final_review.py -q`
Expected: FAIL
- `final_review_handoff` のモジュールが無いので ImportError になる。
- それを作っただけだと、1 回目の承認で `documenting` に進んでしまい落ちる。

- [ ] **Step 3: 上の Interfaces のとおりに実装する**

- [ ] **Step 4: 通ることを確かめる**

Run: `poetry run pytest tests/workflow/stages/validating -q`
Expected: 全件 PASS

- [ ] **Step 5: 文書を直し、全体の確認をしてからコミットする**

```bash
git add orchestrator/workflow/stages/validating/final_review_handoff.py orchestrator/workflow/stages/validating/unverified_approvals.py tests/workflow/stages/validating/test_final_review.py docs/state-machine/delivery-stages.md docs/state-machine/labels-and-state.md docs/workflow/roles.md
git commit -m "feat: hand a primary approval to FINAL_REVIEW_AGENT before the approval arc"
```

---

### Task 8: タグ `v0.15.0-local.2`、push、配備の手順を渡す

**Files:** なし

**Interfaces:**
- Consumes: Task 4〜7 のコミット。ユーザーによる段階 1 の確認（Task 3 の Step 4）。
- Produces: フォークのタグ `v0.15.0-local.2`

- [ ] **Step 1: 全体の確認**

Run: Global Constraints の「全体の確認」の 3 つ。
Expected: ruff と flake8 は終了コード 0。pytest で落ちるのは、Global Constraints に書いた既知のものだけ。

- [ ] **Step 2: タグを切って push する**

```bash
git tag -a v0.15.0-local.2 -m "FINAL_REVIEW_AGENT: two-stage review"
git push origin local-extensions-0.15 v0.15.0-local.2
git ls-remote origin refs/tags/v0.15.0-local.2
```
Expected: `ls-remote` がタグを 1 行出す。

- [ ] **Step 3: 配備の手順をユーザーに渡す（仕様 6.4）**

`agent` で実行してもらう：
- `uv tool install --force 'chipping-orchestrator @ git+https://github.com/shukawam/chipping-orchestrator@v0.15.0-local.2'`
- `.env` に次の値を書く：
  - `REVIEW_AGENT`：今の codex の指定のまま
  - `FINAL_REVIEW_AGENT=agy --model gemini-4-neon-high`
  - `AGY_BIN=/Users/agent/.local/bin/agy`
  - `MAX_REVIEW_ROUNDS=5`
- `chipping-orchestrator check`
- `sudo launchctl kickstart -k system/local.agent-orchestrator`

小さな Issue を 1 件通してもらい、こちらでログと PR のコメントを見て、次を確かめる。
- `launches its primary reviewer (codex)`、`:arrow_right: codex review approved.`、`launches its final reviewer (agy)`、`:white_check_mark: agy review approved.`、`documenting` の順に出ること
- Neon が修正を求めた場合は、そのあとの回で `primary reviewer (codex)` から始まること

戻すときは `v0.15.0-local.1` を入れ直し、`.env` から `FINAL_REVIEW_AGENT` を消す。
