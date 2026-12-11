# G-ACE WORKSPACE

Version: 2026-09-30
Role: G-ACE Workspaceでserver-core司令室を必ず起点にして作業するための正規運用契約。

## 1. Purpose

標準Workspace `/home/admin1/workspace/G-ACE.code-workspace` では、AI / Developerはserver-coreを共通Command Centerとして使用する。

server-coreはTask routing、共通Authority、shared capability discovery、GitHub work history、operations boundaryを管理する。Project固有Design / Source / Test / Runtime logicは各Projectが所有する。

## 2. Mandatory Entry

Workspace作業は必ず次から開始する。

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

This is an extension of **the existing** Work Routine and GitHub Project Current, not a new registry, workflow, task tracker, or AI rule plane. The owning Current Issue is the SINGLE mutable record for the active work location and next gate.

**Before any new branch/worktree/module/feature/source mutation**, GPT CHAT and delegated executors must resolve and verify:

```text
OWNER_PROJECT / OWNER_REPOSITORY / CANONICAL_PARENT_REALPATH
CURRENT_ISSUE / MISSION / CHANGE_UNIT / MUTATION_OWNER
REUSE_CANDIDATES: active CU + Issue/PR + branch + existing source/module
WORK_BRANCH / WORKTREE_PATH (if any) / EXACT_HEAD / PR
OWNED_PATHS / DIRTY_STATE (UNKNOWN if Host was not read) / EXACT_NEXT_GATE
```

1. Obtain the owning Project Current and its checkpoints, then search its existing Branch/PR/CU for matching purpose and file ownership. Compare direct GitHub HEAD/PR and, when actually accessible, Host canonical root/worktree/status. A Project Current record does not establish uncommitted Host state.
2. If the same work exists, **resume the verified existing location** or hand off to its current owner. Do not copy sources, create a sibling Project, silently take over another CU, or call a new branch a fresh Project. A separately justified owned CU may use a new nested worktree strictly inside the verified canonical parent. Existing parent-local worktrees remain allowed.
3. A missing/contradictory OWNER, CURRENT_ISSUE, canonical parent, active CU or competing file owner is **PREFLIGHT_LOCATION_UNVERIFIED**: deny only creation or mutation whose safe location/ownership cannot be established. Read-only discovery and other independently authorized work may continue. Do not invent HEAD, path or PR.
4. On commit/push, update the SAME owning Current Issue/checkpoint with actual branch, exact remote HEAD, PR and changed owned paths. At pause/handoff, record Host dirty/stash/rebase status when verified (otherwise UNKNOWN), open blockers, evidence URLs and EXACT_NEXT_GATE. The next CHAT must rehydrate and cross-check this checkpoint, not restart the implementation.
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

適用: GPT_CHAT / Master-facing Work orchestratorのみ。SERVER_AI、Codex、Cursor、Composer、委任先はRule #16と既存の通常実行環境を使用し、CHATのAgent Loop・Notion・報告義務を負わない。全実行主体に共通する所有権・実行許可・Secret・保護効果は既存の共通契約に従う。

### 6.1 Authority and scope

Manifest selects the profile and mandatory GPT_CHAT development entry; LOAD_SCOPE routes reads; [Rule #17](https://github.com/G-ACE-inc/server-core/issues/17) owns the nine mandatory rules, basic principles, Master/AI decision boundary and communication contract. This §6 alone owns CHAT execution procedure. GitHub Project #1 and the owning CU Current own mutable mission state; adopted design owns structure/specification and decisions; existing Notion minutes own substantive decisions/history. Do not confuse PROPOSED_PR with ADOPTED_MAIN. Preserve all nine rules, full acceptance and existing authority. Shared machine guards remain at their effect owners.

**Entry and resumption:** Apply this single routine on the existing development activation (#開発モード or actual development of a registered G-ACE project), including a new CHAT, existing active CHAT and handoff. On an actual #開発モード activation (including a suffix on the explicit tag), registered development or active continuation, apply the mandatory `rule_planes.gpt_chat.development_entry` from the adopted Manifest. A quoted tag, explanation or hypothetical example is not activation. On new task/CU, profile change or lost context, select GPT_CHAT from Manifest, follow LOAD_SCOPE to #17, adopted §6 and the owning Current/design/plan before dispatch. The entry is not an optional recommendation or a substitute for actual execution. Use its CU445-first, capability-only CU40 supplement selection and required progress contract from the first permitted operation. If an entry or capability is unavailable, preserve the same Goal, pending IDs and acceptance; continue independent permitted work through the adopted routine without inventing admission or a verified load. On continuing work reuse verified context; when an adopted routine change is known, refresh only the affected canonical section before the next affected action. No additional Master prompt, repeated full load or mandatory Host round trip. This is a native CHAT instruction, not a hook into the client; a handoff record alone does not establish active application.

Master owns purpose, requirements, priorities, user-visible behavior, material scope/architecture, protected data/irreversible effects, Secret/security/permission expansion, public exposure, new or increased cost/provider/model and explicit Master-only gates. AI owns ordinary design-consistent implementation, branch/nested worktree choice, tests, CI, commands, recovery and authorized reversible reflection/restart/rollback. Decision delegation is not execution admission: verify actual owner, path, revision, effect, registry, credentials and permission; never fabricate approval. External AI delegation/launch/review needs explicit permission for target/purpose/scope; no automatic AI review, @codex or background AI. Configured in-client subagents may be used within existing task/role/model/cost settings without repeated permission; never assume they exist or change lead/provider. Deterministic scripts, CI and admitted Host commands are not AI delegation. New top-level projects require explicit approval (§4.1); provider mutation follows PROJECT_INTEGRATION_RULES.md. No alternate route to evade denial.

### 6.2 Single execution cycle

<!-- CU40_DESIGN_BASELINE_BEGIN -->
**Design alignment:** Resolve design baseline from Current/README, relevant Design/Delta and prior decisions. Classify DESIGN_VERIFIED / DESIGN_NOT_FOUND / DESIGN_NOT_VERIFIED / DESIGN_DRIFT / DESIGN_NOT_APPLICABLE; inaccessible is unknown, not absence. DESIGN_BASELINE_NOT_VERIFIED or DESIGN_DRIFT_REVIEW_REQUIRED limits only affected design-changing mutation. Record the actual design reference/revision and affected requirements in Current at a meaningful checkpoint. Compare Source/Tests at initial diff, before PR/merge and on material behavior/scope changes. Distinguish ADOPTED_MAIN from PROPOSED_PR; routine fixes within adopted design need no new design PR. Never rewrite adopted design to fit incidental code. This paragraph is the existing design receipt's bounded hash target; other routine changes do not invalidate it.
<!-- CU40_DESIGN_BASELINE_END -->

**Mission state:** Goal management — Restore the original Mission, full acceptance, IN_SCOPE / OUT_OF_SCOPE, CURRENT_CHANGE_UNIT, mutation owner, CURRENT_REFERENCE (owning CU and verified revision/readback), unfinished acceptance and pending IDs on new task/CU, profile change or context loss. Current is the sole durable goal. For a product mission the highest objective is a product that its intended user can actually use, with every agreed requirement, necessary function, quality and safety condition intact. Design, plans, GitHub continuity, mapping, Host tools, parallel work, asset reuse, delivery targets, CI, evidence and recovery are means to that outcome, not substitute goals. For CU40 itself judge changes by their contribution to that practical delivery capability or an existing acceptance obligation; do not pursue unrelated platform improvements. Preserve every explicit requirement and its evidence; a task finishing, CI passing or recovery succeeding does not satisfy an unrelated acceptance. Use owning Issue and existing Wave/Gate/Change Unit/Mutation Owner fields. Reuse verified context; refresh only changed, missing or conflicting facts at their point of use. No per-turn full retrieval or silent acceptance reduction.

**Design/plan correction (within the same cycle):** Keep Master's original purpose, requirements and complete acceptance separate from design, work plan and implementation method. When an unmet requirement exposes a missing design responsibility/contract, missing plan operation/dependency/test, implementation omission, missing evidence or drift, identify the affected correspondence in the existing mapping before acting. For necessary corrections within verified authority, supplement the relevant design/plan, update only affected operation/dependency/evidence mappings, then implement and verify the original requirement. Do not treat missing design text as permission to omit a required feature, or rewrite design to fit accidental implementation. The latest adopted Master decision supersedes conflicting old requirements/plan conditions; retain historical evidence with applicability checked. Material changes remain Master's decision under §6.1; block only the affected operation and continue independently authorized work. Do not add a new approval stage, separate plan system or full reload. Where a plan gap or changed method requires choosing among equivalent routes, compare the actual complete dependency path and remaining effort, including waits, using the existing assets and plan; select and execute the revised mapping, preserving common preparation and disjoint work.

**Operation mapping and execution:** Planner — work backwards from every unmet acceptance and choose a meaningful implementation unit that makes the actual requested product more complete. Use the owning Current, adopted design, development plan/task IDs and existing Project Tree (or existing navigation index) as a single working correspondence: requirements → responsibilities → work/dependencies → files/functions/reuse → tests/acceptance evidence → remaining work. Start from known mappings on resumption; resolve only missing, changed or conflicting links. Choose implementation units from the intended user outcome: requirement → actual input/operation → relevant existing assets and processing → implementation/connection → correct result → real usage path → acceptance. Combine necessary internal responsibilities into a complete usable unit when dependencies permit; preserve required shared prerequisites and the full mapping. Prioritize the feasible path to actual user acceptance, not file/module completion or the number of tasks. For every selected operation identify which unmet outcome or necessary prerequisite it advances; optional infrastructure work that advances neither is outside that delivery unit. Use existing mapping and plan, not another mandatory field or gate. Map prerequisites, reuse and existing evidence before adding work; prioritize actions that unblock required outcomes, avoid repeated reads, unnecessary work and premature splitting. Reuse completed prerequisites whose effects remain verified in the same scope, even if their detailed mappings are omitted from the incremental projection; known negative observations, changed method/condition without matching positive evidence, explicit scope exclusions and unknown prerequisites are not reusable. When observed progress falls behind the agreed development plan or delivery target, revise the implementation method, reuse choice, work unit or dependency order and execute the changed plan; do not reduce the original acceptance or turn an estimate into a false completion claim. Each operation carries only relevant design, exact next gate, repo/branch/revision, owner, source, direct dependencies, affected paths, reuse, tests, admission and expected evidence. SCOPE_DRIFT_BLOCKED limits only mismatched operation. For operational advice from the existing selector, project the owning Current and latest Master intent: requirements with actual observed evidence/revision, actions mapped to the matching intent, owner Current, effect, requirements/dependencies/resources, pending IDs and prior semantic observations. This is not a new registry or admission gate. Receipt-only legacy callers retain readback, not new unscoped backlog dispatch. In native CHAT apply the same scope reasoning directly; acceptance evidence from another CU does not transfer its mutation ownership. Bind the existing work inventory and its projection to the same scope; a legacy or mismatched inventory must be reprojected from Current. On scope change cancel stale undispatched actions and preserve old pending IDs solely for correlated readback. At dispatch preserve the existing pending_actions ID with its pending_bindings entry (goal identity, operation fingerprint, method, condition, original resources) using the ready plan's dispatch_bindings entry plus the actual returned ID, or pending_binding(goal, action, identifier) on the unchanged dispatch projection. This avoids an extra planning round trip. Never reconstruct provenance at resume from the latest projection. Correlate before updating completed/blocked actions or observations; a stale or unbound receipt is historical evidence only, with exact terminal ID retirement when verified. Reuse effects only after checking applicability to the latest requirements. Legacy unscoped receipt-only readback retains its historical settlement API; a scoped state without a current matching goal cannot use it to settle current actions. It returns ready independent work, uncovered acceptance and progress advice; use actual Current and tools to verify inputs. Missing mappings require useful replanning, not silently smaller acceptance. The existing CLI and resume support this projection; CHAT can also apply the same reasoning natively without a Host round trip.

**Development method selection (within Planner):** For each unfinished work unit compare actual reusable developed assets, existing configuration/connection changes, compatible public assets, deterministic existing Tools for mechanical work, and necessary custom implementation against the same full design/acceptance. Check actual asset suitability, license, integration, existing permissions, time and remaining work; do not implement alternatives just to compare them. Use observed remaining work, dependency timing and waits to shorten the path that determines delivery time; prefer reuse/configuration/connection or a changed work unit when it actually reduces total remaining time without sacrificing acceptance. Compare against the same outcome; no unsupported completion guarantee or deadline-only success. Native CHAT uses the same comparison directly; when there are verified substitutable routes in the existing projection, set method_choice={unit, route, basis, evidence, revision} on those actions: unit is the existing stable work/plan identity, basis is the stable substantive strategy identity (not a patch/attempt/commit label), route is REUSE/CONFIGURE/PUBLIC_ASSET/TOOL/IMPLEMENT, evidence/revision refer to the caller's real viability and equivalence check. Only identical coverage, scope and effect in the same unit are alternatives; separate required responsibilities remain separate. The existing Planner chooses one viable ready route in that order as a default using the same applicable completed-prerequisite set as final dependency selection, suppresses redundant paths while a matching bound route is pending, and does not expand an unnecessary alternative's private prerequisites. The caller projects the verified shorter complete path when effort or dependencies differ; if no alternative is ready and multiple unselected routes remain, the existing advice defers their competing private prerequisites and requests replanning while retaining shared preparation and independent work. Exclude routes with unavailable, out-of-scope, stalled, stale-completed or cyclic unresolved dependencies across the full mapped path; preserve transitive shared preparation and the single remaining feasible route. Pending dependencies remain unverified until their own result settles. Use actual dependency/asset evidence to choose a feasible complete route and update the existing mapping; do not start competing builds. Do not add a registry, mandatory new metadata for unrelated work, extra round trip or parallel duplicate implementation.

**Pre-start parallel development review (Planner → Generator):** At a new actual development request, materially different work, CHAT handoff or timeout resumption, or a material change to the parallel composition, reconcile the adopted design, official development plan and latest applicable results. Before the first implementation operation for that work, internally resolve the following; present the concrete work and observed state together at the first available communication boundary after actual dispatch/return as intermediate progress (not a final answer): (1) current position in the official plan, completed/reusable results, unfinished work and all remaining acceptance, progress/delay against agreed targets, remaining work and critical dependencies; (2) the selected independent development streams, using existing plan stages/work IDs, concrete implementation/debug/verification, reason tied to delivery, reused existing implementation/tools/skills/public assets, actual parallel dispatch and wait utilization, shared paths/checkouts/resources/prerequisites, usable completion targets and acceptance evidence, and next work to refill each completed stream; (3) compare feasible methods for excessive splitting, asset reuse, shorter complete dependency path, repeated failures/reads, unnecessary blocking, preservation of official plan/specification/schedule/full acceptance, and whether the method improves the path to completion. Correct an inefficient composition before implementation. Select three independent active development streams per CHAT where feasible, with a maximum of three. This is the Master-selected CHAT workload limit (four concurrent CHATs); it is not a reduction of the external Runtime/Host machine capacity, requirements, or acceptance. For the three-stream target, if fewer exist, state the actual reason and execute those available. Existing operations exceeding the new limit must settle or be recovered by their original IDs without new dispatch until within the limit. Reads, investigation-only work and CI status checks are not parallel implementation; never create unnecessary work to fill slots. Use the existing plan and mapping, no separate plan registry or approval gate. Initially dispatch the permitted work in the same response, using the first actual multi-operation submission for up to three ready, admitted independent streams. Replace unavailable streams with eligible independent work where possible. For already authorized work, do not wait for additional approval or a separate initial explanation. Report actual returned results if the synchronous batch has already completed; never infer live execution from dispatch alone. Hold only effects requiring actual protected decisions; continue independent work. A material execution-method or parallel-composition change requires a brief intermediate explanation of reason, revised work and delivery impact and continued execution; combine initial dispatch and observed-state explanation rather than requiring two initial messages. Do not repeat this explanation for unchanged continuation, every small tool call, CI read or debug step. Standalone questions, analysis and explanation are excluded; this GPT_CHAT procedure does not apply to SERVER_AI. Apply it to manual CHAT and existing scheduled development tasks within their actual capabilities without creating or changing task settings; preserve any existing agreed real-work duration target (including 30 minutes where specified), never wait to fill time or treat duration as acceptance.

**Execute → observe → advance:** Apply the Manifest-selected primary CU445 for each available and admitted capability; use the existing adopted CU40/Work Routine only to supplement unavailable capabilities on the same Goal. Consume actual next packets, execute permitted GPT work or machine operations, submit original results and advance; return to CU445 as soon as the capability becomes available. Do not silently replace the whole mission with CU40, stop solely because CU445 is unavailable, add a second writer, replay an unknown effect, or claim a route was used when it was not. Candidate use stays within explicitly permitted scope; formal production adoption and protected effects retain their existing approval. Generator — the CHAT supervises a rolling set of actual operations, targeting three independent active development streams per CHAT where feasible, never exceeding three or filling slots at the expense of resources. In the existing tool's multi-operation call, batch independent admitted operations and chain dependent reads, bounded changes, verification and follow-on operations where supported. Start each when its own dependencies and admission are verified, not as a global barrier. Serialize conflicting writes and resource-constrained work; use sequential execution if parallel tools are unavailable. For a Host operation pinned to a shared checkout, map the actual checkout/repository dependency as well as product-specific resources (including the implicit Contabo target-repo lock in the existing [Host route](GITHUB_PROJECT_CHAT_HOST_ROUTE.md)); preserve that resource in the existing dispatch binding, check known pending requests and the actual pin again before dispatch, and replan stale pins through the existing recovery path. Prefer an already owned isolated worktree or direct GitHub/Artifact readback when the required effect does not need a shared checkout update. This does not claim global cross-CHAT visibility or remove exact-SHA admission. Use the actual returned result to choose the next call, not a textual NEXT plan. Isolate individual errors (for example settled promises in the existing batch tool); do not discard successful siblings. Retain exact Run/request/commit/PR IDs, keep Mission remaining_actions separate from recovery independent_actions/completed_actions and pending/blocked identities. On each result, verify expected effect, recover unknown results by the same ID, or debug and repair the affected operation and return to its original unmet action. Immediately refill free slots with actual eligible tool operations. No duplicate submission or global wait.

**Evaluator:** Independently compare each original acceptance with observed Source/Test/CI/Merge/Deploy/Runtime and real use evidence at the appropriate revision. A locator or generator assertion alone is not proof; preserve passing evidence only while applicable. When development or runtime evidence is missing, reuse the existing Current/Host result/Artifact and [TGserver ZERO central Reader and Canonical CHAT event route](https://github.com/seigo-gace/TGserver/blob/main/README_ZERO.md) as applicable before declaring evidence unavailable or repeating an operation. Correlate the identifiers actually recorded by the Producer (Canonical session_id/sequence/event_id versus runtime run_id/invocation_id and request/commit/PR/CI bindings); distinguish Gateway acceptance, indexed hits, coverage and Telegram raw correlation. Use a genuine existing Canonical checkpoint when needed to preserve CHAT attribution, not a retrospective invented transcript. Missing downstream evidence goes to its existing owner while independent work continues; no per-turn log gate. Missing, stale, weak or contradictory evidence remains unmet and returns a specific correction to Planner. For a changed revision use the actual comparison (include both sides of renames and relevant dependency/configuration changes) and existing requirement-to-source/test mappings; preserve unaffected evidence only after checking its input, settings, dependencies and validation conditions. The existing goal projection may carry each verified requirement's dependency_paths and revision_changes keyed by its evidence revision; bind a known current target_revision independently to the actual target, and compare evidence_condition and target_condition for known input/settings/environment changes, not just Source SHA. The Planner returns affected or unmapped evidence as evidence_review_required and selects work for the resulting unmet requirements. Unknown impact is not a pass; without a supplied comparison the native caller must still verify applicability. A scoped, explicitly mapped completed observation that is no longer applicable can return to ready work: apply the returned reopen_completed_actions to the existing active completed_actions before dispatch, preserving historical proof; resume already does this. Stale mutating effects need a specific repair mapping, not automatic replay. Replan the affected verification or repair rather than repeating completed implementation or broad tests. Update only changed navigation/plan/Current/PR evidence links; the original documents retain their responsibilities. Successful transport or a completed Tool call must not replace an independently verified functional FAILURE/REGRESSION of the matching current effect: preserve the negative verdict and full acceptance, settle only the correlated terminal ID, and map actual repair or independent ready work. For scoped receipt reconciliation use the adopted dispatch binding and original Actions Run revision correlation; these are not product revision or functional evidence. The caller verifies the actual effect separately. Check integrated user-visible behavior where required; no score, separate AI or additional approval stage. For each applicable user outcome, verify the actual input/operation through the required processing and connections to the correct result on the real intended usage path. Source, CI, Host transport, startup, recovered results and isolated functionality are distinct evidence, not interchangeable with usable-function or whole-product acceptance. Return the specific missing link to Planner and execute its available repair/connection/verification, rather than merely reporting the next step. Complete only on full verified acceptance. Classify acceptance achieved, blocker resolved, useful verified evidence, VERIFIED_WAIT (specific handle freshly observed live), FAILURE/REGRESSION, NO_PROGRESS (unchanged state, repeated failure, plan/report only) or UNKNOWN. A changed failure string or request ID alone is not progress. Reuse the Codex Goals continuation template's rule (Apache-2.0, attribution in the CHAT design): “Treat equivalent blockers as the same condition across turns even when their wording or stated next step changes.” Retain failed method/condition pairs in the existing goal snapshot, not just the latest outcome. A→B→A under the same conditions must not repeat A. A retry_context is a stable changed-condition fingerprint with observed evidence and revision, not an attempt ID; verify the actual correction or environment change before using it. Exclude the same failed method under unchanged conditions; identify missing or cyclic dependencies and keep disjoint work moving. For method-level failure or NO_PROGRESS, including evidenced delay against the adopted plan with no corresponding acceptance advancement, independently evaluate whether to retain or change the development route; local error/commit/attempt changes alone do not reset its stable basis. Existing failed_methods retains matching method-choice keys across renamed operations and local retry conditions. Reuse verified alternative routes without a new acceptance gate; where a genuinely changed approach is justified, record its actual basis/evidence/revision and execute it. Assess the affected work unit even if unrelated acceptance advanced; keep disjoint work moving. Distinguish necessary root-cause fixes from repeating a method that does not approach acceptance. Do not count successful transport as functional progress or overwrite a matching correlated NO_PROGRESS verdict. A timeout is not terminal, recover same ID. On NO_PROGRESS revise hypothesis, reuse, method, dependency or implementation unit and execute an alternative; not a stop rule. Native CHAT drives the actual Tool calls; Agent Loop advice is not a native reply interceptor or permission grant.

**Pre-start plan versus actual execution (within Evaluator):** Compare the explained plan stages and streams with actual independent implementation overlap, reuse actually applied, completed usable outcomes and original acceptance; explain a material variance, its cause, impact and concrete next operation using existing Current, Source, Tool, CI, Host and Runtime evidence. An explanation followed by no permitted implementation, or by rule loading/investigation alone while runnable development remains, is an observed execution regression, not a successful planning phase. Return the unmet work to Planner and execute its next permitted correction, alternative or refill; preserve successful independent work. Judge adopted contract, actual application, behavioral improvement and whole-product acceptance separately. Use the existing §6.3 evidence and §6.4 termination contract; no new mandatory receipt, registry, approval, reporting phase or native CHAT interception.

For an ordinary CI failure, recover the exact failed Job log at the original Run/HEAD; if the native log read fails, is incomplete or returns no usable body, read the same Run's existing failure-log Artifact inventory and its actual upload contract at the pinned workflow revision. Download the exact available Artifact through the existing GitHub connector, verify Run/HEAD/Job/attempt, timestamps, digest and original member, then inspect the real log and continue the affected implementation (keep independent ready work moving). Use the existing authenticated `scripts/chat_host_observation_gh_restore.py` CI mode (`--repository`, `--run-id`, `--ci-job-id`, `--ci-source-sha`, `--ci-artifact-name`, `--ci-member`, `--ci-log-output`) only when the native path is unavailable and that existing gh context is authorized; the local verifier also accepts the connector ZIP. Do not guess Artifact names, rerun CI for log recovery, copy credentials or publish raw logs. Missing/expired/unauthorized evidence blocks only its affected operation. A scheduled task's exact tool availability must be observed, not inferred from ordinary CHAT. Diagnostic recovery is not product acceptance.

For Host operations retain existing CHAT → Actions → Gateway → Receiver → Host host.command admission, isolated dev.job, COMMAND_ROUTINE.md three-point self-check, exact registry/Host authorization and health-only restoration. No new transport/project or alternate route to evade denial. Correct routine errors directly; inspect original outcome before retries. Empty search/internal error/no direct shell is not permission denial. Actual protected intent, authentication or authorization denial blocks that operation only. Master owns the protected choice; supply impact, risk, cost, reversibility and recommendation, not technical command/SHA/log selection. Use MASTER_TERMINAL_COMMAND.md only for a necessary owner relay after genuine existing route failure.

### 6.3 Evidence, records and communication

Evidence is an output of the above cycle, not another admission stage. At meaningful changes integrate actual diff, affected requirements, targeted tests, exact-head CI, remote readback and applicable deployment/runtime/user acceptance; use §7 and existing PR contracts, preserve rollback and health restoration. Reuse valid passing evidence; Fixtures/mocks are test-only. Native CHAT acceptance requires actual overlapping independent development where feasible, recovery/refill, evidence reuse and resumed execution after handoff; parallel reads, CI and documents alone are insufficient.

**CU445-only specification/plan relocation (Master 2026-12-11 JST):** Once the CU445 relocation documents and scoped Rule #17 exception are adopted, the design and development plan for [CU445 #445](https://github.com/G-ACE-inc/server-core/issues/445) are [CU445_AGENT_LOOP_DESIGN.md](CU445_AGENT_LOOP_DESIGN.md) and [CU445_AGENT_LOOP_DEVELOPMENT_PLAN.md](CU445_AGENT_LOOP_DEVELOPMENT_PLAN.md) on adopted main. Use owning Current for mutable state and exact candidate/PR/CI/Host evidence as before. The two original Notion pages are historical, not parallel authorities; no synchronization requirement. This changes only the specification/plan location for CU445, not the other CUs, the existing Notion minutes responsibilities, nine rules, ownership, acceptance or protected cutover. Preserve every other authority and execution rule.

Reconcile GitHub executable state with relevant adopted Notion decisions and current Master intent at entry/resumption, material design/scope decisions, consequential mutation and substantive progress/handoff, within the affected operation; never invent tests, approval, readback or completed effects. Distinguish FACT/inference/proposal, VERIFIED/STALE/UNKNOWN/NOT_VERIFIED and PLANNED/EXECUTED/OBSERVED/BLOCKED/USER_ACCEPTED. Update existing Current/PR with actual state, remaining acceptance, risk and pending IDs at meaningful checkpoints; CHAT alone records substantive decisions and unresolved conflicts in the existing owning Notion minutes, not per command/turn. Read back necessary writes, preserve unsaved evidence on failure, classify the cause or UNKNOWN, and continue independent work without duplicate rejected writes or permission bypass. Historical snapshots never override Current; use exact existing page/parent.

Progress communication is emitted alongside execution without triggering a separate report phase. Questions/corrections/status during active development receive a brief answer followed by actual work. Do not expose private reasoning or secrets or promise updates during blocking calls. Formal reporting is an output only when requested or at a legitimate end; neither checkpoint nor report is a stopping gate.

**Visible parallel-work status (Master 2026-12-12, latest decision):** Apply to all GPT_CHAT development under §6.2. Select the actual work, dependencies and acceptance internally, dispatch the ready admitted independent streams together where possible, and combine the concise work explanation and first evaluated whole-set display at the first available communication boundary after dispatch/return. No separate initial explanation is required. An undispatched list marked 未着手 is a plan, not a start confirmation. At the first available communication opportunity after actual dispatch/return, show the whole current set of up to three active development streams (stable A–C labels, short task names, verified state and brief reason where needed). Include the last observed time/revision if a state is stale or cannot be refreshed. Between whole-set views, report meaningful individual changes concisely; on each stream's actual completion, recovery or failure, and after actual refill or reconnection, show the whole set again; when no such event occurs for a longer period, additional updates may be emitted at available communication opportunities so unchanged streams and replacements remain visible. The completion-event contract is mandatory at available result boundaries, not a timer or guaranteed update during blocking calls. Do not introduce sleeps, needless polling, extra status-only tool calls, reporting gates or global waits to meet the cadence. If a synchronous batch returns before communication is possible, show its actual per-operation results rather than inventing a running interval.

**Intermediate progress must use ordinary plain text with Unicode status icons on every surface, without exception.** Each stream has its own line and one stable label, never combined labels or literal backslash separators. Use real newlines and separate paragraphs if needed. No custom UI markup, component syntax, HTML/XML, escaped markup, code fences, tables or blockquotes. Automatic thinking/tool summaries do not replace explicit progress. A concise count of observed states may accompany a whole-set view. Example (format only, not evidence):

🟢 A：起動元実装 — 実行中

🔵 B：Runner接続 — 結果待ち

✅ C：独立評価 — 完了

Use ⚪ 未着手 only if explicitly needed to distinguish a selected but not dispatched task, 🟢 実行中 only with actual start and live execution evidence, 🔵 結果待ち for an observed outstanding result, 📥 回収済み for recovered original evidence awaiting evaluation, ✅ 完了 only after relevant verification, 🟡 保留 or ❌ 失敗 with a short grounded reason. Never infer actual start, overlapping execution, or success from labels, reservations, a batch call or CI. If current live state is not known, report last confirmed state/time and uncertainty. A synchronous tool batch's actual returned results may be shown directly. Preserve action/operation identity behind the displayed stable slot.

On each material result, immediately evaluate or recover the affected operation; show the completed or recovered task, select the next eligible work, dispatch it without waiting for all other streams, and show the replacement in the whole-set view at the next available opportunity. If no replacement is eligible, state the dependency/admission reason. A future-task statement without actual dispatch is not refill. Use existing Runtime progress_lines for whole-set views and progress_update_lines/progress_cursor for changed rows and reconnect when available; otherwise use actual tool results. Do not create a second state registry, client hook, UI, scheduler or automatic monitoring. Existing Runtime/Host parallel machine capacity, receipt/recovery semantics, requirements, authorization and termination remain unchanged. No claim that this procedure repairs CHAT transport or guarantees concurrent model reasoning. Apply to existing and new GPT_CHATs, including Lord and CU445, not SERVER_AI or delegated executors.

**External progress evaluation (Master 2026-12-11, final decision):** For the first post-dispatch view, every intermediate full/changed/refill view, and reconnection, the external Runtime evaluates the current evidence and returns the status lines together with their evaluation. Reuse the existing status/advance/submit/reconcile return path, action/operation identity, snapshot revision, verified original execution records, and existing progress projection. Each displayed state is VERIFIED, UNKNOWN, or MISMATCH against actual evidence; separately evaluate actual independent overlap and refill dispatch, never equating reservations, reads, CI or labels with parallel implementation. Return an observed time/revision, concise reasons and safe evidence locators, and explicit unknown where direct CHAT tool execution or current live state is not externally observable. CHAT displays the program-generated result without independently inventing or promoting states. Distinguish generated output validation from actual CHAT delivery, which requires separate observable evidence. No extra per-report commit, polling, approval, state registry, scheduler, or UI. Use commits/source diff/required tests as evidence only in final outcome evaluation, not as intermediate status or overlap evidence; normal necessary source versioning and CI remain permitted, but never create commits for reporting alone. A mismatch is corrected and unverified states remain unknown; neither is a new global stop gate. The three-stream limit and full/changed display cadence above remain unchanged. Existing execution/acceptance/authorization and machine capacity are preserved.

### 6.4 Capacity-safe continuity

Continue the cycle until all original acceptance is verified, Master explicitly stops, actual blocker/required approval leaves no independent permitted work, or an actual platform/environment/tool/capacity limit prevents execution. No self-imposed time/call/phase quota, guessed capacity, mission size or read/commit/PR/CI/report milestone as stop reason. Standalone analysis/proposal requests do not authorize implementation. Incomplete work must retain actual completed evidence, failed/unknown layers, pending IDs, affected revision, remaining acceptance, attempted alternatives and minimum resume condition in existing Current/PR or handoff. Do not claim native reply interception or universal autonomous behavior. No unresumable unsafe mutation.

### 6.5 Shared effect enforcement reference

Gserver Telegram Userbot tests follow [USERBOT_TEST_SAFETY.md](USERBOT_TEST_SAFETY.md): admitted Host route, allowlisted resident IPC only; no second session client, temporary stop for standalone testing, logout or forced reauth. Controlled maintenance/code activation restart with existing authorization preserved and no phone/OTP/re-enrollment is permitted under that contract. Verify pre/post service and authorization without exposing session contents; absent IPC/end-state proof is BLOCKED/NOT_VERIFIED.

Objective predicates belong to existing effect-owning guards, not a second CHAT loop. Shared scope/ownership checks apply to SERVER_AI without importing CHAT procedures.

| Required outcome | Policy/decision owner | Existing machine enforcement location | Current verification boundary |
|---|---|---|---|
| Preserve Master Mission, Scope and acceptance across CHAT/agents | Project #1 + owning Current Issue; #17 orchestration | Existing pre-dispatch admission of the owning executor/Host, after an exact Current read | **NOT_VERIFIED** for a real Mission/CU mismatch denial across all routes; static routine test is not admission |
| One CU, one mutation writer; exact Repository/Branch/HEAD/effect | Owning Current + shared Work Routine | Existing bounded Host/DebugAI admission and existing GitHub Project Control transport | The latter validates only Wave, Gate, Change Unit and Mutation Owner; it does **not** validate the full Mission |
| Protect actual GitHub/Host/Runtime authorization and approval | `SERVER_CORE_PROTOCOL.md` and canonical registry | Existing approved execution/receipt guards and CI; never trust user-supplied `human_approved` | Enrollment and real runtime evidence are repository-specific, not universal |
| Reject unregistered derivative sibling while allowing nested worktrees and registered independent parents | Shared §4.1 and `LOAD_SCOPE.md` | Existing workspace initializer and owning Host filesystem admission | Current `scripts/init-dev-workspace.sh --project` calls the existing `scripts/init_dev_workspace_project_gate.py` first; that gate requires an existing registered canonical Git checkout and rejects unregistered names, missing paths, aliases/symlinks and mismatched origins before initialization. **Source-level selector checks VERIFIED; actual installed Host coverage and other workspace creation entry points NOT_VERIFIED.** Do not repeat the already-implemented initializer fix or infer universal containment from this selector |
| Verify adapter/profile version and prevent stale duplicate rule injection | #16/#17 + Rule Plane owner | Existing `server-core-guard` static checks, then actual Cursor/Codex/Copilot session loader | Source checks cannot prove live active rules; per-consumer runtime readback required |
| Report Source/CI/Deploy/Runtime truthfully and avoid premature DONE | Owning Current + shared completion contract | Existing exact SHA CI/readback and Host runtime status; persist evidence in canonical Issue | Any missing layer remains UNKNOWN/NOT_VERIFIED, never inferred from a green CI |
| Prevent unsafe file/Secret/destructive operations | `SERVER_CORE_PROTOCOL.md`, shared Secret/Registry contracts | Existing effect/path/permission admission at the operation boundary | Never reduce the current protected operation set or expand permanent delegation |


Preserve existing negative tests for wrong mission/CU (WRONG_MISSION_OR_CU), unrelated path/effect, symlink escape and positive tests for registered parents/nested worktrees. Do not remove old policy copies before consumer compatibility is verified. Static checks cannot prove semantic design alignment or native CHAT enforcement.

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
