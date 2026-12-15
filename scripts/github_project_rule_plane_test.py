#!/usr/bin/env python3
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
p = json.loads((ROOT / "operations/github-project-rule-plane.json").read_text(encoding="utf-8"))

assert p["schema_version"] == "1.0"
assert p["name"] == "gace-github-project-rule-plane"
assert p["project"]["number"] == 1
assert p["project"]["node_id"] == "PVT_kwHODOQFoM4BEJII"
assert p["control_plane"]["issue_number"] == 15
assert p["rule_planes"]["server_ai"]["issue_number"] == 16
assert p["rule_planes"]["gpt_chat"]["issue_number"] == 17
assert p["rule_planes"]["server_ai"]["payload_class"] == "MINIMAL"
assert p["rule_planes"]["gpt_chat"]["payload_class"] == "EXTENDED"
assert p["rule_planes"]["gpt_chat"]["server_ai_default_load"] is False
assert p["rule_planes"]["gpt_chat"]["server_core_load_mode"] == "WORK_ROUTINE_ENTRY_AND_RELEVANT_DEPENDENCIES"
# Manifest startup routing is GPT_CHAT-only; actual client use and admission
# still require independent live evidence.
entry = p["rule_planes"]["gpt_chat"]["development_entry"]
assert "development_entry" not in p["rule_planes"]["server_ai"]
assert entry["apply_on"] == ["DEVELOPMENT_ACTIVATION", "NEW_TASK_OR_CU", "CHAT_HANDOFF_OR_CONTEXT_LOSS", "AFFECTED_ADOPTED_ENTRY_CHANGE"]
assert entry["routine"] == "docs/G_ACE_WORKSPACE.md#6-development-routine"
assert entry["activation"]["explicit_trigger"] == "#開発モード"
assert entry["activation"]["required"] is True
assert entry["activation"]["implicit"] == "REGISTERED_GACE_DEVELOPMENT_OR_ACTIVE_CONTINUATION"
assert entry["activation"]["exclude"] == "QUOTATION_EXPLANATION_HYPOTHETICAL_OR_STANDALONE_ADVICE"
assert entry["load"]["policy"] == "MANDATORY_ENTRY_BEFORE_FIRST_AFFECTED_DISPATCH"
assert entry["load"]["ordered_refs"] == ["operations/github-project-rule-plane.json", "docs/LOAD_SCOPE.md", "https://github.com/G-ACE-inc/server-core/issues/17", "docs/G_ACE_WORKSPACE.md#6-development-routine", "OWNING_CU_CURRENT_AND_RELEVANT_ADOPTED_DESIGN_PLAN"]
assert entry["load"]["continuation"] == "REUSE_VERIFIED_CONTEXT_REFRESH_ONLY_CHANGED_MISSING_OR_CONFLICTING_ENTRY"
assert entry["controller"] == {
    "primary_current": "https://github.com/G-ACE-inc/server-core/issues/445",
    "fallback_current": "https://github.com/G-ACE-inc/server-core/issues/40",
    "selection": "CU445_PRIMARY_WHERE_ADMITTED_AND_AVAILABLE_CU40_FALLBACK_FOR_UNAVAILABLE_CAPABILITY",
    "scope": "SAME_GOAL_SINGLE_WRITER_NO_DUPLICATE_EFFECT",
    "admission": "EXISTING_OWNER_ADMISSION_AND_CU445_ADOPTION_OR_EXPLICITLY_PERMITTED_CANDIDATE_SCOPE_REQUIRED",
    "supplement_policy": "CAPABILITY_ONLY_NO_WHOLE_ENGINE_SWITCH_RETURN_TO_PRIMARY_AS_SOON_AS_AVAILABLE",
    "primary_unavailable": "USE_ADOPTED_CU40_WORK_ROUTINE_AND_NATIVE_PERMITTED_ACTIONS_FOR_MISSING_CAPABILITIES_KEEP_ORIGINAL_GOAL_AND_PENDING_IDS_NO_FALSE_PRIMARY_EXECUTION",
    "consume": "ACTUAL_NEXT_PACKET_EXECUTE_OBSERVE_EVALUATE_SUBMIT_ADVANCE_REFILL_WHILE_ELIGIBLE",
}
progress = entry["progress"]
assert progress["contract"] == "docs/G_ACE_WORKSPACE.md#63-evidence-records-and-communication"
assert progress["chat_stream_limit"] == 3 and progress["machine_capacity"] == "UNCHANGED"
assert progress["initial"] == "FIRST_OBSERVED_DISPATCH_OR_RETURN"
assert progress["completion"] == "EACH_STREAM_COMPLETION_RECOVERY_OR_FAILURE"
assert progress["sequence"] == ["EVALUATED_WHOLE_SET", "CONCRETE_INTERMEDIATE_EXPLANATION", "ACTUAL_ELIGIBLE_REFILL", "EVALUATED_WHOLE_SET_AFTER_REFILL"]
assert progress["unobserved"] == "UNKNOWN"
assert progress["format"] == "PLAIN_UNICODE_STATUS_LINES"
assert progress["automatic_tool_summary_is_substitute"] is False
assert progress["required"] is True
entry_workspace = (ROOT / "docs/G_ACE_WORKSPACE.md").read_text(encoding="utf-8")
assert "mandatory `rule_planes.gpt_chat.development_entry`" in entry_workspace
assert "return to CU445 as soon as the capability becomes available" in entry_workspace
# Keep the adopted every-turn progress contract checked, not the superseded wording.
progress_section = entry_workspace.split("**Visible parallel-work status", 1)[1].split("### 6.4 Capacity-safe continuity", 1)[0]
for marker in (
    "Every development turn uses this contract, not only the initial turn",
    "This contract applies at available result boundaries, not by timer",
    "repeat the entire set at each actual terminal, recovery, failure, refill or reconnection boundary",
    "Unchanged slots remain visible",
    "🛠️ 実行中", "⏳ 結果待ち", "📥 結果回収済み（評価待ち）", "✅ 完了",
    "❌ 失敗", "⏸️ 保留", "❓ 状態未確認", "⬜ 未着手", "▶️ 開始",
    "Generated text, propagation through the actual caller, and actual CHAT delivery",
    "never equating reservations, reads, CI or labels with parallel implementation",
):
    assert marker in progress_section, ("GPT_CHAT_PROGRESS_CONTRACT_MISSING", marker)
for obsolete_icon in ("🟢", "🔵", "🟡", "⚪"):
    assert obsolete_icon not in progress_section, ("OBSOLETE_PROGRESS_ICON", obsolete_icon)
assert "mandatory development_entry on #開発モード" in (ROOT / "README.md").read_text(encoding="utf-8")
assert "rule_planes.gpt_chat.development_entry" in (ROOT / "docs/LOAD_SCOPE.md").read_text(encoding="utf-8")
assert p["authority_model"]["current_control_plane"] == "GITHUB_PROJECT"
assert p["authority_model"]["server_core_role"] == "BOOTSTRAP_ROUTER_CONTROL_ROOM"
assert p["authority_model"]["full_gpt_rule_payload_in_server_ai_context_forbidden"] is True
assert p["migration"]["cutover"] == "NOT_RUN"

for rel, limit in {
    ".cursor/rules/00_agent_runtime.mdc": 70,
    "AGENTS.md": 40,
    ".github/copilot-instructions.md": 40,
}.items():
    text = (ROOT / rel).read_text(encoding="utf-8")
    assert len(text.splitlines()) <= limit, (rel, len(text.splitlines()), limit)
    assert "SERVER_AI" in text
    assert "github-project-rule-plane.json" in text
    assert "#16" in text
    assert "#17" in text
    assert "default-load GPT_CHAT" in text

doc = (ROOT / "docs/GITHUB_PROJECT_RULE_PLANE.md").read_text(encoding="utf-8")
for token in ("Issue #16", "Issue #17", "GitHub Project #1", "server-core"):
    assert token in doc

# Static source regression checks only: effective client loading and Host enforcement
# need separate live E2E evidence. Keep the routine canonical in the Workspace doc.
workspace = (ROOT / "docs/G_ACE_WORKSPACE.md").read_text(encoding="utf-8")
router = (ROOT / "docs/LOAD_SCOPE.md").read_text(encoding="utf-8")
for token in (
    "## 6. Development Routine",
    "### 6.3 Evidence, records and communication",
    "Reuse verified context",
    "refresh only changed, missing or conflicting facts",
    "Do not claim native reply interception",
    "Rule #17",
    "No per-turn full retrieval",
    "### 6.2 Single execution cycle",
    "never invent tests, approval, readback or completed effects",
    "Fixtures/mocks are test-only",
    "Incomplete work must retain actual completed evidence",
    "Standalone analysis/proposal requests do not authorize implementation",
    "Questions/corrections/status during active development receive a brief answer followed by actual work",
    "This §6 alone owns CHAT execution procedure",
    "Restore the original Mission",
    "MISSION",
    "IN_SCOPE / OUT_OF_SCOPE",
    "CURRENT_CHANGE_UNIT",
    "Mutation Owner",
    "full acceptance",
    "exact next gate",
    "CURRENT_REFERENCE (owning CU and verified revision/readback)",
    "SCOPE_DRIFT_BLOCKED",
    "limits only mismatched operation",
):
    assert token in workspace, ("missing routine/mission preflight", token)

for token in (
    "## Shared Work Routine ownership and scope-drift gate",
    "G_ACE_WORKSPACE.md",
    "Wave / Gate / Change Unit / Mutation Owner",
    "owning canonical Current Issue",
    "only its own",
):
    assert token in doc, ("missing shared routine routing", token)

# Keep rules-to-system allocation grounded in existing effect owners.
for token in (
    "### 6.5 Shared effect enforcement reference",
    "Existing bounded Host/DebugAI admission",
    "Existing workspace initializer",
    "WRONG_MISSION_OR_CU",
    "Source checks cannot prove live active rules",
    "Do not remove old policy copies",
):
    assert token in workspace, ("missing system allocation/verification boundary", token)

assert p["rule_planes"]["gpt_chat"]["server_core_load_mode"] in router
assert "not conditional on Host use" in router
assert "not as a global barrier" in workspace
assert "its own dependencies and admission are verified" in workspace
assert "**Mission state:**" in workspace
assert "**Operation mapping and execution:**" in workspace
integration = (ROOT / "docs/PROJECT_INTEGRATION_RULES.md").read_text(encoding="utf-8")
assert "`project_context` はGserverのcheckout選択・自動探索・SHA固定・実行許可を行わない" in integration
assert "Shell本文で確認済みcheckoutへ `cd`" in integration
assert "Project-list containment gate" in router
assert "TOP_LEVEL_CHILD_PROJECT_BLOCKED" in router
assert "ALLOWED_IN_PARENT=" in workspace
assert "DENIED_AS_SIBLING=" in workspace
assert "worktree" in workspace.lower()
assert "RULE_PLANE_CURRENT=NOT_VERIFIED" in (ROOT / ".cursor/rules/00_agent_runtime.mdc").read_text(encoding="utf-8")
assert set(json.loads((ROOT / "operations/github-project-control.json").read_text(encoding="utf-8"))["allowed_fields"]) == {
    "Wave", "Gate", "Change Unit", "Mutation Owner"
}

# Rule/file ownership has one normative source. Keep obsolete runtime evidence
# in one historical location, never in multiple bootstrap/registry entries.
readme = (ROOT / "README.md").read_text(encoding="utf-8")
registry = (ROOT / "docs/WORKSPACE_REGISTRY.md").read_text(encoding="utf-8")
mcp_doc = (ROOT / "docs/WORKSPACE_MCP.md").read_text(encoding="utf-8")
history_marker = "## Master Internal Persistent Delegation — Runtime verified (2026-10-08)"
assert history_marker not in readme, "stale live-runtime report copied into README"
assert history_marker not in registry, "stale live-runtime report copied into Registry"
assert mcp_doc.count(history_marker) == 1, "historical runtime evidence must have one copy"
assert mcp_doc.index("## Purpose") < mcp_doc.index(history_marker)
assert "DebugAI #41" in readme
assert "WORKSPACE_MCP.md" in registry
assert "### One owner per file type" in doc
for name in (
    "GitHub Project #1 + owning Current Issue",
    "Rule #16 SERVER_AI",
    "Rule #17 GPT_CHAT",
    "SERVER_CORE_PROTOCOL.md",
    "docs/G_ACE_WORKSPACE.md",
    "AGENTS.md",
    "copilot-instructions.md",
    ".cursor/mcp.json",
):
    assert name in doc, ("missing responsibility owner", name)
assert "### 6.1 Authority and scope" in workspace
assert "### Master-specific operating roles" not in workspace, (
    "do not duplicate detailed GPT_CHAT-only execution profile in shared routine"
)

workspace = (ROOT / "docs/G_ACE_WORKSPACE.md").read_text(encoding="utf-8")
router = (ROOT / "docs/LOAD_SCOPE.md").read_text(encoding="utf-8")

# The one canonical Current/work-location gate must be routed before source creation.
for required in (
    "## 4.2 Mandatory work location and reuse handoff gate",
    "OWNER_PROJECT / OWNER_REPOSITORY / CANONICAL_PARENT_REALPATH",
    "CURRENT_ISSUE / MISSION / CHANGE_UNIT / MUTATION_OWNER",
    "REUSE_CANDIDATES:",
    "PREFLIGHT_LOCATION_UNVERIFIED",
    "HANDOFF_RECORDED",
):
    assert required in workspace, required
for required in (
    "### 3.2 Current/work-location preflight",
    "PREFLIGHT_LOCATION_UNVERIFIED",
    "EXACT_NEXT_GATE",
):
    assert required in router, required

# Keep the existing design authority attached to the execution route.
# These are contract presence checks, not proof that an agent read a specific design.
for marker in (
    "Resolve design baseline from Current/README",
    "DESIGN_BASELINE_NOT_VERIFIED",
    "DESIGN_DRIFT_REVIEW_REQUIRED",
    "initial diff, before PR/merge",
):
    assert marker in workspace, ("WORK_ROUTINE_DESIGN_GATE_MISSING", marker)
for marker in (
    "### Design baseline / anti-drift routing",
    "DESIGN_BASELINE_NOT_VERIFIED",
    "DESIGN_DRIFT_REVIEW_REQUIRED",
):
    assert marker in router, ("DESIGN_ROUTER_GATE_MISSING", marker)

# PREFLIGHT_OWNER_AND_REUSE_CONTRACT: existing owners, no duplicate rules or sibling projects.
workspace = (ROOT / "docs/G_ACE_WORKSPACE.md").read_text(encoding="utf-8")
router = (ROOT / "docs/LOAD_SCOPE.md").read_text(encoding="utf-8")
core_protocol = (ROOT / "SERVER_CORE_PROTOCOL.md").read_text(encoding="utf-8")
for required in (
    "## 4.1 Canonical parent Project",
    "## 6. Development Routine",
    "affected paths, reuse, tests",
    "existing PR contracts",
    "CREATED_NEW_TOP_LEVEL_SIBLING=NO",
):
    assert required in workspace, required
for required in (
    "REUSE_CANDIDATES",
    "CANONICAL_PARENT_REALPATH",
    "TOP_LEVEL_CHILD_PROJECT_BLOCKED",
):
    assert required in router, required
assert "Docker / Runtime" in core_protocol
for owner in (
    "GitHub Project #1 + owning Current Issue",
    "SERVER_AI Issue #16",
    "GPT CHAT Issue #17",
    "docs/G_ACE_WORKSPACE.md",
):
    assert owner in doc, owner

# A safety gate must really exist in the existing source; text cannot substitute for it.
for path, required in {
    "scripts/init_dev_workspace_project_gate.py": ("PROJECT_NOT_REGISTERED", "PROJECT_PATH_ALIAS_OR_SYMLINK"),
    "scripts/gace_shell_workspace_command_guard.py": ("TOP_LEVEL_CHILD_PROJECT_BLOCKED", "DERIVED_REPO_INSIDE_PARENT"),
}.items():
    # Guard files are staged on PR39, not installed on main yet. Require only once on main.
    guard = ROOT / path
    if guard.is_file():
        source = guard.read_text(encoding="utf-8")
        for marker in required:
            assert marker in source, (path, marker)


# GPT CHAT now has exactly one development procedure, Work Routine §6.
# Preserve Current and Master command entry without requiring legacy #17 full read.
readme = (ROOT / "README.md").read_text(encoding="utf-8")
routine = (ROOT / "docs/G_ACE_WORKSPACE.md").read_text(encoding="utf-8")
command_contract = (ROOT / "docs/MASTER_TERMINAL_COMMAND.md").read_text(encoding="utf-8")
assert "docs/G_ACE_WORKSPACE.md §6 (sole CHAT development Work Routine)" in readme
# Check the CHAT entry itself, not a token in the SERVER_AI branch.
chat_entry = readme.split("GPT_CHAT / ChatGPT Work coordinator\n", 1)[1].split("\n```", 1)[0]
entry_steps = (
    "operations/github-project-rule-plane.json (GPT_CHAT)",
    "docs/LOAD_SCOPE.md (GPT_CHAT entry)",
    "Rule Plane #17 (adopted operating principles)",
    "docs/G_ACE_WORKSPACE.md §6 (sole CHAT development Work Routine)",
    "GitHub Project #1 / Control #15 / owning Project and Change Unit Current",
)
assert [chat_entry.index(step) for step in entry_steps] == sorted(
    chat_entry.index(step) for step in entry_steps
), "GPT_CHAT_ENTRY_ORDER_MISMATCH"
assert "on the existing development activation" in routine
assert "when an adopted routine change is known" in routine
assert "must not replace an independently verified functional FAILURE/REGRESSION" in routine
assert "docs/MASTER_TERMINAL_COMMAND.md only when issuing Master a terminal command" in readme
assert "Workspace §6 alone owns execution, refresh, recovery, reconciliation and termination" in router
assert "necessary owner relay: MASTER_TERMINAL_COMMAND.md" in router
assert "## 6. Development Routine" in routine
assert "Immediately refill free slots with actual eligible tool operations" in routine
assert "**Execute → observe → advance:**" in routine
assert "batch independent admitted operations" in routine
assert "do not discard successful siblings" in routine
assert "without triggering a separate report phase" in routine
assert "### 6.4 Capacity-safe continuity" in routine

# Master-approved pre-start review is a native GPT_CHAT contract, not a runtime gate.
# Scope checks below protect the adopted text and ordering; live behavior needs actual CHAT evidence.
cycle = routine.split("### 6.2 Single execution cycle", 1)[1].split("### 6.3 Evidence, records and communication", 1)[0]
pre_start = cycle.split("**Pre-start parallel development review (Planner → Generator):**", 1)[1].split("**Execute → observe → advance:**", 1)[0]
for marker in (
    "new actual development request",
    "materially different work",
    "CHAT handoff or timeout resumption",
    "material change to the parallel composition",
    "official development plan and latest applicable results",
    "intermediate progress (not a final answer)",
    "all remaining acceptance",
    "critical dependencies",
    "existing plan stages/work IDs",
    "actual parallel dispatch and wait utilization",
    "shared paths/checkouts/resources/prerequisites",
    "usable completion targets and acceptance evidence",
    "next work to refill each completed stream",
    "Correct an inefficient composition before implementation",
    "if fewer exist, state the actual reason",
    "never create unnecessary work to fill slots",
    "dispatch the permitted work in the same response",
    "do not wait for additional approval",
    "continue independent work",
    "Do not repeat this explanation for unchanged continuation",
    "Standalone questions, analysis and explanation are excluded",
    "does not apply to SERVER_AI",
    "manual CHAT and existing scheduled development tasks",
    "never wait to fill time or treat duration as acceptance",
):
    assert marker in pre_start, ("GPT_CHAT_PRESTART_CONTRACT_MISSING", marker)
assert cycle.index("**Development method selection (within Planner):**") < cycle.index("**Pre-start parallel development review")
actual_review = cycle.split("**Pre-start plan versus actual execution (within Evaluator):**", 1)[1].split("For an ordinary CI failure", 1)[0]
assert cycle.index("**Evaluator:**") < cycle.index("**Pre-start plan versus actual execution")
for marker in (
    "actual independent implementation overlap",
    "reuse actually applied",
    "completed usable outcomes and original acceptance",
    "concrete next operation",
    "observed execution regression",
    "execute its next permitted correction, alternative or refill",
    "no new mandatory receipt, registry, approval",
):
    assert marker in actual_review, ("GPT_CHAT_PRESTART_EVALUATION_MISSING", marker)
agent_design = (ROOT / "docs/GPT_CHAT_PROJECT_AGENT_DESIGN.md").read_text(encoding="utf-8")
assert "Workspace §6.2 Pre-start parallel development review" in agent_design
assert "既存正式12受入、9必須規則、所有者境界を維持" in agent_design
for obsolete in (
    "At the start of every GPT CHAT turn",
    "After every tool result, update the tuple",
    "Mark the work incomplete and stop as requested",
):
    assert obsolete not in routine, obsolete
assert "No self-imposed time/call/phase quota" in routine
assert "mission size" in routine
assert "guessed capacity" in routine
assert "MASTER TERMINAL COMMAND CONTRACT" in command_contract
assert "Fetch the COMPLETE canonical Issue #17 body" not in router
assert "fetch complete Rule Plane #17 body" not in readme
assert "SERVER_AI" in router  # non-CHAT executor still retains separate bootstrap
# Router retains GitHub Current state authority; it no longer imposes a second workflow.
assert "owning GitHub Project/CU Current" in router
assert "GitHub Project #1 / Control #15" in readme

# Only AI-authored host.command may mutate the VPS through ordinary CHAT Actions.
# dev.job stays an independent isolated-test facility. Old fixed dispatch branches
# are not a selectable CHAT route, even if shared Host contracts retain consumers.
chat_actions = (ROOT / ".github/workflows/chatgpt-live-api-verify.yml").read_text(encoding="utf-8")
assert 'if [[ "$command_id" == "host.command" ]]' in chat_actions
assert 'elif [[ "$command_id" == "dev.job" ]]' in chat_actions
assert 'RETIRED_FIXED_COMMAND_DENIED' in chat_actions
selector = (ROOT / "scripts/chatgpt_isolated_request_select.py").read_text(encoding="utf-8")
assert 'LEGACY_TARGET = ".github/chatgpt-live-api-target.json"' in selector
assert "LEGACY_TARGET in changed" in selector
for retired_id in ("project.source_reflect", "service.deploy", "service.deploy_status",
                   "project.file_inspect", "docker.logs", "docker.operation"):
    assert f'"$command_id" == "{retired_id}"' not in chat_actions

print("GITHUB_PROJECT_RULE_PLANE=PASS")
