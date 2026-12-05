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
    "### GPT CHAT-only evidence integrity and completion contract",
    "Refresh only changed or missing facts",
    "文書はCHATの送信を機械的に禁止できず",
    "Retain PROFILE, owning Current",
    "Do not impose a report/checkpoint per operation",
    "### GPT CHAT-only per-turn re-anchor and anti-drift loop",
    "Report actual effects, failed/unverified conditions and evidence",
    "test doubles and CI prove only their tested scope",
    "Standalone explanation requests remain explanation-only",
    "retains the active execution task unless Master expressly suspends or replaces it",
    "### Mission / Change Unit pre-dispatch",
    "MISSION",
    "IN_SCOPE / OUT_OF_SCOPE",
    "CURRENT_CHANGE_UNIT",
    "MUTATION_OWNER",
    "ACCEPTANCE",
    "EXACT_NEXT_GATE",
    "CURRENT_REFERENCE",
    "SCOPE_DRIFT_BLOCKED",
    "block only that mismatched mutation/delegation",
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
    "### Rule versus System — enforcement allocation",
    "Existing bounded Host/DebugAI admission",
    "Existing workspace initializer",
    "WRONG_MISSION_OR_CU",
    "Source checks cannot prove live active rules",
    "No removal of old policy copies",
):
    assert token in workspace, ("missing system allocation/verification boundary", token)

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
assert "### Execution responsibility" in workspace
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
    "### Design-alignment checks within the existing Work Routine",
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
    "reuse check",
    "GitHub commit as work report",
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
assert "docs/MASTER_TERMINAL_COMMAND.md only when issuing Master a terminal command" in readme
assert "**Development procedure owner:** `docs/G_ACE_WORKSPACE.md` §6" in router
assert "For a genuinely necessary Master terminal handoff use `docs/MASTER_TERMINAL_COMMAND.md`" in router
assert "## 6. Development Routine" in routine
assert "**Continue after results:**" in routine
assert "execute the next feasible action if one remains" in routine
assert "**Capacity-safe continuity:**" in routine
for obsolete in (
    "At the start of every GPT CHAT turn",
    "After every tool result, update the tuple",
    "Mark the work incomplete and stop as requested",
):
    assert obsolete not in routine, obsolete
assert "Do not infer such a limit merely from elapsed thinking time" in routine
assert "the size of the full Mission" in routine
assert "a self-imposed work block" in routine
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

# The CHAT loop is self-contained in GitHub; historical per-turn Notion duties must not return.
agent_design = (ROOT / "docs/GPT_CHAT_PROJECT_AGENT_DESIGN.md").read_text(encoding="utf-8")
assert "no Notion read is required for the Agent Loop" in router
assert "Notion is not an execution dependency for the CHAT loop or parallel scheduling" in routine
assert "「毎ターンNotion議事録」の運用要求は維持する" not in agent_design
assert "毎ターンNotion書込の既存ルールは尊重" not in agent_design

# Single canonical five-state Agent Loop, Pre-Stop Gate and anti-bloat guards.
assert "単一Agent Loop（GPT CHAT・再開時の実行遷移）" in routine
assert "未完了報告へ遷移しない" in routine
assert "Pre-Stop Gate" in routine
assert "A new numbered CU is not required merely because its last PR merged" in routine
assert "historical branch instructions as navigation, not mutation authority" in router
assert "one parallel batch" in router
assert "PLAN → ACT" in agent_design
for marker in (
    "| RESTORE |", "| READY |", "| OBSERVE |", "| RECOVER |", "| ACCEPT |",
    "①確実なマッピング", "②過剰再確認禁止", "③最大並列化", "④過剰検証禁止",
    "⑤障害対応効率化", "⑥目的すり替え禁止", "⑦未完成中断禁止", "⑧過剰細分化禁止", "⑨合格検証の繰り返し禁止",
):
    assert marker in routine, marker
for state in ("RESTORE", "READY", "OBSERVE", "RECOVER", "ACCEPT"):
    assert routine.count(f"| {state} |") == 1, f"duplicate CHAT transition row: {state}"
assert routine.index("| RESTORE |") < routine.index("### GitHub Current参照によるCHAT引継ぎ")
section_6 = routine.split("## 6. Development Routine", 1)[1].split("## 7. Documentation Gate", 1)[0]
assert len(section_6.encode("utf-8")) < 28000, f"Workspace §6 regrew too large: {len(section_6.encode('utf-8'))} bytes"
assert "ここで別の実行手順を定義しない" in agent_design
registry_text = (ROOT / "docs/WORKSPACE_REGISTRY.md").read_text(encoding="utf-8")
tumblr_entry = next(line for line in registry_text.splitlines() if line.startswith("| Tumblr Integration |"))
assert "blob/main/docs/NINE_MODULE_SOURCE_MAP.md" in tumblr_entry
assert "feat/initial-modular-core" not in tumblr_entry
assert "GitHub-only remote edits" in routine and "not for a remote-only edit" in routine
assert "Reporting the correct status is not itself permission to stop" in routine
assert "create_tree/create_commit/update_ref" in routine
assert "読取APIだけを呼んだ事実は書込不能の証拠ではない" in routine
assert "canonical parent/worktree only for affected Host filesystem operations" in router
assert "Issue #17の本文全体を欠落・途中切断なしで読んでから" not in doc
assert "Current→Notion決定→設計" not in agent_design
assert "そのTurnで新たに生じた有意味な差分をNotion議事録へ増分記録" not in agent_design
assert "独立した**読取のみ**" not in agent_design
# Reference-only handoff uses the existing Current, not a duplicated task state.
assert "### GitHub Current参照によるCHAT引継ぎ" in routine
assert "Current：［所有Currentの直接URL］" in routine
assert "保存できなかった再開必須の事実のみ短く追記" in routine
assert "新規台帳・引継ぎ専用Issue・重複Currentは作らない" in routine
assert "固定実行指示" in router and "固定実行指示付きCurrent参照引継ぎ" in agent_design
handoff = routine.split("### GitHub Current参照によるCHAT引継ぎ", 1)[1].split("### Execution responsibility", 1)[0]
for required in (
    "#開発モード", "適用Profile：GPT_CHAT", "絶対遵守9項目",
    "最初の実働：［Currentの具体的な対象ファイル・PR又は元Run ID",
    "1バッチ並列", "同一CHATで確認済みの正本は再取得しない",
    "同一ターン内で「最初の実働」を実Toolで実行する",
    "同一GPT CHAT自身が独立した実装・検証・配備・結果回収を3〜5系統目安で並列投入",
    "実行可能作業が残る限りREADYへ戻る", "Current URLだけを渡す形式にしない",
):
    assert required in handoff, required
assert "rule reread/refresh request" in routine
handoff_prompt = handoff.split("```text", 1)[1].split("```", 1)[0]
assert len(handoff_prompt) < 2000, f"handoff prompt too long: {len(handoff_prompt)} chars"

print("GITHUB_PROJECT_RULE_PLANE=PASS")
