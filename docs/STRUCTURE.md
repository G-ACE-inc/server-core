# SERVER CORE STRUCTURE

Version: 2026-09-30
Role: `/home/admin1/server-core` のProject Tree / Navigation Index。G-ACE Workspace司令室のAuthorityと実装入口を最短で辿るために使う。

## Entry Flow

```text
README.md
  -> docs/LOAD_SCOPE.md
  -> 今回必要なAuthorityだけ
  -> target Project README
```

全Documentを一括読込しない。

## Root

- `README.md`
  - Workspace Command Centerの唯一の共通入口
  - Task routing / Current scope / Authority map
- `CORE.md`
  - LibralCore開発方法論
  - Part -> Feature -> Component -> System -> Application System
  - reuse / Module / ownership / public contract基準
- `SERVER_CORE_PROTOCOL.md`
  - 共通運用・禁止・Approval Boundary
- `AGENTS.md`
  - Codex等SERVER_AI向け最小bootstrap。詳細Ruleを埋め込まずRule Plane #16へroutingする
- `.aiignore` / `.cursorignore`
  - normal context exclusion hints
- `.cursor/`
  - Workspace Agent runtime rules / MCP client config
  - `templates/`: versioned Cursor Global router and existing subagent role adapters; installation preserves user model settings
- `.github/`
  - GitHub Actions / Dependabot / Issue/PR support
  - `copilot-instructions.md` はGitHub Copilot向けSERVER_AI最小bootstrap
- `compose.chat-host.yml`
  - Existing common CHAT Receiver and Gateway Tunnel Compose recovery; exact verified Receiver image, private Secret-file injection, restart policy
- `Dockerfile.project-control`
  - bounded GitHub Project Control receiver image
- `Dockerfile.project-control.dockerignore`
  - Project Control image build context allowlist
- `docker-compose.project-control.yml`
  - Project Control receiver Docker Compose runtime Source; no host port publication
- `docs/`
  - Design / Delta / Router / Registry / Project standard / Operations contract
- `operations/`
  - Secret値を持たないProvider / shared contract / audit-policy manifests
  - `tgzero-registration.json`: TGserver owner・Live checkout・正本5ファイルの発見契約。番号/Topic ID台帳は複製しない
- `scripts/`
  - 共通自動化・resolver・read-only audit
  - `workspace_command_center_check.py`: optional wiring/profile verification and explicit `--repair-profile`; private backups, no per-task gate
  - `server_core_ci_scope.py`: scope selection for unrelated SERVER_AI profile edits vs remote CHAT tests; unknown/shared executable changes keep full validation
  - `tgzero_admin.py`: TGserver照会と一括登録/Compose反映を所有Repoへrouting。登録実装は所有Repo内に置く
- `archive/`
  - 旧版・退避。Current Authorityではなく通常Context対象外

## docs/ — Command Center Authorities

### Core command / architecture
- `SERVER_CORE_DESIGN.md`
  - server-core＝G-ACE Workspace Command CenterのDesign Baseline
- `DESIGN_DELTA.md`
  - Baselineとの差分・理由・Evidence・適用Commit
- `LOAD_SCOPE.md`
  - Task routing / progressive context loading / executor profile dispatch
- `GITHUB_PROJECT_RULE_PLANE.md`
  - GitHub Project #1でSERVER_AI / GPT_CHATのRule Planeを分離管理するAuthority / loading contract
- `G_ACE_WORKSPACE.md`
  - Workspace正規運用契約
- `STRUCTURE.md`
  - 本ファイル。server-core Project Tree

### CU445 — adopted design and candidate native runtime
- `CU445_AGENT_LOOP_DESIGN.md` / `CU445_AGENT_LOOP_DEVELOPMENT_PLAN.md`: adopted design, plan and acceptance authorities; mutable progress remains in Current #445.
- `operations/cu40-next-adopted-source-manifest.json` / `cu40-next-isolated-criteria.json`: pinned adopted dependency inventory and isolated acceptance conditions; not Owner admission.
- `scripts/cu40_next_cli.py`, `cu40_next_installed.py`, `cu40_next_runtime.py`: existing candidate entrypoints and controller; `cu40_next_protected_store.py` / `cu40_next_current.py`: durable fence and Current projection.
- `scripts/cu40_next_adapters.py`, `cu40_next_formal.py`, `cu40_next_comparison.py`: independent verification, formal acceptance and paired measurements; existing Host/Owner routes retain their authority.
- `scripts/chat_cu_continuation.py`, `scripts/github_project_chat_turn_gate.py`: existing CHAT caller integration. Candidate deployment requires existing Owner adoption; this navigation is not a release or grant.

### Development / repository governance
- `PROJECT_TEMPLATE.md`
  - Project構成、README/Design/Tree/Delta/System Document作成条件、Documentation Gate
- `AUTO_COMMIT.md`
  - Commit = Work Report、Push、Remote Readback
- `DEPLOY_RUNBOOK.md`
  - confirmed GitHub revision -> approved deploy -> Runtime Verify
- `GLOSSARY.md`
  - 正式名称 / 用語

### Shared platform / operations
- `WORKSPACE_REGISTRY.md`
  - Project / shared Capability / MCP / Tool / Secret Contract / Runtime discovery
- `WORKSPACE_MCP.md`
  - Cursor Global MCP / Workspace共通実行経路 / verification
- `PROJECT_INTEGRATION_RULES.md`
  - Contabo/Gserver共通のProject開始・Repo登録runbookと、TGserver / webhook gateway / Vault / MCP / Toolの正式接続・利用/提供元変更境界
- `WORKSPACE_SHARED_SECRETS.md`
  - Vault経由Workspace shared Secret / Token契約
- `KB_REUSE_DESIGN.md`
  - Master PC `F:` 1TB reusable-development KB Design Baseline
- `STORAGE_LIFECYCLE.md`
  - Log / Cache / Cleanup / Backup / Recovery / Disk pressure Design Baseline
- `CLOUDFLARE_OPERATIONS.md`
  - Cloudflare固有運用契約

### Task-specific support
- `GITHUB_FREE_MAX.md`
  - GitHub無料枠最適化Task時のみ
- `GITHUB_SKILL.md`
  - GitHub/Codex skill resolver利用時のみ

Task-specific support documents are not loaded at normal Workspace start.

## operations/

Provider / shared-secret / audit-policy等の**値を持たない契約**を置く。

Current known manifests:
- `cloudflare-account.json`
- `huggingface.json`
- `workspace-mcp.json`
- `storage-lifecycle.json`
- `github-project-control.json` — Personal GitHub Project #1 bounded mutation/readback contract
- `github-project-rule-plane.json` — Project #1 / Issue #15/#16/#17を固定するdual rule-plane machine contract

`storage-lifecycle.json` current safety boundary:
- `mode=audit_only`
- generic delete disabled
- generic Docker prune disabled
- volume delete disabled

Secret / Token値をoperationsへ保存しない。

## scripts/

- `ai-auto-commit.sh`
  - GitHub work-report commit / push補助
- `resolve-codex-skill.sh`, `github-skill-path.sh`
  - GitHub skill resolver
- `init-dev-workspace.sh`
  - Workspace initialization helper + shared MCP installation
- `install-workspace-mcp.sh`
  - Cursor Global MCP merge installer
- `verify-workspace-mcp.sh`
  - Global MCP config / optional Cursor CLI verification
- `storage_lifecycle_audit.py`
  - Storage / disk / Docker read-only audit
  - mutation機能なし
  - `--self-test`でSafety contract検証
- `github_project_control.py`
  - Personal Project #1の`Wave / Gate / Change Unit / Mutation Owner`だけを固定Contractで更新しexact readbackする
- `github_project_request_from_comment.py`
  - owner-only `[GACE-PROJECT]` commentをfixed requestへ変換する
- `github_project_internal_send.py`
  - Generic Internal Event API `/internal/events`へ固定destinationで送信する
- `github_project_internal_receiver.py`
  - 固定destination + HMAC署名を検証しProject-Control-only requestだけを実行する
- `github_project_*_test.py`
  - request / transport / runtime config回帰

### GPT CHAT decision checkpoint implementation (CU #40)

- `scripts/gace_project_current_recovery.py` / `scripts/gace_project_current_recovery_test.py`: read-only Project registration and owning Current recovery; exact selection/body evidence avoid duplicate reads; native Status mismatch advice uses already-fetched metadata; no dispatch grant or field-write expansion
- `docs/GPT_CHAT_PROJECT_AGENT_DESIGN.md` / `docs/G_ACE_WORKSPACE.md` §6: CU40 adopted design and sole native execution routine; owning Current, product plan and existing Tree supply the incremental requirement/operation/evidence mapping.
- `scripts/github_project_chat_turn_gate.py`: existing START/FAILURE/STOP supplied-receipt evaluator; `plan_goal_actions` maps full unmet acceptance to ready operations and dispatch bindings, reuses applicable completed prerequisites and selects verified equivalent development routes without redundant work using the same applicable dependency set for both selections; unready equivalent routes exclude impossible unresolved dependency paths and defer competing private preparation while transitive shared preparation, a single feasible route and disjoint work remain eligible; stable strategy stagnation retained in existing failed_methods; `_evidence_review` checks supplied target/condition and path impact; scoped stale observations return to existing ready inventory via reopen_completed_actions, with resume applying active completion removals (not replaying mutations). No native reply interception. Equivalent dependency-ready method selection also uses the original pending-resource admission, so an occupied preferred route does not hide a free equivalent route. All-blocked advice does not treat uncovered acceptance obligations as established blockers. Dependency-ready equivalent alternatives remain available at the representative's batch-selection slot when earlier selected work consumes its resource.
- `scripts/github_project_chat_turn_gate_test.py`: positive/negative receipt, scope, dependency, incremental mapping and evidence-impact regression; does not prove an actual CHAT turn continued
- `scripts/servercore_bounded_result_poll.py` / `scripts/servercore_bounded_result_poll_test.py`: request-correlated Host-result wait, bounded backoff and logical lookup/wait diagnostics; existing verify workflow runs regression tests
- `scripts/servercore_contabo_terminal_recover.py` / `tests/servercore_contabo_terminal_recover_test.py`: local-only one-shot Contabo source fast-forward through the existing guarded source-reflect utility and restart/readback of only the result-sink user service; not a new Host ingress or a substitute for E2E result-publication proof.
- `scripts/servercore_result_local_lookup.py` / `tests/servercore_result_local_lookup_test.py`: local read-only existing Result Sink UNIX query by request ID; returns correlation metadata only, no new socket/service/auth or replay, and does not yet replace remote Actions/Issue transport.
- `scripts/servercore_terminal_one_step.py` / `tests/servercore_terminal_one_step_test.py`: default-OFF client that composes the existing Gateway sender and the existing local Result Sink query into one Request-ID-correlated Execute/Result, removing per-command Git commit and Issue-comment result polling; replay/same-ID refusal, distinct Gateway/Sink/Host-FAIL/timeout classes, read-only Host-SHA return with optional pin and preserved mutating expected-before. No new daemon/service/token/endpoint/contract or auth change; the live send requires explicit `GACE_TERMINAL_ONE_STEP_ENABLED=1`, so it is not wired into the production route. CHAT-callable action and live E2E remain BLOCKED pending a real CHAT connector and Master-approved provider/admission changes (PR #359 scope).
- `scripts/chat_host_observation_gh_restore.py` / `scripts/chat_cu_continuation.py`: exact existing Run/request recovery, private Artifact download/verification and next-action receipts; scoped unresolved/repair receipts preserve the selected independent Planner operation as operational advice and retain original receipt investigation separately; existing tests cover provenance, bounded ZIP handling and cleanup; optional Notion failure is reported without erasing verified continuation
- `scripts/chat_notion_context_ingest.py` / `scripts/chat_notion_page_evidence.py` / `scripts/chat_notion_comment_adapter.py`: GPT CHAT-only connector-wrapper normalization and page/comment provenance; explicit tool rejection is not decision evidence
- `scripts/chat_host_command_prepare.py` / `tests/chat_host_command_prepare_test.py`: nonexecuting command syntax checks, literal Python assembly and unique request JSON generation; existing isolated selector checks final commands before dispatch
- `scripts/servercore_host_output_private_artifact_publish.py` / `scripts/servercore_host_output_export.py`: protected Writer/Vault input to existing private CI Artifact, independent output verification and owner-only temporary exports; no new Host admission
- `.github/workflows/server-core-guard.yml`: existing deterministic test invocation; scoped CU #40 design/documentation PR preflight; on `main` push, rejects CU #40 gate-path changes without an exact main-target merged PR SHA when native branch protection is unavailable (private GitHub Free)
- `.github/workflows/chatgpt-live-api-verify.yml`: existing live bounded Host lane, explicit START admission before Host credentials and commands
- `.github/chatgpt-live-api-target.json`: existing bounded trigger; keep idle configuration after tests
- `docs/DESIGN_DELTA.md`: recorded decision/limit of CU #40 Gate implementation and real operational evidence

## .cursor/

- `.cursor/rules/00_agent_runtime.mdc`
  - Cursor SERVER_AI向け最小bootstrap
  - server-core -> rule-plane contract -> #16 / Project Current -> targetをroutingし、GPT_CHAT #17をdefault loadしない
- `.cursor/rules/01_japanese_thinking.mdc`
  - language-related rule
- `.cursor/rules/cloudflare-operations.mdc`
  - Cloudflare Task-specific rule
- `.cursor/mcp.json`
  - server-core Project固有/現在のCursor MCP client config
  - Workspace共通MCPの配布元は `operations/workspace-mcp.json` と `~/.cursor/mcp.json`
  - 文書Registryと実設定を混同しない
- `.cursor/agents`
  - Agent-related references

## Shared Capability Boundary

server-coreはMCP / Tool / DebugAI / KB / Providerの実装本体を抱え込まない。

server-coreが持つのは:
- discovery;
- owner;
- connection contract;
- permission / safety boundary;
- availability state;
- Workspace common use rule。

Discovery authority: `docs/WORKSPACE_REGISTRY.md`。

GitHub Project #1 bounded control contract -> `operations/github-project-control.json` + Project Control scripts / workflow。

Workspace DebugAI stdio entry -> `operations/workspace-mcp.json` -> existing
Compose container `/app/bin/debugai-mcp.mjs`; installer owns exact prior transport
migration and verification owns config readback. DebugAI retains execution ownership.
`scripts/verify-debugai-project-route.sh` checks that route with a live stdio MCP
client and exact Host revision comparison; it cannot approve/apply/deploy.

## Project Integration Boundary

`docs/PROJECT_INTEGRATION_RULES.md` is the common contract for adopting TGserver / webhook gateway / Libral Vault / MCP / Tool in a Project. TGserver and webhook gateway remain Project-owned services; Libral Vault remains a Workspace-shared Secret capability with Project-specific usage contracts.

## Removed Redundant Authorities

重複していた旧Current-state / Knowledge register / status helper / agent-specific checklistはCurrent構成から除去済み。

現在のSingle Source of Truth:
- Project/Runtime discovery -> `docs/WORKSPACE_REGISTRY.md`
- reusable KB design -> `docs/KB_REUSE_DESIGN.md`
- chronological work history -> GitHub commit / PR
- Workspace routing -> `README.md` + `docs/LOAD_SCOPE.md`

## Project Tree Update Conditions

本ファイルを更新する条件:
- File / Directory追加・削除・移動
- 主要責務変更
- Entry Point変更
- Authority routing変更
- Directory structure変更

内部文章修正だけでは必ずしも更新しない。

## archive/

`archive/YYYY-MM-DD/` を基本とする。

- Secretをarchiveへ保存しない
- archiveをCurrent state / Design / Ruleとして扱わない
- normal contextへ入れない

## Prohibitions

- ルート直下への用途不明な一時File
- 既存Authorityと重複する別名Document乱立
- Directory分類だけを目的としたDocument追加
- Secret / Token実値保存
- 実構造変更後に本Treeを未更新のままDocumentation Completeとすること
- Project固有実装を司令室都合だけでserver-coreへ移すこと

## Delegation navigation

- `operations/master-internal-repositories.json`: canonical source enrollment/mapping; trusted Host admission is separate.
- `operations/github-project-bounded-host.json` / `docs/GITHUB_PROJECT_CHAT_HOST_ROUTE.md`: existing common Host route and exact operation contracts.
- `SERVER_CORE_PROTOCOL.md`: shared authority/approval boundary.
- `docs/WORKSPACE_MCP.md`: optional product MCP registration plus explicitly historical qualification; the former shared DebugAI fixed-command catalog is retired.

Do not copy delegation policy or changing Runtime/Current into this navigation index. DebugAI retains its product-specific implementation; common Host execution stays server-core-owned.

- `tests/servercore_host_dependency_test.py` — common Receiver socket readiness, false-healthy rejection, transient/sustained-loss recovery regression tests.
