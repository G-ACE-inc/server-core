# G-ACE WORKSPACE

Version: 2026-09-30
Role: G-ACE Workspaceでserver-core司令室を必ず起点にして作業するための正規運用契約。

## 1. Purpose

標準Workspace `/home/admin1/workspace/G-ACE.code-workspace` では、AI / Developerはserver-coreを共通Command Centerとして使用する。

server-coreはTask routing、共通Authority、shared capability discovery、GitHub work history、operations boundaryを管理する。Project固有Design / Source / Test / Runtime logicは各Projectが所有する。

## 2. Mandatory Entry

Host上のWorkspace作業は次から開始する。通常GPT CHATのGitHub-only作業はローカルpathの存在確認を追加条件にせず、§6とLOAD_SCOPEのGPT_CHAT入口を使う。

```text
/home/admin1/server-core/README.md
  -> /home/admin1/server-core/docs/LOAD_SCOPE.md
  -> 今回必要なserver-core Authorityだけ
  -> 対象Project README
  -> 対象Projectの必要Authority / Source / Testだけ
```

server-core全正本の一括読込は禁止する。

## 3. Command-Center Dispatch

Taskを受けたAI / Developerは次を決める。

```text
PURPOSE
TARGET_PROJECT
TARGET_RESPONSIBILITY
REQUIRED_SERVER_CORE_AUTHORITY
REQUIRED_PROJECT_AUTHORITY
REUSE_CANDIDATES
VERIFY_PATH
APPROVAL_BOUNDARY
```

対象Projectや責務が不明な場合は `docs/WORKSPACE_REGISTRY.md` でownerを確認する。

既存ownerを確認せず新規Project / Module / Toolを作らない。

## 4. Workspace Folders

通常Folder:
- `/home/admin1/server-core`
- `/home/admin1/projects`

通常Workspace Contextへ含めない:
- `/home/admin1/workspace`
- `/home/admin1/kb`
- `/home/admin1/logs`
- `/home/admin1/backups`
- archive / build / dist / node_modules / cache / dumps

Task対象になった場合だけ必要範囲を開く。

## 4.1 Canonical parent Project and branch/worktree isolation (Master clarification 2026-10-09)

**The only prohibited proliferation is a derivative Project directory at the same level as a registered parent Project.** Do not mistake Git branches or an isolated worktree *inside* its parent directory for a new Project. Rule Plane [SERVER AI #16](https://github.com/G-ACE-inc/server-core/issues/16) and [GPT CHAT #17](https://github.com/G-ACE-inc/server-core/issues/17) are the authoritative executor-specific requirements.

```text
PROJECT_LIST_ROOT=/home/admin1/projects
CANONICAL_PARENT=/home/admin1/projects/<existing-registered-project>
ALLOWED_IN_PARENT=/home/admin1/projects/<existing-registered-project>/.worktrees/<change-unit>
DENIED_AS_SIBLING=/home/admin1/projects/<existing-registered-project>-fix
DENIED_AS_SIBLING=/home/admin1/projects/<existing-registered-project>-current-YYYYMMDD
DENIED_AS_SIBLING=/home/admin1/projects/<existing-registered-project>-prNN
NEW_TOP_LEVEL_PARENT_PROJECT=MASTER_EXPLICIT_PROJECT_APPROVAL_ONLY
```

For existing registered owners elsewhere (e.g. `/home/admin1/server-core`), the *verified actual existing canonical parent* is authoritative; do not assume every Project is under `/home/admin1/projects`. Distinct already registered repositories in the top-level list are independent parents, not derivatives.

- **Allowed without per-branch Master approval:** a normal Git branch in the existing parent; an owned linked `git worktree` nested *strictly inside* the parent for an independent CU, concurrent agent or dirty-checkout isolation; routine temporary files inside that parent. Use an ignored/excluded dedicated folder such as `.worktrees/` so worktrees are not accidentally staged or packaged by the primary checkout. Record branch/CU, owner, common Git directory, path and cleanup owner. Reuse an already owned worktree first.
- **Forbidden by default:** a sibling top-level `*-fix`, `*-current`, `*-research`, `*-forensic`, `*-evidence`, `*-prNN`, task-named `debug-ai-*` etc. checkout, worktree, clone, directory copy or `git init` next to the parent. Also forbidden: moving that same persistent duplicate to another top-level scratch folder as a workaround. Filename similarity alone is not the criterion; actual verified parent/ownership/destination determines the decision.
- Before executing any workspace-creating command, inspect canonical parent and actual resolved destination (not string prefix alone); verify containment using real path + separator, with symlink and `..` escape rejected. On conflict, choose parent-local branch/worktree or wait for owner; NEVER silently make a sibling. An unknown parent/path blocks *only the creation*, using `TOP_LEVEL_CHILD_PROJECT_BLOCKED`.
- **CHAT -> SERVER AI -> Codex / Composer delegation:** every prompt must state both permitted nested isolation and forbidden sibling placement, plus require `OWNER_REPO`, `CANONICAL_PARENT_REALPATH`, `ACTUAL_WORKTREE_REALPATH`, `GIT_COMMON_DIR`, `BRANCH/HEAD`, `CREATED_NEW_TOP_LEVEL_SIBLING=NO` readback. Do not pass an older generic "all worktrees forbidden" instruction.
- The other CHAT currently owns reconciliation of existing stray children. This rule is for prevention and does not authorize automatic deletion, move, rename or consolidation. Existing Project/source/Host approval and execution boundaries remain intact.

## 4.2 Mandatory work location and reuse handoff gate (Master decision 2026-10-09)

This is an extension of **the existing** Work Routine and GitHub Project Current, not a new registry, workflow, task tracker, or AI rule plane. The owning Current Issue is the SINGLE mutable record for the active work location and next gate. An existing owner-designated PR checkpoint may supply the current work location and evidence for its established CU; verify its ownership, scope and live branch instead of treating a merged PR itself as authority or demanding a duplicate Issue.

**Before any new branch/worktree/module/feature/source mutation**, GPT CHAT and delegated executors must resolve and verify the applicable fields (Host realpath/worktree/dirty state only for the affected Host operation):

```text
OWNER_PROJECT / OWNER_REPOSITORY / CANONICAL_PARENT_REALPATH
CURRENT_ISSUE / MISSION / CHANGE_UNIT / MUTATION_OWNER
REUSE_CANDIDATES: active CU + Issue/PR + branch + existing source/module
WORK_BRANCH / WORKTREE_PATH (if any) / EXACT_HEAD / PR
OWNED_PATHS / DIRTY_STATE (UNKNOWN if Host was not read) / EXACT_NEXT_GATE
```

1. Obtain the owning Project Current and its checkpoints, then search its existing Branch/PR/CU for matching purpose and file ownership. Compare direct GitHub HEAD/PR and, when actually accessible, Host canonical root/worktree/status. A Project Current record does not establish uncommitted Host state.
2. If the same work exists, **resume the verified existing location** or hand off to its current owner. A merged PR is evidence, not an active work branch. Resolve stale README/branch guidance against the owning Current and live PR/HEAD; continue the same verified CU from its actual current base. A new numbered CU is not required merely because its last PR merged; establish the existing owner and nonconflicting scope before creating a continuation branch. Do not copy sources, create a sibling Project, silently take over another CU, or call a new branch a fresh Project. A separately justified owned CU may use a new nested worktree strictly inside the verified canonical parent. Existing parent-local worktrees remain allowed.
3. A missing/contradictory OWNER, CURRENT_ISSUE, active CU, competing file owner or required canonical parent is **PREFLIGHT_LOCATION_UNVERIFIED**: deny only creation or mutation whose safe location/ownership cannot be established. For GitHub-only remote edits, establish repository/branch/HEAD/owner/scope from GitHub; a Host filesystem path or dirty-state readback is required for the affected Host mutation, not for a remote-only edit. This neither authorizes Host operations nor permits competing writes. Resolve the missing fact via its existing authority and continue independent authorized work. Do not invent HEAD, path or PR.
4. On commit/push, update the SAME owning Current Issue/checkpoint with actual branch, exact remote HEAD, PR and changed owned paths. At pause/handoff, record Host dirty/stash/rebase status when verified (otherwise UNKNOWN), open blockers, evidence URLs and EXACT_NEXT_GATE. For an executable gate retain the precise owned file/operation or original Run/Request and its dependencies, not a generic instruction to audit all work. Resolve available owner/branch/CU evidence before handoff; if a required fact remains unknown, retain its exact lookup target and independent ready work. The next CHAT must rehydrate and cross-check this checkpoint, not restart the implementation.
5. The existing initializer project-selection gate, shell Hook and authorized Host admission should reject provably invalid destinations or scopes; GitHub SHA compare-and-swap/CI catches stale Source. These mechanisms are **not** universal: Cursor Hook does not intercept Codex/SSH; semantic duplicate design cannot be proved by filename matching; GitHub Issue prose is not a Host credential. New universal denial claims require actual negative tests on each covered executor.

Mandatory operational distinction: `PREFLIGHT=PASS` only when the checked Current and source/Host evidence support it. `HANDOFF_RECORDED` is not `NEW_SESSION_RULE_LOADED`; `SOURCE_CI_PASS` is not `HOST_GUARD_ACTIVE`. No automatic cleanup or merger of existing sibling directories owned by other CHATs.

## 5. Project Entry

対象ProjectではREADMEを入口にする。

READMEから、存在する場合は次へ直接到達できる状態を標準とする。
- Design
- Project Tree
- Design Delta
- completed System / Feature-bundle / Module documents
- run / test / verify entry points

対象Source、直接依存、関連Testから開始し、必要時だけ `docs/LOAD_SCOPE.md` のLevelに従ってContextを広げる。

## 6. Development Routine

**再開時の実行遷移（GPT CHAT）:** 通常CHATの実行依頼は、回答作成ではなく次の認可済みTool操作を選ぶ状態として扱う。正本はこの判断に必要な入力であり、読込完了は実行完了ではない。 実行可能な未達作業がある場合は未完了報告へ遷移しない。以下の遷移を実際のTool呼出しで実施する。既存Python helperの利用は任意であり、通常CHATの直接connector実行を代替・制限しない。

| 現在の結果 | 次に実行する既存Tool操作 |
|---|---|
| 再開指示・正本取得 | 保持中の元案件Current/採用設計/Sourceと未達受入を照合し、必要な差分だけ取得 |
| Current/Source取得・変更可能な範囲が確定 | 次の具体的な書込又は検証Toolを呼ぶ。現行Branch/HEADで既存ファイルを編集し、関連変更はtree/commit/ref更新等でまとめる。新Branchが必要な場合も作成→変更を連鎖 |
| Source書込成功 | 差分読戻しと必要なテスト、既存又は新規PR・CIへ接続 |
| CI/Host受付・実行中 | 元Run/Requestを回収しつつ、競合しない実装・検証を投入 |
| 検証成功・失敗・結果不明 | 次の受入検証／対象修正／元IDの結果回収。全受入実証まで循環 |
| 読込・計画・途中結果しかなく未達作業を認識 | 最終報告の候補ではなく、上記の次の実行可能な操作へ戻る |

利用可能なGitHub connectorの操作（例：fetch_file/get_pr_info、create_tree/create_commit/update_ref、create_pull_request、CI結果取得）を選ぶ。読取APIだけを呼んだ事実は書込不能の証拠ではない。実際に利用できる書込操作が表示されていなければ既存Toolを探索し、認可済み操作があれば実行する。書込前のOwner・HEAD・範囲・承認は維持する。独立操作を同時に、依存操作を同一Tool内で安全に連鎖できる場合はまとめる。新しいTool・許可・記録票は不要。途中報告は非終端。終了の唯一の判断は本節のFinal response boundary。

**適用範囲（Master clarification 2026-10-17）:** 本節のAgent Loop、会話の継続・報告、Notionの参照・議事録記録は、GPTアプリのチャットで開発を進めるオーケストレーターに適用する。Cursor AI、Codex、SERVER_AIや委任されたサーバー実行主体へ、このCHAT手順やNotion義務を適用しない。サーバー側の実行は既存のRule #16、対象Current、共通の権限・Secret・GitHub作業履歴の境界に従い、通常の開発機能を使用する。委任結果は実際のSource/CI/Runtime証拠として返し、必要なNotion記録はGPT CHAT側が担当する。

**Gserver Userbot live-test protection (Master approved 2026-11-12):** Every Gserver AI using the resident Telegram Userbot must follow [USERBOT_TEST_SAFETY.md](USERBOT_TEST_SAFETY.md). GPT CHAT must dispatch live tests via the existing admitted Host route to the allowlisted resident-service IPC only; no temporary stop for standalone testing, second shared-session client, logout or forced reauth. Master clarified 2026-11-13: a normal controlled restart needed for maintenance/code activation is permitted when the existing authorized session is preserved with no phone/OTP/re-enrollment, under the safeguards in the shared Userbot safety file. Check pre/post live service and authorization without exposing session contents. Missing IPC or end-state proof is BLOCKED/NOT_VERIFIED, not PASS. This is an effect-specific shared safety rule, not an added SERVER_AI CHAT loop.

### GitHub Current参照によるCHAT引継ぎ

引継ぎ作成依頼では、既存の所有Current（Issue又は既存の正式なPR checkpoint）をSource/CI/Runtimeの実証と照合し、変更された事実、未達受入、Owner/CU、Branch/PR/HEAD、実行中ID、次の具体的Tool操作を必要な範囲だけ保存・読戻しする。採用設計・詳細仕様・有効な証拠は正確な参照先を保持し、全文を転記しない。新規台帳・引継ぎ専用Issue・重複Currentは作らない。

引継ぎ出力には以下の固定実行指示を省略せず保持する。短縮対象は案件固有の詳細・履歴・証拠の転載であり、初動・実働・並列監修・継続・終了の指示ではない。Current URLだけを渡す形式にしない。案件情報は実在する所有Currentの直接URLで参照し、既存CurrentのEXACT_NEXT_GATEから実行可能な最初の具体的操作を一行だけ記入する（対象と操作。確認済みの回収対象なら元ID）。これは新たな優先順位・認可ではない。保存できなかった再開必須の事実のみ短く追記する。

```text
#開発モード

前CHATの開発継続実行指示である。元の目的・全受入条件・採用設計・実装計画を維持し、完成まで開発を継続しろ。

適用Profile：GPT_CHAT

Current：［所有Currentの直接URL］
最初の実働：［Currentに記録済みの具体的な対象・変更／検証／元ID回収操作］

## 1. 必須読込・絶対遵守

以下の現行正本を実際に取得し、絶対遵守9項目を含む該当ルール・開発方法・方針・既存Agent Loopを適用する。

- [Rule Plane Manifest](https://github.com/G-ACE-inc/server-core/blob/main/operations/github-project-rule-plane.json)
- [Rule #17](https://github.com/G-ACE-inc/server-core/issues/17)
- [LOAD_SCOPE](https://github.com/G-ACE-inc/server-core/blob/main/docs/LOAD_SCOPE.md) の該当入口
- [Workspace §6](https://github.com/G-ACE-inc/server-core/blob/main/docs/G_ACE_WORKSPACE.md#6-development-routine)

案件の詳細・実行状態・未達条件・次操作は指定Currentとその参照先から復元する。確認済み情報と有効な検証証拠を再利用する。最初の実働を現行証拠と照合し、変更がなければ直ちに実行する。

## 2. 開発実行・継続型並列化

Owner・現行Branch・HEAD・採用設計・対象Source・未達条件を照合し、実行可能な作業から直ちに実働へ移行する。

**同一GPT CHAT自身が3～5系統を目安に、独立した実装・検証・配備・結果回収を最大限並列化する。**

**監修・作業選定 → 並列実働 → 個別結果回収・評価 → 修正・後続実行 → 次の実働投入**

このAgent Loopを同一ターン内で継続する。全件の完了を待たず、個別結果から次の具体的なToolを実行し、空いた実行枠へ後続作業を投入する。

障害・競合・承認待ち・結果待ちは該当操作だけに限定する。元IDの結果回収と独立作業を継続し、復旧後は元の未達作業へ戻る。並列化できない部分も逐次実行する。

外部AIへの委任を並列開発の前提にしない。通常の技術判断・実装・修正・障害対応・検証はGPT自身が担当し、既存の承認・権限境界を維持する。

## 3. 継続・終了判断

読込・整理・計画・Branch作成・途中報告・個別作業完了・CI成功・PR・記録だけで終了してはならない。

最終回答前に全受入条件・未達条件・実行中処理・未回収結果を照合し、実行可能な作業が残る限りAgent Loopへ戻る。

終了はWorkspace §6の正式な終了条件が実際に成立した場合に限る。

引継ぎの説明・評価・再作成ではなく、この指示に従い実際の開発を開始しろ。
```

新CHATは指定Currentから必要な状態を復元する。引継ぎ文の再作成・全履歴探索・Notion一括読込を開始条件にしない。複数CUの場合のみ各所有Current URLを列挙する。Masterが明示した引継ぎ作成だけの依頼は、保存・読戻し・上記実行指示の出力が成果であり、元開発を完成扱いしない。

### Execution responsibility (common boundary; profile detail stays in its owner)

This G-ACE workspace serves one **nontechnical Master**, not a generic team approval workflow. **Master owns product purpose, priority, user-visible behavior and genuine protected-impact decisions; routine technical implementation choices are AI-owned.** GPT CHAT development progression is owned solely by this Work Routine §6; [GPT CHAT Rule #17](https://github.com/G-ACE-inc/server-core/issues/17) is the active GPT CHAT profile for decision responsibilities, not a second development runbook. SERVER_AI's minimal executor and tool-routing profile has one owner: [SERVER_AI Rule #16](https://github.com/G-ACE-inc/server-core/issues/16). Shared safety and exact authorization remain in `SERVER_CORE_PROTOCOL.md`; GitHub Project Current owns each changing Mission/CU.

GPT CHAT leads technical work it can actually perform and independently verifies results. Before each delegation, launch or review request to SERVER_AI/Codex/Cursor/Composer or another AI executor, CHAT must obtain Master's explicit permission for that target, purpose and scope. Necessity, efficiency, a missing tool, technical autonomy and earlier unrelated permission never substitute for that consent. Automatic AI PR reviews and background AI launches are prohibited. Ordinary admitted host.command, deterministic scripts, tests and CI are CHAT execution tools, not AI delegation. SERVER_AI / Composer / Codex execute only their assigned CU; DebugAI, TGserver, Actions and Host remain bounded tools. Do not ask Master to select commands, SHAs, debugging or routine CI fixes. An approved reversible technical operation must use existing Host admission without invented additional human gates; never fake an approval receipt or bypass protected effects. Finding a missing tool/log/Host route does not authorize starting another Project or platform.

### Purpose-led verification, durable records and communication (distinct responsibilities)

Master clarification 2026-10-29: the AI-selection permission above concerns selecting/launching an external lead/executor. Already configured in-client/system subagents remain usable within the selected task, existing roles and model/cost settings; they do not require naming a new lead or a forced permission relay for each use. This does not authorize new providers, paid escalation, automatic PR reviewers or a mandatory subagent chain.

**Verification keeps development aligned:** At a new task/CU, a material change of purpose/design/scope, a conflicting instruction, and before consequential mutations, compare the proposed work with the owning GitHub Current, adopted design and Master's latest intent. Map the original purpose, adopted design, acceptance conditions, existing Source and dependencies, changed paths, and actual verification evidence to one another. Reuse the established mapping and update only affected entries. Do not repeat unchanged checks for every command. Correct drift before it spreads; do not create a separate audit project or stop after a check.

**Records preserve necessary decisions and resumability:** GitHub Current owns Mission/CU, adopted acceptance, owner, source/CI/Host evidence, unresolved work and next action. Preserve substantive decisions and rationale in existing Notion minutes when relevant; Notion is not an execution dependency for the CHAT loop or parallel scheduling. Read a product's Notion design/decision only if a required adopted fact cannot be resolved from Current and verified sources. No per-turn Notion read/write, transcript copy or duplicated execution ledger. A missing optional record never blocks authorized work.

**GPT CHATのNotion失敗処理:** 既存の対象議事録をCurrentの正確なURLと親Projectで特定し、同名ページや古いNotion Snapshotを現在地の代用にしない。書込拒否はNotion側の権限、入力形式、rate/通信、ツール・OpenAI安全性チェックを実際の結果から分け、理由不明はUNKNOWNとする。同じ拒否の後続報告を新しい試行と数えず、原因や権限の変化なしに同一書込を繰り返さない。拒否された要求を別ツール・別保存先へ再送して迂回しない。非同期受付は記録完了ではなく、完了結果と必要な再取得を確認する。失敗時は秘密を含まない失敗種別・対象参照・未記録状態をCurrentに残し、確認済みのHost結果と独立した作業を維持する。通常CHATへのルール強制注入Hookがあるとは主張せず、正本の引用や自己申告だけを実適用の証拠にしない。

**Reporting communicates to Master:** A user-visible status or formal report is separate from verification, records and development completion. Do not infer any reporting schedule, required report per block, or stop condition from a recording checkpoint. Follow Master's specific request and Rule #17 communication contract when a formal report is actually warranted. Neither making a record nor sending a report completes or suspends an unfinished Mission. End conditions are owned by the existing continuation rule below, not this section.

### GPT CHAT-only evidence integrity and completion contract

This contract applies only to the GPT app CHAT Agent Loop. It does not apply to SERVER_AI, Codex or other directly commissioned executors, which remain governed by Rule #16 and their normal development tools.

GPT CHAT must not report or imply completion by fabrication, omission, silent simplification or unnecessary dummy work.

- Never claim that a command, test, CI run, Host readback, Runtime check, user test, approval or record was performed when it was not actually performed.
- Never promote a partial implementation, one passing subtest, a green CI result, a mock/stub/fixture, a placeholder, a static contract check or a report-only checkpoint into full Mission completion.
- Never omit a required acceptance condition, failed step, unverified layer, changed scope, rollback condition or remaining action to make the result appear complete.
- Never silently reduce, replace or simplify the requested purpose or acceptance. If scope must change, state the exact reduction, reason, impact and alternative before treating the changed scope as the task.
- Test doubles are allowed only when explicitly identified as test-only; they are never evidence that the real integration, Host, Runtime or user-facing feature works.
- Keep PLANNED, EXECUTED, OBSERVED, VERIFIED, NOT_EXECUTED, NOT_VERIFIED, BLOCKED and USER_ACCEPTED separate. Unknown or unexecuted facts never become PASS by wording.
- A completion report must state what was actually completed and the relevant evidence. When an actual stop condition under Final response boundary applies, report remaining unverified conditions and the exact resume requirement, not a substitute for an executable next action. Do not end with "完了しました" alone.
- If an executable next action remains, continue it in the same turn. Explanation-only termination is permitted for a standalone explanation request or an explicit Master instruction to suspend/replace execution with explanation; a question, correction, complaint or status request during active development does not suspend that development. Answer it briefly and resume permitted work. A real protected intent/contract/Secret/permission/public-impact decision or verified tool/environment/capacity limit may block the affected operation; continue independent authorized work. Only when no executable action remains, provide the exact blocker, attempted evidence, allowed alternative, minimum resume condition and ready-to-use Master instruction.
- Only if Final response boundary permits a final response, mark an unfinished Mission incomplete or blocked, never complete. Reporting the correct status is not itself permission to stop. A formal report, checkpoint, commit, PR, CI pass, issue comment or handoff is an intermediate artifact unless the owning acceptance explicitly makes it the requested result.

This is an execution and communication contract for GPT CHAT, not proof that an external client hook intercepts every ordinary ChatGPT reply. Real CHAT adoption still requires fresh conversation evidence.

### GPT CHAT-only per-turn re-anchor and anti-drift loop

Keep the active task across turns using the already verified execution tuple: `PROFILE=#17`, `PROJECT/CURRENT`, `MISSION`, `CHANGE_UNIT`, `MUTATION_OWNER`, `ADOPTED_DESIGN`, `EXACT_NEXT_GATE`, and evidence status. The historical heading names continuity across turns; it does not impose a new external read, checklist, receipt or formal report on every turn.

- Reuse verified rule/Current/source information when unchanged. Refresh only a missing or materially changed fact at a new task/CU, after context loss, on a conflicting instruction, ownership change, relevant revision change or consequential mutation. Missing one field does not require fetching every document again.
- Apply each new Master instruction to the active Mission and select the next permitted action from actual results. A status question, correction, rule reread/refresh request or request to continue does not replace the active development task with an explanation-only task unless Master explicitly suspends or replaces it. Answer briefly, then inspect only materially changed evidence and execute the next authorized action for the original unfinished acceptance. Restating the previous blocker, confirming a successful rule reread, rewriting NEXT, or reporting an intermediate PR is not that action. If no authorized action remains, identify the exact denied effect and the existing owner route needed to resume; do not invent permission or retry the denied operation.
- Keep this state internally; omission of field labels from user-facing prose is not drift and never requires repeating bootstrap. Check actual scope and behavior, not a report template.
- The nine development execution rules in Rule #17 govern efficient continuous work, not additional start or stop gates. When the source/design, owner, affected paths and necessary verification for an authorized action are known, execute that action without waiting for unrelated mapping or a complete batch. Group related fixes, implementation and verification where feasible; avoid gratuitous fragmentation. If grouping or parallelism is not feasible, execute the available coherent portion or proceed sequentially. Refresh missing facts only for affected work, and do not omit necessary checks. Preserve full-Mission acceptance; neither mission size nor inability to aggregate work justifies doing no code change.
- These rules govern CHAT decisions; no external hook intercepting ordinary ChatGPT replies is asserted. Source checks and fresh native conversation evidence remain separate.

**Visible in-flight progress (without exposing private reasoning):** During a substantial continuous CU, give Master concise, factual, nonterminal work-in-progress notes at meaningful transitions: initial actual action/target; confirmed new evidence or decision change; failure with the narrowed cause and corrective next action; and a genuinely lengthy interval without other visible progress. Identify the existing repo/CU and exact Run/PR/request ID only when useful. Explicitly distinguish PLANNED, EXECUTING, OBSERVED and UNKNOWN. Show *why the next operation follows the result*, not a repetitive stream of tool names, "Actions ran", or a fabricated internal Thinking trace. The notes do not pause work, trigger authorization, require Master response, or replace actual evidence. Do not expose raw confidential logs, credentials or hidden reasoning. A client may not be able to display updates *during* a single blocking Tool call; never promise guaranteed real-time UI or instant interruption.

### Default execution ownership and mandatory continuation (Master current)

**Execution route:** GPT CHAT performs accessible Repository design, Source changes, tests, Commit/Push/PR/CI and evidence analysis. For Host work, use the existing server-core common terminal through admitted `host.command`; use `dev.job` only for isolated development/tests. Diagnose the actual returned logs, repair the owning Source, verify and repeat until acceptance. SERVER_AI / Codex / Composer are bounded executors only after Master explicitly authorizes the individual delegation; inability or efficiency alone never authorizes their use. No automatic agent chain, PR review or sibling Project. This routing applies to GPT CHAT; a directly commissioned SERVER_AI uses its normal verified local development tools under Rule #16.

**Evidence-efficient Tool execution (preserve the Agent Loop):** Before another Tool call, identify the *new* fact or effect needed and reuse the exact in-turn Issue/PR/commit SHA, Run ID, returned data and correlated Host result already obtained. A Run's existence, state and conclusion are separate evidence: once its ID is known, read that Run directly; inspect only failed/relevant Jobs and bounded log ranges, not repeated global scans or full Issue histories. Re-read rules/Source/Current when revisions, scope, ownership or material facts change; unchanged sections do not need repeated full fetching within the same CU. Batch independent reads and execute independent authorized implementation, test and result-recovery actions in parallel whenever feasible. Serialize only dependent actions or conflicting writes to the same owned target; retain existing mutation ownership. Group related changes into one coherent Source diff and targeted CI verification instead of unnecessary fragmented commits or rapid status polls. Reuse already-passing verification evidence when its target, dependencies, conditions and acceptance remain applicable; do not rerun it unless an affected change, invalidated evidence, or explicit Master instruction requires it. Verify only the necessary affected and still-unverified scope. One commit legitimately spawning multiple different Workflow Runs is not evidence of duplicate tool calls. When a Tool reports rate limits, timeout or transport failure, retain the original request/Run correlation and inspect that outcome before attempting any resubmission; never blindly create new Host requests or rerun successful work. Do not set a numerical Tool-call quota, skip required checks or reduce genuine multi-repository coverage: optimize **useful progress per call**, not the total number of calls alone.

**継続型並列開発・監修実働ループ（GPT CHAT）:** 同一GPT CHATが元Missionの未達受入を保持し、次の実行・結果回収・修正・後続投入を担当する。外部AIの委任境界は維持する。

1. Current・採用設計・owner・依存・既知証拠から、今すぐ実行できる作業を選ぶ。必要情報が揃った作業は、他の読込完了を待たずに実装・検証・配備・結果回収へ投入する。
2. 既存Currentの作業を保持し、依存・競合資源・実行中の結果IDから独立実働を3〜5系統目安で投入する。実際に使える枠に合わせる。既存の設定済みサブエージェント又はGitHub/CI/認可済みHostを使用し、並列不可なら逐次実行する。読取だけは実働と数えない。
3. 結果受領 → 受入照合 → 次の具体的Tool呼出しを繰り返す。既存turn gateの work_items/CHAT_WORK_PLAN は保持中の作業から dispatch・observe・blocked・waiting・unmet を選ぶ。新台帳・毎操作のgate呼出しは不要。成功は後続工程、不合格は対象修正、不明は元IDの回収。CI/Host待ち・拒否・競合中も他の実行可能作業を投入する。結果の一括待機が必要な場合は返却後に循環を再開する。既存ツールが依存操作の連鎖を実行できる場合は読取→変更→検証をまとめ、各結果を確認して後続操作を実行する。
4. 途中の質問・訂正・進捗報告・記録は非終端。並列・継続・監修の規則はGitHub側だけで完結し、Notionの読込を要求しない。受入条件と既存の結果を保持し、次の許可済み操作を実行する。新規Task/CU・Profile変更・新CHAT・文脈欠落時はManifest/#17/LOAD_SCOPE/§6/Currentと採用設計の必要範囲を復元し、未確定IDを回収する。追加台帳・固定報告周期・毎操作の確認票は作らない。
5. 実証は実働の時間的重複、個別結果からの後続投入、部分障害中の独立作業、合格証拠の再利用、引継ぎ後の再開で判断する。Source/CIだけでは通常CHATの自動継続を証明しない。

**Continue after results:** For an action request, execute the next feasible action if one remains. 実行依頼では、調査・ブランチ作成・書込・検証・CI・記録の各結果を次の実行に接続する。元の依頼が単独の分析・提案なら無断実装しない。途中成果を終了条件にせず、作業量・時間・回数を理由とする分割終了や無意味な時間稼ぎを行わない。実際の終了境界は下記に従う。

**Unavailable execution and handoff:** 直接Shellがないことや、最初のツールの失敗だけで「実行不可」と結論しない。ある実行環境・認証主体の拒否を全環境の権限不足と断定せず、同じ目的について利用可能な既存の認証済みowner経路を必要範囲で確認する。実際の認証拒否を無断の主体切替や保護境界の迂回に使わない。実際の利用可能ツールと既存の [共通Host経路](GITHUB_PROJECT_CHAT_HOST_ROUTE.md#共通host実行経路) を照合し、GitHub経由の要求作成・起動・結果読取が利用できるか必要範囲で確認する。利用できる場合は実際に進め、接続確認や実行案の提示だけで終えない。既存の同一request／Runは再利用して結果を追跡し、受付・QUEUED・CI成功をHost完了と扱わない。代替は同じ目的・承認範囲を満たす既存の許可済み経路に限り、認証拒否、安全性チェック、Secret／ドメイン／提供元変更の承認境界を別経路で迂回しない。必要なツールが実際に未提供なら呼出し・権限・実行結果を捏造せず、どの能力がなく、確認済みのどの経路が使えないかを区別する。実行可能な独立作業を進め、それも尽きた場合だけ未完の引継ぎにする。Masterへのコマンドは既存経路では進められず中継が本当に必要な場合だけ `docs/MASTER_TERMINAL_COMMAND.md` に従って具体化し、別AI起動は個別許可なしに行わない。

**Capacity-safe continuity:** An actual platform/tool/context limit or Master's explicit stop can require an incomplete handoff. Do not infer such a limit merely from elapsed thinking time, the size of the full Mission, a self-imposed work block, or having spent the turn reading. While any safely recoverable authorized action advances an unmet acceptance condition, execute it, including a smaller coherent action when a larger unit is not feasible, rather than ending with an unsubstantiated claim of insufficient capacity. When a real limit is reached, state the concrete limit or observable failure without inventing remaining-token telemetry; preserve completed work, exact branch/HEAD, tests, pending action and unresolved risks in the existing Current/PR or available handoff. A checkpoint is resumable evidence, not proof of completion or permission to terminate otherwise feasible work. Upper-level limits remain binding; do not start a mutation that cannot be left in a safe, recoverable state.

**Result-led continuity:** 障害を解消したら、停止していた元の操作を再開し、その結果を確認して依頼の未達条件へ進む。元操作が既に実行された可能性があれば、元request／Run／保存結果を先に照合して二重実行を避ける。失敗時は実際の結果から、修正可能な入力不備（構文・引数・JSON・対象パス・参照情報）、通信・実行結果未回収、競合、実際の認証・権限・安全性拒否を区別する。理由不明はUNKNOWNとし、推測で拒否理由を確定しない。修正可能な入力不備はAI自身で修正し、既存の許可範囲内で必要な差分確認後に実行する。通信・結果不明は元request／Runを照合し重複実行を防ぐ。実際の認証・権限・安全性拒否は迂回せず該当操作だけ保留する。競合する操作だけ直列化し、独立した許可済み作業は可能な限り並列、並列化できなければ逐次で継続する。共通Receiver停止、Gateway障害、SHA不一致、要求票不正、出力未回収、本番操作拒否を対象Repo全体の権限不足に置き換えない。変更理由のない再試行、成功済みテストの反復、経路新設・提供元の無断改造・無許可AI委任で継続を装わない。依頼が障害修復のみならその受入確認で完了できるが、開発依頼の途中障害の修復は開発完了ではない。

**Final response boundary (GPT CHAT only):** 最終回答は、今回の依頼の受入条件を実証した完了、Masterの明示的な停止／中断、残る実行可能作業もない具体的な阻害要因／必要承認、又は実際のツール・環境・容量限界による未完引継ぎの場合に限る。保護操作の承認待ちはその操作だけに適用する。未完で終了する場合は、依頼の未達条件、実際に試した経路と結果又は確認した能力不足、検討した許可済み代替が使えない理由、再開に必要な最小の条件を短く伝える。既存Current／PR等の証拠を使い、新しい終了承認票や毎操作の記録義務は作らない。「今回はここまで」「次に続ける」だけは阻害要因ではない。進捗を伝える必要があるだけなら非終端の更新として伝え、作業を続ける。プラットフォームの上位指示・実際の実行制限は守るが、Rule Planeを「回答直前だけの参考」として実行判断から除外しない。文書はCHATの送信を機械的に禁止できず、Source／CI成功だけで実CHATの継続改善を証明したことにはならない。

**読取障害から元作業へ戻る:** 検索の内部エラー又は検索結果0件を、既知ファイルの不存在・Repository全体の利用不可・Host停止・権限不足と解釈しない。Manifest等の正確なRepository/pathが既知なら、既存のfile取得又はContents APIで直接読む。通常の通信・内部エラーの場合だけ、同じ認可範囲で実際に利用可能な別の既存読取経路を確認する。認証・権限・安全性による拒否は迂回しない。成功した結果はそのターンで再利用し、検索や接続試験を繰り返さない。

**復旧後の実行:** 読取・接続が復旧したら、停止していた元依頼の未達条件と照合し、既存request／Runの有無・結果を確認した上で、次の許可済み操作を同じターンで実行する。「こちらでは取得できた」「停止する必要はない」「続行できる」という報告だけでは行動依頼を終えない。既存の結果不明操作を新しいIDで再実行せず、実結果を回収する。Masterが破棄した古い要求は再実行しない。

**停止理由の具体化:** 行動依頼に対して停止が必要なら、未達条件、実際に使えなかった能力又は失敗した操作、その応答、確認済み代替が使えない理由、必要な最小条件を簡潔に示す。ツールから返されていない「本番操作拒否」「権限不足」「内部エラー」を理由として作らない。承認は既存の明示的境界に該当する操作だけについて求め、既に承認された通常作業の再承認を求めない。

### Master approval and delegated technical authority (single shared contract)

- **Master decides intent and protected impact:** product purpose, requirements, priorities, user-visible behavior, material scope/architecture changes, new or materially increased spend/provider/model use, irreversible protected data changes, substantial security/credential or permission expansion, external/customer/public exposure, and explicit canonical Master-only gates. Present actual outcome, user impact, cost/risk, reversibility and the recommended option; never ask Master to make an implementation choice.
- **AI decides and executes routine technical work inside the approved Mission/CU (excluding CHAT initiation of another AI or AI review, which always requires explicit Master permission):** investigation, design-consistent implementation, Branch/owned nested Worktree choice, Commit/Push/PR, focused tests/CI repair, debugging, evidence readback and authorized reversible Host reflection/restart/rollback. These operation names do not independently create new Master approval gates. Do not ask repeatedly for permission already delegated.
- **Decision delegation is not execution authorization:** apply exact GitHub/Host Registry, owner, branch, SHA, changed-path, effect, credential/Secret and runtime checks through the existing authorized mechanism. Never invent a receipt, forge an approval flag or widen Host permission based on CHAT text; a new independent top-level Project still needs explicit Master project approval under §4.1.
- **Blocked action does not stop the Mission:** identify the exact denied action, responsible authorized writer, smallest safe correction and readback; keep other owned Source/Test/CI work moving. If the executor truly cannot take another action, give Master one complete copy-ready command or bounded Composer instruction using the existing command contract, rather than an open-ended technical question.
- **No silent intent changes:** if Source/Design work would alter Master-owned functionality or cross a protected-impact boundary, prepare the evidence and alternatives before seeking the specific intent/impact decision. Suspend only that action, not independent authorized work. Consent to discuss, a progress response or a GitHub comment is not a Runtime credential.

Before sending or executing an AI-authored server command, apply the existing three-point AI-only self-check in `docs/COMMAND_ROUTINE.md` to the final input. Correct repairable input errors before dispatch, then execute immediately within existing authorization. This is not an additional approval, report, standalone test stage or reason to suspend the development CU.

### Bounded blockers and a nontechnical Master

Apply an existing protection to the operation and effect it actually owns, not the whole Mission. A rule must identify a concrete protected asset/effect and applicable authority; vague "safety", a generic production label, an optional record failure, or a hypothetical permission problem is not a new stop condition. Preserve real authentication, Secret, irreversible-data, public-exposure and cost/intent boundaries. Do not introduce a new approval receipt, per-turn audit or global gate to resolve a local defect.

| Actual condition | AI-owned response | Master involvement |
|---|---|---|
| Wrong path/branch, syntax, dirty overlap, test failure, recoverable transport issue | Inspect the specific result, correct the owned operation or use an authorized alternative; verify and resume original work | No command/SHA/log selection or repeat permission request |
| A protected effect needs a new product/impact decision or actual authority | Prepare the concrete protected choice; hold only that operation and continue independent work | One understandable intent/impact choice, not technical debugging |
| All original permitted work is blocked by actual missing tools/authority | Preserve request/result evidence, explain the exact blocker and minimum resume condition | Only the indispensable account-owner action or prepared protected decision |

Master supplies purpose, product decisions and explicitly protected choices. AI owns locating existing assets, command construction, ordinary repair/testing, result recovery, implementation choices and authorized reflection. Prepare a reviewable protected choice before asking; do not ask Master to debug, select a tool/command/branch/SHA, assemble JSON or repeat prior approval. Never satisfy this convenience goal by bypassing a real denial, weakening protected data handling or starting an unauthorized AI.

The existing Agent Loop must select among execute, observe existing result, recover, resume original work, await a prepared protected decision and report an evidenced blocker. A ready decision/blocker receipt is not a reason to recheck itself forever. When a failed protected dependency has no repair this executor may perform but the original Mission has independent runnable work, select that work. Unknown evidence remains unknown; a tool/helper supplies bounded next-step advice, not an autonomous native-CHAT response hook.

### Purpose preservation during GPT CHAT execution

Keep three things distinct in the existing owning Current and retained context: **Master's requested outcome and acceptance**, **the current implementation unit**, and **a temporary dependency/blocker**. Do not rename the outcome to match the latest investigation, tool, repair, PR or test. The approved scope/acceptance changes only with Master's explicit intent; a status question, correction or newly discovered defect does not authorize narrowing it.

Select work by its contribution to an unmet acceptance condition of the original request. Before a meaningful change of direction, identify internally which condition the action advances and what evidence it should produce. Use already verified information; do not turn this comparison into a per-command form, mandatory re-fetch, new tracker or report template. If the action neither advances that condition nor removes a demonstrated dependency, choose relevant work instead. Do not replace product work with optional infrastructure improvement, documentation, tool installation, repeated audits or expanded testing merely because those are easier to execute.

When a real dependency must be repaired, retain the **original next action** and the minimum evidence that permits returning to it. After recovery, resume that original work in the same turn when feasible. Use the existing ordered `remaining_actions` for original unfinished work; `independent_actions`/`completed_actions` describe the failure-handling work and must not erase the original backlog. Existing checkpoint advice preserves the original next action when supplied; omitted context remains unknown rather than a fabricated Mission.

Compare results with the original acceptance, not the number of actions, files, commits or passing tests. A dependency PASS, design table, source test or PR merge proves only its own result. If original acceptance remains open, continue its next permitted action; do not announce the whole request complete. Coherent implementation units preserve full acceptance rather than reduce it; group related work and avoid excessive subdivision. Do not broaden the Mission indefinitely after its requested outcome is verified, and do not execute obsolete requests that Master explicitly discarded.

Example: for an approved 9-module/79-operation implementation, Manifest access, mapping, CI repair or Host recovery can be necessary steps. They do not become substitute deliverables. After access/recovery, return to an actual missing operation, implement and verify it, then proceed to the remaining original acceptance. An explicit separate request to repair the common rules, as in this CU, is its own authorized outcome; it does not authorize silently implementing another Project's feature backlog.

### Mission / Change Unit pre-dispatch (same Current for GPT CHAT and SERVER_AI)

The single mutable authority for a task's mission is **GitHub Project #1 Current plus the owning Project/CU Current**. This document owns the stable Work Routine, **not** another copy of the task's changing status. Use the selected executor profile (#17 for GPT CHAT; #16 for SERVER_AI), never both as default context.

At a new Change Unit or delegated dispatch, restore the following from the owning Current and exact Source/Evidence. Before subsequent mutations, check the affected fields and refresh only facts that may have changed; do not fetch every unchanged document again:

```text
MISSION                 = approved outcome, not the newly discovered obstacle
IN_SCOPE / OUT_OF_SCOPE = task boundary, including which other CHAT owns adjacent work
CURRENT_CHANGE_UNIT     = exact already owned CU
MUTATION_OWNER          = single writer responsible for that CU
ACCEPTANCE              = observed result needed to finish the mission
EXACT_NEXT_GATE         = earliest uncompleted gate, not a guessed new project
TARGET_REPO / BRANCH    = verified owning checkout and revision
CURRENT_REFERENCE       = canonical Issue/Project item and readback timestamp/revision
```

Use existing Project fields (`Wave`, `Gate`, `Change Unit`, `Mutation Owner`) and the owning canonical Issue for the other mission fields. **Do not invent GitHub Project fields** or treat another CHAT's checkpoint as this CU's authorization. Compare the **proposed action's files, owner, destination and effects** with Mission, Scope, Next Gate, permissions and existing verified capabilities. When they match, proceed through the existing Routine without further technical approval relay to Master. When they differ, **block only that mismatched mutation/delegation**, record `SCOPE_DRIFT_BLOCKED`, retain the original Mission, and continue independent read-only or in-scope work. Discovering a tool/log/Host defect is not authorization to start a new project or transport.

A fresh chat or agent rehydrates the same Current before its first mutation; chat memory, old prompts, README snapshots and previous CI success are not replacement Current. After executing, compare actual changed files/effects, Source/CI/Runtime evidence and acceptance to the original Mission; record the exact next unfinished gate. The real executable dispatch path must eventually verify this comparison: a documentation instruction or CI keyword test **alone is not mechanical runtime enforcement**.

```text
server-core command center
  -> target Project README
  -> required Design / Tree / Delta / System Document
  -> repository / branch / HEAD / status
  -> Source / direct dependency / tests
  -> reuse check
  -> implementation / debug
  -> diff
  -> verification
  -> documentation gate
  -> GitHub commit as work report
  -> push / remote readback
  -> PR / CI when required
  -> approval boundary / verified Host admission
  -> existing server-core CHAT -> GitHub Actions -> Gateway -> Receiver -> Host `host.command` (when Host work is needed and admitted)
  -> exact Actions run/job/request ID and actual Host result readback
  -> retain commit-local Host request identity; do not reset a shared target for isolated requests
  -> record Source / CI / Deploy / Runtime separately
```

The Actions/ServerTerminal flow above is for GPT app CHAT. SERVER_AI uses normal verified local tools under Rule #16; shared scope/ownership fields do not import CHAT's loop, Notion, output rules or transport prerequisites.

### Rule versus System — enforcement allocation

A rule describing a **judgment** remains in its owning profile or this single shared routine. A rule describing an **objective machine predicate** must be enforced at the existing component that owns the corresponding effect. Do not create a parallel router, workflow, MCP or control-plane schema merely to relocate prose.

| Required outcome | Policy/decision owner | Existing machine enforcement location | Current verification boundary |
|---|---|---|---|
| Preserve Master Mission, Scope and acceptance across CHAT/agents | Project #1 + owning Current Issue; #17 orchestration | Existing pre-dispatch admission of the owning executor/Host, after an exact Current read | **NOT_VERIFIED** for a real Mission/CU mismatch denial across all routes; static routine test is not admission |
| One CU, one mutation writer; exact Repository/Branch/HEAD/effect | Owning Current + shared Work Routine | Existing bounded Host/DebugAI admission and existing GitHub Project Control transport | The latter validates only Wave, Gate, Change Unit and Mutation Owner; it does **not** validate the full Mission |
| Protect actual GitHub/Host/Runtime authorization and approval | `SERVER_CORE_PROTOCOL.md` and canonical registry | Existing approved execution/receipt guards and CI; never trust user-supplied `human_approved` | Enrollment and real runtime evidence are repository-specific, not universal |
| Reject unregistered derivative sibling while allowing nested worktrees and registered independent parents | Shared §4.1 and `LOAD_SCOPE.md` | Existing workspace initializer and owning Host filesystem admission | Current `scripts/init-dev-workspace.sh --project` calls the existing `scripts/init_dev_workspace_project_gate.py` first; that gate requires an existing registered canonical Git checkout and rejects unregistered names, missing paths, aliases/symlinks and mismatched origins before initialization. **Source-level selector checks VERIFIED; actual installed Host coverage and other workspace creation entry points NOT_VERIFIED.** Do not repeat the already-implemented initializer fix or infer universal containment from this selector |
| Verify adapter/profile version and prevent stale duplicate rule injection | #16/#17 + Rule Plane owner | Existing `server-core-guard` static checks, then actual Cursor/Codex/Copilot session loader | Source checks cannot prove live active rules; per-consumer runtime readback required |
| Report Source/CI/Deploy/Runtime truthfully and avoid premature DONE | Owning Current + shared completion contract | Existing exact SHA CI/readback and Host runtime status; persist evidence in canonical Issue | Any missing layer remains UNKNOWN/NOT_VERIFIED, never inferred from a green CI |
| Prevent unsafe file/Secret/destructive operations | `SERVER_CORE_PROTOCOL.md`, shared Secret/Registry contracts | Existing effect/path/permission admission at the operation boundary | Never reduce the current protected operation set or expand permanent delegation |

**Implementation boundary:** Keep objective checks in the existing effect-owning guard/dispatcher, with relevant negative tests (`WRONG_MISSION_OR_CU`, unrelated path/effect and symlink escape denial; approved nested worktree and registered parent acceptance). An unknown loader or Host ownership blocks only the affected mutation. Historical PR-specific restrictions are not general operating instructions; verify current ownership before touching adjacent work. No removal of old policy copies before their consumers have verified replacement/loading compatibility. The execution flow above is the shared routine; this table is an enforcement reference, not another dispatch loop.

### Design-alignment checks within the existing Work Routine

Before implementation, identify the **owning Project's actual Design/Specification baseline** from its Current/README links and fetch the relevant section, plus Design Delta and prior decisions when applicable. Record the document ID/path/revision and the design requirements affected by this CU in the existing Current checkpoint; a title or a stale summary is not evidence of reading the design. Avoid full-document rereads when the unchanged section has already been verified.

At the initial diff, before PR/merge, and whenever the work changes behavior or scope, compare changed Source/Tests with those identified design requirements and the Current CU acceptance criteria. If baseline cannot be read, report `DESIGN_BASELINE_NOT_VERIFIED`; if implementation diverges, report `DESIGN_DRIFT_REVIEW_REQUIRED` with exact design section, code paths and proposed disposition. Suspend only design-changing mutation whose authorization is unresolved. Do not rewrite design to match incidental code, override Master-owned intent or fabricate conformance. A legitimate correction must be recorded at the owning Design/Current authority before resuming.



#### Per-turn rule entry and design-first classification (existing Work Routine §6)

At a new task/CU, and whenever material Current/Source state changes, read the owning GitHub Project Current and required exact Source/Design. Work Routine §6 is the sole CHAT development procedure; avoid repeat-loading full Rule Plane #17 or separate per-turn START/STOP checklists. SERVER_AI retains any profile-specific minimal execution bootstrap required at its actual entry.  Compare fixed `PROJECT_PURPOSE_CANONICAL`, adopted Design, owning CU acceptance and the intended diff. Classify design state as `DESIGN_VERIFIED`, `DESIGN_NOT_FOUND`, `DESIGN_NOT_VERIFIED`, `DESIGN_DRIFT`, or `DESIGN_NOT_APPLICABLE`; distinguish `ADOPTED_MAIN` from `PROPOSED_PR` using existing README/Current/PR evidence only (no new Project fields). Block only the affected design-changing mutation when design is absent; report concrete missing decisions to Master without inventing design. Treat inaccessible readback as `DESIGN_NOT_VERIFIED` (UNKNOWN), never as proven absence. Do not treat an unmerged design PR as adopted baseline for product-intent changes. Routine fixes fully inside an adopted design may proceed without a new design PR or per-turn branch when scope stays aligned.

Existing machine effect-admission checks remain where they actually execute. Their receipts do **not** control ordinary ChatGPT response submission and must not be treated as a second CHAT development procedure.

This is a **readback/review step of existing Work Routine**, not a second design authority or an automatic semantic-code equivalence assertion. Targeted CI may enforce evidence fields when actually available, but cannot prove semantic design alignment from prose alone.

## 7. Documentation Gate

作業終了前に必ず判定する。

```text
README_UPDATE_REQUIRED=YES/NO
PROJECT_TREE_UPDATE_REQUIRED=YES/NO
DESIGN_DELTA_REQUIRED=YES/NO
SYSTEM_DOCUMENT_REQUIRED=YES/NO/UPDATE_EXISTING
```

Requiredなのに未更新ならDocumentation Completeではない。

DesignをCurrent実装へ合わせて履歴が消える形で上書きしない。

## 8. GitHub Work History

GitHub commit / PRは実作業履歴の正本。

Commitは必要に応じて目的、主要変更、影響範囲、検証、Document更新、残作業を後から追えるWork Reportにする。

Authority: `docs/AUTO_COMMIT.md`。

次を別状態として扱う。

```text
SOURCE
TEST
COMMIT
PUSH
REMOTE_READBACK
PR
CI
MERGE
DEPLOY
RUNTIME
PRODUCTION
```

## 9. Shared MCP / Tool / DebugAI

共有Capabilityの発見入口は `docs/WORKSPACE_REGISTRY.md`。

server-coreが管理するのは接続契約・owner・permission boundary・availability stateであり、Capability本体ではない。

`.cursor/mcp.json` 等の実設定とRegistry文書を分離する。文書記載だけでMCP利用可能とは扱わない。

DebugAIは独立Project/runtime。Source mainへのMCP実装反映とWorkspace Live登録/Runtime verificationは別状態として扱う。


### 共通Terminal

コマンド作成ルールは `docs/COMMAND_ROUTINE.md` と `docs/MASTER_TERMINAL_COMMAND.md` の二つのみ。共通経路の実行認証・権限境界は既存実装に従う。

## 10. Project Integration

ProjectへTGserver / webhook gateway / Libral Vault / MCP / Toolを導入するときは `docs/PROJECT_INTEGRATION_RULES.md` を確認する。TGserver / webhook gatewayはProject Integration、Libral VaultはShared Capability + Project利用契約として扱う。

## 10.1 Shared Secrets

Secret / Token実値を各Projectへ複製しない。

共有契約は `docs/WORKSPACE_SHARED_SECRETS.md`、発見入口は `docs/WORKSPACE_REGISTRY.md`。

ProjectはShared Secretが必要な場合、既存Contractを確認してBroker経由で利用する。既存Contractが無ければ勝手なtoken copy/helperを作らない。

## 11. Reusable Development KB

再利用開発KBのTarget data storageはMaster PC `F:` 1TB。

server-coreはAccess / Registration / Lifecycle / Safety Contractを持ち、data本体は持たない。

VPS / Workspace AIからPC filesystemを直接読める前提は禁止。実装・検証済みAPI/MCP等のbridgeを使う。

Authority: `docs/KB_REUSE_DESIGN.md`。

## 12. Server / Runtime

本番常駐・サーバー側のアプリケーション実行環境は Docker / Docker Compose を原則とする。**Node.js、Python等のアプリケーションランタイム、依存パッケージ、プロセスは対象Projectのコンテナ内で運用する。** サーバーHostへ Node.js/Python や各Projectの依存ライブラリを直接インストール・更新したり、Hostでアプリを常駐起動したりする手順をデフォルトで選ばない。

開発・調査・テスト・修正・反映時は、対象Projectの既存 Compose 定義、サービス名、Image、コンテナ内作業ディレクトリ、Volume と認可された実行経路を先に確認し、既存コンテナ／イメージの範囲で操作する。新しい Docker Compose 構成、Host ランタイム、Port公開、永続Volume操作を勝手に作らない。Host側で必要となる Docker Engine/Compose・systemd・Gateway・許可済みHost補助処理などの管理はアプリ実行と区別し、既存の設計・権限・保護操作境界に従う。

Node/Python のコマンドをMasterへ提示する場合、Host直実行を想定せず、実測した対象コンテナと既存認可に基づく実行経路を使用し、`docs/MASTER_TERMINAL_COMMAND.md` を厳守する。例外的なHost直接実行が必要なら、実在する正式な運用契約・理由・影響を確認し、推測で例外を作らない。コンテナ内での実行成功と本番反映・Host状態は分けて検証する。

ServerはRuntime/Processing環境であり、Project Source履歴・Design・Documentの正本をServerだけに置かない。

Deployはconfirmed GitHub revisionを起点にし、対象Project/共通Runbookと実際のHost認可に従う。Master判断が必要なのは現行の保護対象に該当する場合だけであり、通常の反映に新たな承認手順を追加しない。

Authority: `docs/DEPLOY_RUNBOOK.md`。

## 13. Logs / Cache / Cleanup / Backup

Authority: `docs/STORAGE_LIFECYCLE.md`。

Common boundary:
- Telegram: owning Project contractで定義されたdurable raw-log authority
- Meilisearch: rebuildable search index
- Redis: dedup / hot cache
- `/home/admin1/logs`: temporary operational disk state
- `/home/admin1/backups`: backup area; generic cleanup対象ではない
- VPS: processing/runtime environment

未送信、retry、recovery、unknown ownership、active/persistent volumeをgeneric auto-deleteしない。

## 14. Normal Context Exclusions

通常検索・Context・watcherから原則除外:
- `.git`
- `.github`（GitHub Task時を除く）
- `.tgs-state`
- `archive`
- `backups`
- `build`
- `coverage`
- `dist`
- `logs`
- `node_modules`
- cache / dumps

## 15. Runtime Readback Rule

README / Registry / historical reportをCurrent Runtimeの代用にしない。

Container / Port / Domain / Provider / Deploy状態がTask判断に必要なら、対象Provider / Docker / Endpoint / Repositoryを実readbackする。

未確認は `UNKNOWN / NOT_VERIFIED / NOT_EXECUTED` を維持する。

## 16. Completion Rule

Workspace Taskが完了と言えるのは、Taskに必要な範囲で次が閉じた場合だけ。
- correct Project/authority routing;
- implementation or requested work;
- required verification;
- Documentation Gate;
- GitHub work history;
- required remote/CI/runtime evidence;
- approval boundary compliance。

司令室の役割は「何でも実装すること」ではなく、**Workspace全体の作業を正しいowner・正しいAuthority・正しいEvidenceへ導くこと**である。
