# v0.15.0 への載せ替えと `FINAL_REVIEW_AGENT`（2 段レビュー）の設計

- 日付: 2026-12-07
- 対象: `shukawam/chipping-orchestrator`（`chippingway/chipping-orchestrator` のフォーク）の独自拡張ブランチ
- 作業場所: ブランチ `local-extensions-0.15`（v0.15.0 から作成）、worktree `/Users/shukawam/src/chipping-orchestrator-0.15`

## 1. 目的と背景

orchestrator は、Claude Code が実装し、Codex がレビューする形で回している。Codex が見落とすバグを Gemini 4 Neon（Antigravity CLI `agy`）にも拾わせたい。そのため、Codex が承認したものを Neon も必ず見る、2 段のレビューにする。

いま動いているのは `v0.14.0-local.3`（本家 v0.14.0 に独自のコミットを 8 本足したもの）。本家の v0.15.0 ではレビューの工程（`orchestrator/workflow/stages/validating/`）が大きく書き換わっている。今の版の上に作ると、本家に上げるときに作り直しになる。そこで、先に v0.15.0 に載せ替えてから 2 段レビューを足す。

## 2. ゴール・非ゴール・アンチゴール

**ゴール**

1. 独自の 8 本を v0.15.0 に載せ替えた `v0.15.0-local.1` を作る。運用環境で、今と同じ Codex だけのレビューのまま動かす。
2. `FINAL_REVIEW_AGENT` を足した `v0.15.0-local.2` を作る。最新のコミット（レビューの対象）を、一次のレビュー役（`REVIEW_AGENT`）と最終のレビュー役（`FINAL_REVIEW_AGENT`）の**両方が承認したときだけ**、承認後の工程へ進む。

**非ゴール**

- 3 つ以上のレビュー役のつながり、同時に走らせるレビュー、回ごとの交互のレビュー
- Gemini CLI（`gemini`）を呼ぶ仕組み
- 本家への PR（フォークの独自拡張として持つ）
- v0.15.0 より後の本家 main の取り込み
- Neon の費用の見積もり（料金表への追加）

**アンチゴール**（技術的に動いても、こうなったら失敗）

- `FINAL_REVIEW_AGENT` が空で、かつレビュー役が `agy` でないとき、振る舞いが少しでも変わる（`agy` のレビュー役の利用上限の扱いだけは 5.4 で変える）
- 最終レビューを経ずに、承認後の工程へ進んでしまう。どの経路でも起きてはいけない（`agy` の起動失敗、利用上限、タイムアウト、判定が読めない、記録の食い違い、途中で落ちたあとの再開など）。
- 一次の承認が、そのあと変わったレビューの対象（push、報告の更新、要件の変更など）に対しても効いてしまう
- 載せ替えで独自の拡張が効かなくなる。特に `PICKUP_LABEL` が外れると、再起動した直後から、`ALLOWED_ISSUE_AUTHORS` の人が開いている Issue を全部拾い始める。

## 3. 制約

- **運用環境**
  - macOS で、OS ユーザー `agent` が launchd（`/Library/LaunchDaemons/local.agent-orchestrator.plist`、KeepAlive、`/Users/agent/bin/run-orchestrator.sh`）で常駐させている。
  - パッケージは uv tool で、フォークのタグから入れている（`uv-receipt.toml` の `git = "https://github.com/shukawam/chipping-orchestrator?rev=<tag>"`）。
- **権限**
  - `agent` の `.env`（`/Users/agent/.config/chipping-orchestrator/.env`）、起動スクリプト、`sudo` は shukawam からは使えない。そのため、入れ直し・`.env` の書き換え・再起動はユーザーが行う。
  - ログ（`/Users/agent/Library/Logs/agent-orchestrator/orchestrator.log`）は読める。
- **対象リポジトリ**（`REPOS`）: `sense-trust/tech-sis-professional`・`tech-sis-ledger`・`tech-sis-kjnetwork`・`tech-sis-avm`
- **このリポジトリの約束**
  - `AGENTS.md` と `docs/contracts.md` に従う。特に C-01（状態を確実に記録し、途中で落ちても再開できること）。
  - 状態コメント（pinned state）を書き換えるときは guarded commit（読んだときの内容から変わっていないことを確かめて書く）にする。
  - 設定の正本は `docs/configuration.md`。`.env.example` と `tests/repository/test_env_templates.py` も合わせて直す。
- **agy**
  - 1.5.25。`agent` に入れてログイン済み（ユーザーが確認）。
  - Neon のモデル名は `gemini-4-neon-<low|medium|high|xhigh>`。
  - orchestrator が渡す引数（`--output-format stream-json --input-format text --print-timeout --conversation --print`）は 1.5.25 の `--help` と一致する。
- **Neon の利用枠**: Google AI Pro / Ultra の枠を使う。上限に達して止まることがある。

## 4. やり方の比較

| 案 | 中身 | 長所 | 短所 |
|---|---|---|---|
| **A. 順番に関所を通す（採用）** | Codex が承認したら、同じコミットを Neon がレビューする。両方が承認したら先へ進む | 目的にまっすぐ合う。1 回に 1 つのレビュー役という今の作りのまま | 1 つの Issue でレビューが最低 1 回増える |
| B. 同時に走らせる | 同じ回に Codex と Neon を同時に走らせ、指摘をまとめる | 待ち時間と往復が最少 | 1 回に 2 つの実行の記録と再開が要る。改造が最大 |
| C. orchestrator の中は Neon、Codex は GitHub 側 | `REVIEW_AGENT` を Neon にし、Codex は PR 上でレビューする | コードの変更が要らない | Codex の指摘が届くのは完了扱いのあと。外部ボットに対する信頼の範囲が広がる |
| （除外）回ごとに交互 | — | 変更が最小 | 1 回目で Codex が承認すると Neon が見ないので、目的に合わない |

**ユーザーが決めたこと**

- 案 A を採用する。
- 先に v0.15.0 へ上げ、その上に作る。
- Neon の指摘で修正したら、Codex からやり直す。最新のコミットを両方が承認したときだけ先へ進む。（もう一方の案は「Neon だけで見直す」。Neon の指摘で入れた直しを Codex が見ないので、採らなかった。）

## 5. 段階 1: v0.15.0 への載せ替え（`v0.15.0-local.1`）

### 5.1 載せ替え

- ブランチ `local-extensions-0.15` は v0.15.0（`987be97a`）から作成済み。この設計の文書が最初のコミットになる。
- `v0.14.0..local-extensions` の 8 本を、古い順に載せ替える。
  - `b091109a` feat: PICKUP_LABEL（opt-in のラベル）
  - `ee1fc4db` feat: OPEN_PR_AS_DRAFT
  - `47f3214e` test: テストの分割
  - `95a5c7bf` feat: COMMUNITY_PR_SWEEP
  - `44023b60` feat: CHILD_AS_SUB_ISSUE
  - `9deb942d` fix: PICKUP_LABEL で弾いた Issue を、振り分けの前に落とす
  - `aa365315` fix: ラベルが無くて弾いたことのログを DEBUG にする
  - `d9d45570` feat: STDERR_LOG_LEVEL
- ぶつかったところは v0.15.0 の作りに合わせて解き、各拡張の振る舞い（`docs/configuration.md` に書いてあるもの）を保つ。
- 8 本のあとに、5.4 の「`agy` のレビュー役の利用上限を見分ける」を独立したコミットとして足す。
- 旧ブランチ `local-extensions` とタグ `v0.14.0-local.3` は、戻すときのために残す。
- テストは全件通す（Poetry 2.5.1）。lint も CI と同じものを通す。
- タグ `v0.15.0-local.1` を切り、フォークに push する。

### 5.2 移行の確認（`docs/configuration/operations.md` の「Deploying without migration」）

- 4 リポジトリそれぞれで、次を調べる：
  - workflow 系のラベルが付いた Issue
  - 状態コメント（`<!--orchestrator-state`）が付いた開いている Issue
  - `orchestrator/` ブランチの開いている PR
  - quota retirement の記録
- 進行中の作業が無いことを確かめる（2026-12-03 時点では無かった）。
- 閉じた Issue に残っている古い状態コメントは、新しい版では読めず、そのまま残る。終わった Issue なので影響は無い見込み。警告がどれくらい出るかは、配備したあとログで見る。
- `PICKUP_LABEL` が載せ替えたあとも効くことを、テストと `check` で確かめてから配備する（アンチゴール）。
- PostgreSQL の分析用データベースは使っていない（ユーザーが確認）。リリースノートにある、スキーマの更新と集計ビュー（rollup）の作り直しは要らない。

### 5.3 配備と確認（`agent` での作業はユーザーが行う）

1. `uv tool install --force 'chipping-orchestrator @ git+https://github.com/shukawam/chipping-orchestrator@v0.15.0-local.1'` で入れ直す
2. `chipping-orchestrator check` で設定を確かめる
3. `sudo launchctl kickstart -k system/local.agent-orchestrator` で再起動する
4. ログで確かめる：巡回が回ること、`agent-ready` の無い Issue を拾わないこと
5. 小さな Issue を 1 件、Codex のレビューのまま最後（`in_review`）まで通す
6. **Neon を一度試す**：`REVIEW_AGENT=agy --model gemini-4-neon-high` にして Issue を 1 件通し、終わったら元に戻す
7. **戻し方**：進行中の作業が無い間なら、`v0.14.0-local.3` を入れ直せば戻せる。新しい版が書いた状態を古い版で読むことには対応していない。

### 5.4 `agy` のレビュー役の利用上限を見分ける（`v0.15.0-local.1` に入れる）

**今の問題**（v0.15.0 のコードで確認）

- レビューの工程が利用上限として見分けるのは、Codex だけ（`stages/validating/reviewer.py` の `_dispatch_reviewer_result` が `provider_failures.codex_usage_limit_failure` を呼ぶ）。Codex なら `reviewer_usage_limit` で止まり、人の `/orchestrator continue` を待つ。
- `agy` の利用上限を見分ける処理（`agents/agy_failures.py`、`terminal_failure.quota_exhausted`）は、実装の工程（`implementing/quota_retirement.py`）でしか使われていない。
- そのため、`agy` のレビュー役が上限で止まると、空の出力と 0 以外の終了コードになる。これが `requested_changes._reviewer_no_verdict_park` で `reviewer_failed`（一時的な失敗）として扱われ、`recovery.py` が次の巡回で解除して、レビューを起動し直す。これに回数の上限は無い。
- 1 回起動するたびに `MAX_AGENT_RUNS_PER_ISSUE`（既定 50、戻らない。C-15）を消費する。`agy` の上限が戻るまでは数時間かかる（「Resets in 2h42m」など）ので、1 回の上限切れでその Issue の実行回数を使い切るおそれがある。

**決めたこと**（ユーザーの判断：Codex と同じ扱いにする）

- `agy` のレビュー役が利用上限で止まったら、Codex と同じく `reviewer_usage_limit` で止める。人の `/orchestrator continue` を待ち、上限が戻る時刻を読んで自動で再開することはしない。
- 対象は、`agy` で動くレビュー役すべて。`REVIEW_AGENT=agy` のときも、`FINAL_REVIEW_AGENT=agy` のときも含む。
- 止めるときのコメントには、今の「Codex usage limit」のような固定の言い方をやめて、実際のレビュー役の名前を出す。`agy` が上限の戻る時刻を出していれば、それも書く。
- 見分け方は、実装の工程で使っている `agy_failures` の判定を流用する（同じ出力を二通りに見分けない）。

**テスト**

- `agy` のレビュー役が上限で止まると `reviewer_usage_limit` で止まり、次の巡回で起動し直さない。
- `/orchestrator continue` で再開する。
- Codex の利用上限の扱いは今のまま。

## 6. 段階 2: `FINAL_REVIEW_AGENT`（`v0.15.0-local.2`）

### 6.1 設定

- `FINAL_REVIEW_AGENT` を足す。既定は空で、空なら無効。
- 値の書き方は他の役割と同じ（先頭の語が `codex` / `claude` / `agy`、残りは CLI に渡す引数）。
- `check` で起動できるかを確かめる。時間の上限は `REVIEW_TIMEOUT` を使う。
- `docs/configuration.md` の「Agent roles」節、`.env.example`（コメントアウトした例として）、`settings_report` の役割の一覧にも足す。対話で設定を作る `init` / `configure` には足さない。
- 運用で入れる値：
  ```sh
  REVIEW_AGENT=<今の codex の指定のまま>
  FINAL_REVIEW_AGENT=agy --model gemini-4-neon-high
  AGY_BIN=/Users/agent/.local/bin/agy
  MAX_REVIEW_ROUNDS=5
  ```

### 6.2 振る舞い

考え方：**レビューの対象**（subject：head・要件・報告の組。v0.15.0 がレビューごとに記録しているもの）ごとに、一次の承認が付いているかどうかで、どちらのレビュー役を起動するかを決める。

- **記録**：状態コメントに「一次の承認を受けた対象」を持たせる（キーの名前と形は実装で決める）。
- **どちらを起動するか**（レビューの回を起動するとき）：
  - `FINAL_REVIEW_AGENT` が空のとき：今までどおり `REVIEW_AGENT`
  - 記録した一次承認の対象が、今回レビューする対象と同じとき：`FINAL_REVIEW_AGENT`
  - それ以外：`REVIEW_AGENT`
- **一次が承認したとき**（`REVIEW_AGENT` が承認し、その承認が頼る確認コマンドの結果の確認（`unverified_approvals`）も通ったとき）で、`FINAL_REVIEW_AGENT` が設定されている場合：
  - 承認後の工程（確認コマンド、承認コメント、squash、documenting）には進まない。
  - 代わりに、1 回の guarded commit で「一次承認の対象」を記録し、その判定を片付ける（retire する）。
  - PR に「`<一次>` のレビューが承認しました。最終レビュー（`<最終>`）に回します」と書く。
  - ラベルは `workflow:validating` のままにする。次の巡回で、同じ対象に対して最終レビューが起動する。
- **最終が承認したとき**：今の承認後の工程をそのまま通る。
- **最終が修正を求めたとき**：今の修正の流れ（`workflow:fixing` から push）をそのまま通る。push で対象が変わるので、次は一次（Codex）からやり直しになる。
- **対象が変わったとき**：一次承認の対象と今の対象が食い違えば、経路を問わず一次の承認は効かない。経路は、push、報告の更新、要件の変更、`in_review` から修正への差し戻しなど。これで、ユーザーが選んだ「Codex からやり直す」になる。食い違った古い記録は消しても無視してもよい。ただし、効かないことはテストで確かめる。
- **往復の上限**：今の数え方のまま（新しい head が PR に届いたときだけ回数が進む）。最終レビューは同じ head を見るので、回数を使わない。
- **Neon に渡す指示**：一次と同じレビューの指示を渡す。一次が承認済みだとは伝えない（先入観なく見させるため）。
- **最終のレビュー役が失敗したとき**：起動の失敗、タイムアウト、判定が読めないときは、一次が失敗したときと同じ扱い（再試行や人待ち）にする。利用上限は 5.4 のとおり `reviewer_usage_limit` で止める。`/orchestrator continue` で再開したときに起動するのは、最終のレビュー役（一次承認の記録がまだ今の対象と合っているため）。どの経路でも、最終の承認が無いまま承認後の工程へ進まない。
- **表示と記録**：
  - `review_agent` の記録には、実際に起動した指定を書く。
  - PR のコメントの名前（`feedback_posts.py` の「requested changes」、`handoff.py` の「approved」）は、実際のレビュー役の名前にする。今は `config.REVIEW_AGENT` に固定されている。
- **途中で落ちたとき**：一次の承認を書いてから最終レビューを起動するまでのどこで落ちても、次の巡回で状態コメントから続きを再開する。最終レビューを二重に起動したり、飛ばしたりしない（C-01）。
- **既存の操作**：`/orchestrator add-review-rounds`、`continue` などはそのまま使える。

### 6.3 テストで確かめること

- `FINAL_REVIEW_AGENT` が空なら、既存のテストが全件そのまま通る。
- 一次の承認 → 同じ対象で最終レビューを起動 → 最終の承認 → 承認後の工程、の順に進む。
- 最終が修正を求める → 修正を push → 次のレビュー役は一次になる。
- 一次が承認したあと、対象が変わる（push、報告の更新、要件の変更）→ 一次からやり直す。
- 最終のレビュー役が失敗しても（起動失敗、利用上限、タイムアウト、判定が読めない）、承認後の工程へ進まない。
- 最終のレビュー役が利用上限で止まり、`/orchestrator continue` で再開したとき、起動するのは最終のレビュー役。
- 一次の承認を書く前後で落ちても、再開したときに最終レビューを二重に起動したり飛ばしたりしない。
- 設定の読み込みと `check`。

### 6.4 配備（`agent` での作業はユーザーが行う）

- `v0.15.0-local.2` を入れ直し、`.env` に 6.1 の値を書いて再起動する。
- 小さな Issue を 1 件通して、次を確かめる：
  - Codex の承認 → Neon のレビュー → 承認後の工程、の順にログと PR のコメントに出ること
  - Neon の指摘で修正したあとは、Codex から始まること

## 7. 実装する人に任せること

- 一次の承認を差し込む正確な場所。候補は、`review_disposition.VerdictInHand._acts` から `unverified_approvals.approves` を経て `approval.py` の承認後の工程に入るあたり。判定を片付ける書き込みの作り方も含む。
- 記録のキーの名前と形。状態コメントの大きさの上限（予約している容量）にどう収めるかも含む。
- あとの巡回が、途中で残っていた判定を仕上げるとき、それが一次の判定か最終の判定かをどう見分けるか。
- 次の巡回で「この対象はレビュー済み」と判断して起動を止める仕組みが今のコードにあれば、それとどう折り合わせるか。
- 載せ替えでぶつかったところの解き方。
- テストの置き場所と粒度。

## 8. 分かっている危険

- レビューの工程は約 16,500 行あり、guarded commit と再開の処理が密に絡んでいる。差し込む場所を誤ると、二重起動や止まったままになる。実装の前に `docs/contracts.md` と `docs/state-machine/` を読むこと。
- 本家が次の版を出したときは、また載せ替えが要る。独自の拡張は 9 本になり、そのうちこの 1 本はレビューの工程の中心を触る。
