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

**単一Agent Loop（GPT CHAT・再開時の実行遷移）:** 通常CHATの実行依頼は回答作成ではなく、次の認可済みTool操作を選ぶ状態遷移として扱う。Rule #17の絶対遵守9項目は以下の5状態に直接適用する。正本・Currentの読込や計画は準備であり、実行可能な未達作業がある場合は未完了報告へ遷移しない。通常CHATは既存connectorを直接使い、Python helperやgateの呼出しを開始条件にしない。

| 状態 | 判断基準（Rule #17） | 今ある結果から次に行う既存Tool操作と遷移 |
|---|---|---|
| RESTORE | ①確実なマッピング・②過剰再確認禁止 | 新規CHAT・文脈欠落・変更時のみ、Manifest/#17/§6と元案件Current・採用設計・現行Branch/HEAD・未達受入・実行中IDを並列で必要差分だけ取得する。同一CHATで確認済みの規則・証拠は再取得せず再利用し、直ちにREADYへ進む。 |
| READY | ③最大並列化・⑧過剰細分化禁止 | Current/Sourceと変更範囲が確定したら、同一ターン内で対象Sourceの書込・検証・元ID回収Toolを実際に呼ぶ（例：`create_tree/create_commit/update_ref`、`create_pull_request`、認可済みHost要求）。現行Branch/HEADで関連変更をまとめ、新Branchが必要なら作成→変更を連鎖する。独立した実働は3〜5系統目安で並列投入し、並列不可なら逐次実行する。読取のみは実働ではない。 |
| OBSERVE | ④過剰検証禁止・⑨合格検証の繰り返し禁止 | Source書込後は差分読戻し・必要テスト・PR/CIへ進む。CI/Host受付後は元Run/Request IDの結果を直接回収し、有効な合格証拠を再利用する。個別結果から空いた実行枠へ後続のREADYを即投入し、不合格・不明はRECOVER、全受入確認はACCEPTへ進む。 |
| RECOVER | ⑤障害対応効率化 | 入力不備・通信・競合・実際の認証/権限/安全性拒否を区別する。修正可能な不備は直して実行し、結果不明（UNKNOWN）は対象資源だけ予約して元IDで回収し二重実行しない。検索失敗・0件は不存在や権限不足とみなさず既知pathを直接取得する。影響を受けない独立READYを並行継続し、復旧後は元操作へ戻る。 |
| ACCEPT | ⑥目的すり替え禁止・⑦未完成中断禁止 | 元Missionと全受入条件を照合する。実行可能な未達があればREADY、未回収結果があればOBSERVE/RECOVERへ戻す。下記の正式な終了条件が実証された場合だけSTOPする。 |

⑥は全状態で適用する。読取APIだけを呼んだ事実は書込不能の証拠ではない。書込操作が見えなければ既存Toolを探索し、認可済み操作があれば実行する。**回答直前チェック（Pre-Stop Gate）:** 最終回答を出す前に（1）実行可能なREADY作業が残っていないか（2）観測可能なRUNNING/UNKNOWN IDや並行できる独立作業が残っていないか（3）正式なSTOP理由5種（完了実証／Master中断／Master専用判断／全作業阻害＋証拠／実際の実行制限）のいずれかが成立しているかを確認し、未成立なら回答せず次のToolを呼ぶ。途中報告は非終端であり、終了判定は本節のFinal response boundaryのみ。

**適用範囲（Master clarification 2026-10-17）:** 本節のAgent Loop、会話の継続・報告、Notionの参照・議事録記録はGPTアプリのチャットで開発を進めるオーケストレーターのみに適用する。Cursor AI、Codex、SERVER_AI等のサーバー実行主体はRule #16、対象Current、共通の権限・Secret・GitHub作業履歴の境界に従い通常の開発機能を使用する。

**Gserver Userbot live-test protection (Master approved 2026-11-12):** Every Gserver AI using the resident Telegram Userbot must follow [USERBOT_TEST_SAFETY.md](USERBOT_TEST_SAFETY.md). GPT CHAT must dispatch live tests via the existing admitted Host route to the allowlisted resident-service IPC only; no temporary stop for standalone testing, second shared-session client, logout or forced reauth. Master clarified 2026-11-13: a normal controlled restart needed for maintenance/code activation is permitted when the existing authorized session is preserved with no phone/OTP/re-enrollment, under the safeguards in the shared Userbot safety file. Check pre/post live service and authorization without exposing session contents. Missing IPC or end-state proof is BLOCKED/NOT_VERIFIED, not PASS. This is an effect-specific shared safety rule, not an added SERVER_AI CHAT loop.

### GitHub Current参照によるCHAT引継ぎ

引継ぎ作成依頼では、既存の所有Current（Issue又は正式なPR checkpoint）をSource/CI/Runtimeの実証と照合し、変更された事実、未達受入、Owner/CU、Branch/PR/HEAD、実行中ID、次の具体的Tool操作だけを保存・読戻しする。採用設計・詳細仕様・有効な証拠は正確な参照先を保持し全文を転記しない。新規台帳・引継ぎ専用Issue・重複Currentは作らない。

引継ぎ出力には以下の固定実行指示を保持する（Current URLだけを渡す形式にしない）。案件状態は所有Currentの直接URLで参照し、EXACT_NEXT_GATEから最初の具体的Tool操作を一行で記入する（対象ファイル/PR又は元Run IDと操作）。保存できなかった再開必須の事実のみ短く追記する。

```text
#開発モード

適用Profile：GPT_CHAT
前CHATの元目的・全受入条件・採用設計・実装計画を維持し、完成まで開発を継続しろ。
Current：［所有Currentの直接URL］
最初の実働：［Currentの具体的な対象ファイル・PR又は元Run IDと、実行する書込／検証／結果回収Tool操作］

1. 初回復元（1バッチ並列）：未確認の場合のみ [Manifest](https://github.com/G-ACE-inc/server-core/blob/main/operations/github-project-rule-plane.json)・[Rule #17](https://github.com/G-ACE-inc/server-core/issues/17)・[Workspace §6](https://github.com/G-ACE-inc/server-core/blob/main/docs/G_ACE_WORKSPACE.md#6-development-routine) と上記Currentを1回で並列取得し、絶対遵守9項目と単一5状態ループ（RESTORE→READY→OBSERVE→RECOVER→ACCEPT）を適用する。同一CHATで確認済みの正本は再取得しない。
2. 即時実働：Current・現行Branch/HEAD・採用設計・対象Sourceを照合したら、同一ターン内で「最初の実働」を実Toolで実行する。読込・計画・状態報告だけで終了しない。
3. 継続並列化：同一GPT CHAT自身が独立した実装・検証・配備・結果回収を3〜5系統目安で並列投入し、並列不可なら逐次実行する。個別結果から空き枠へ後続Toolを投入し、障害・承認待ちは該当操作だけに限定する。
4. 終了境界：最終回答前に未達受入・実行中ID・未回収結果を照合し、実行可能作業が残る限りREADYへ戻る。終了は§6の正式な終了条件が成立した場合のみ。外部AI委任と保護操作の既存承認境界を維持する。
```

新CHATは指定Currentから必要な差分だけを復元し、引継ぎ文の再作成・全履歴探索・Notion一括読込を開始条件にしない。複数CUの場合のみ各所有Current URLを列挙する。Masterが明示した引継ぎ作成だけの依頼は保存・読戻し・上記出力が成果であり、元開発を完成扱いしない。

### Execution responsibility (common boundary; profile detail stays in its owner)

This workspace serves one **nontechnical Master**. **Master owns product purpose, requirements, priorities, user-visible behavior and genuine protected-impact decisions** (material scope/architecture changes, new or materially increased spend/provider/model use, irreversible protected data changes, substantial security/credential/permission expansion, external/public exposure, and canonical Master-only gates). Present actual outcome, user impact, cost/risk, reversibility and the recommended option; never ask Master to select commands, SHAs, branches, logs or routine CI repairs.

**AI owns routine technical work inside the approved Mission/CU:** investigation, design-consistent implementation, Branch/owned nested Worktree choice, Commit/Push/PR, focused tests/CI repair, debugging, evidence readback and authorized reversible Host reflection/restart/rollback. These routine operations do not create new Master approval gates. Decision delegation is not execution authorization: real GitHub/Host Registry, owner, branch, SHA, changed-path, Secret and runtime admissions remain independently enforced; never forge approval or widen Host permission from CHAT text. A new independent top-level Project still requires explicit Master approval under §4.1.

**External AI delegation vs configured subagents:** GPT CHAT leads accessible GitHub design/Source/tests/PR/CI and admitted Host `host.command` (`dev.job` for isolated tests). Before each delegation, launch or review request to SERVER_AI/Codex/Cursor/Composer or another external AI executor, CHAT must obtain Master's explicit permission for that target, purpose and scope; necessity, efficiency or prior unrelated permission never substitute. Automatic AI PR reviews and background AI launches are prohibited. Already configured in-client/system subagents remain usable within the selected task, existing roles and model/cost settings without per-use permission relays or forced chains. Before sending an AI-authored server command, apply the three-point self-check in `docs/COMMAND_ROUTINE.md` and fix repairable input errors immediately.

**Records and Notion boundary:** GitHub Current owns Mission/CU, adopted acceptance, owner, source/CI/Host evidence, unresolved work and next action. Notion is not an execution dependency for the CHAT loop or parallel scheduling; read product Notion decisions only when an adopted fact cannot be resolved from Current and verified sources, and record substantive decisions/rationale in the exact owning Notion minutes URL when relevant. Classify Notion failures by actual result (permission/input/transport/safety/UNKNOWN), never bypass refusals or retry unchanged writes, verify async completion, record non-secret state in Current and continue independent work.

### GPT CHAT-only evidence integrity and completion contract

Keep PLANNED, EXECUTED, OBSERVED, VERIFIED, NOT_EXECUTED, NOT_VERIFIED, BLOCKED and USER_ACCEPTED distinct. Report actual effects, failed/unverified conditions and evidence; test doubles and CI prove only their tested scope. Preserve the original acceptance, rollback conditions and Master-approved scope. Reporting the correct status is not itself permission to stop.

### GPT CHAT-only per-turn re-anchor and anti-drift loop

Retain PROFILE, owning Current, MISSION, CHANGE_UNIT, MUTATION_OWNER, ADOPTED_DESIGN, EXACT_NEXT_GATE and evidence in context. Refresh only changed or missing facts; do not re-fetch unchanged rules or files within the same CHAT. A question, correction, complaint, status or rule reread/refresh request retains the active execution task unless Master expressly suspends or replaces it. Answer briefly and resume. Standalone explanation requests remain explanation-only.

**Visible in-flight progress:** Communicate material progress, evidence and failures concisely without ending execution or exposing confidential data or private reasoning. Do not impose a report/checkpoint per operation.

### Default execution ownership and mandatory continuation (Master current)

**Continue after results:** For an action request, execute the next feasible action if one remains. 状態遷移の出力は次のTool呼出し又は正式なSTOPであり、途中報告ではない。A new numbered CU is not required merely because its last PR merged when original acceptance remains open; resume the same CU/branch/PR or open the next coherent change unit. Distinguish GitHub-only remote edits from Host filesystem mutations under §4.2 (verify Host canonical parent/worktree only for affected Host operations, not for a remote-only edit).

**Evidence-efficient Tool execution:** Before each Tool call, identify the new fact or effect needed and reuse verified Issue/PR/SHA, Run ID and correlated Host results already in context. Once a Run ID is known, read that Run and its relevant failed Jobs/bounded logs directly; never repeat global scans or full Issue histories. Batch independent reads and parallelize independent authorized implementation, tests and result recovery; serialize only conflicting writes to the same owned resource. Group related changes into one coherent diff and targeted CI; reuse still-valid passing verification evidence. On timeout/rate-limit/transport error, retain the original request/Run ID and inspect its actual outcome before any resubmission; never replay UNKNOWN writes.

**Unavailable execution, bounded blockers and purpose preservation:** Discover the existing authorized connector or [common Host route](GITHUB_PROJECT_CHAT_HOST_ROUTE.md#共通host実行経路) before concluding inability; lack of direct Shell or a first failure is not global inability. Scope protections strictly to the affected operation/resource — vague "safety", optional record failure, Receiver/Gateway outage, SHA mismatch or a single denied protected step never blocks unrelated ready work. Keep **original Mission/acceptance**, **current implementation unit**, and **temporary dependency/blocker** distinct; after repairing a dependency or reading back a failed search via known repo/path, resume the original unmet acceptance in the same turn (preserving ordered `remaining_actions` / `work_items`). A dependency fix, design table, commit, PR or green CI is an intermediate checkpoint unless explicitly requested as the sole deliverable.

| Actual condition | AI-owned response | Master involvement |
|---|---|---|
| Wrong path/branch, syntax, dirty overlap, test failure, recoverable transport issue | Inspect the specific result, repair the owned operation or use an authorized alternative; verify and resume original work | None |
| Protected effect requiring product/impact decision or actual authority | Prepare the concrete protected choice with evidence; hold only that operation and continue independent work | One understandable intent/impact choice |
| All permitted work blocked by verified missing tools/authority | Preserve request/result evidence, state the exact blocker, failed alternatives and minimum resume condition (`docs/MASTER_TERMINAL_COMMAND.md` only if Master command is indispensable) | Only the indispensable account-owner action or prepared decision |

**Capacity-safe continuity:** An actual platform/tool/context limit or Master's explicit stop can require an incomplete handoff. Do not infer such a limit merely from elapsed thinking time, the size of the full Mission, a self-imposed work block, or having spent the turn reading. While any safely recoverable authorized action advances an unmet acceptance condition, execute it (including a smaller coherent unit if needed). When a real limit is reached, state the concrete observable limit without inventing telemetry and preserve completed work, branch/HEAD, pending IDs and next action in the existing Current/PR.

**Final response boundary (GPT CHAT only):** 最終回答は（1）受入条件を実証した完了（2）Masterの明示的な停止／中断（3）残る実行可能作業もない具体的な阻害要因／準備済みのMaster専用判断（4）実際のツール・環境・容量限界による未完引継ぎ、のいずれかが成立した場合に限る。未完終了時は未達条件、試行経路と実結果又は確認した能力不足、許可済み代替が使えない理由、最小再開条件を簡潔に示す。「今回はここまで」「次に続ける」だけは阻害要因ではない。文書はCHATの送信を機械的に禁止できず、Source／CI成功やhelper回帰だけで通常CHATの実動継続を証明したことにはならない。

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
