# CU40次世代版｜外部実行型Agent Loop 統合開発設計 v1.0

> CU445 #445 / 2026-12-11 JST Master-directed relocation. On adoption of this documents-only PR and the corresponding CU445-scoped Rule #17 exception, this repository document is the adopted specification/plan for CU445; the Notion source below is historical. The original content is retained verbatim below, including historical statements about authority, proposals, and non-implementation. Only the authority location changes; all original requirements, IDs, dependencies, tests, old 12 missing-original condition, historical decisions and production cutover gates remain. No change to CU40 or other CUs. This document is not runtime evidence or adoption of the product.

- Owning Current: [CU445 #445](https://github.com/G-ACE-inc/server-core/issues/445)
- Corresponding canonical document: [Development plan](CU445_AGENT_LOOP_DEVELOPMENT_PLAN.md)
- Original Notion page: https://app.notion.com/p/432cdcf128e48163922acdb5c3b59962
- Original last-edited timestamp: 2026-12-10T01:04:39.753Z
- Original page content: 143 lines; exact Notion-flavored Markdown, no summary or requirement substitutions. Notion mentions retain their original URLs in the preserved content.

<!-- BEGIN ORIGINAL NOTION CONTENT -->
対応する計画正本：<mention url="https://app.notion.com/p/432cdcf128e48178a1a7c6a354d8b50b">CU40次世代版｜超時短・実装並列開発計画 v1.0（正本）</mention>。両文書を一体の設計・計画として使用する。

版：v1.0／2026-12-10 JST／Masterの独立開発方針決定に基づく新規設計正本。作業名「CU40次世代版（外部実行型Agent Loop）」は識別用であり正式製品名・新CU番号ではない。現行CU40の採用規則、Source、Current、配備、稼働経路は変更しない。本書は新方式の設計正本であり実装・切替・受入済みを意味しない。

# 1. 固定目的・対象

通常ChatGPTがMasterの依頼した製品を全要求・必要機能・品質・安全・所有権を維持して、最短の実用完成経路で自律的に開発する。Masterによる通常コマンド、繰り返し指示、技術判断を減らす。Agent Loop、Rule Plane、GitHub、ServerTerminal、Notion、マッピング、CI、証拠、並列化は手段である。現行CU40を資産として扱い、次世代を隔離開発し、実CHAT比較で優位性を立証した後にのみ切替する。GPTが主開発者・運用者であり、外部AIを主役にしない。GitHubでコード・Current・証拠を管理し、既存ServerTerminalから決定的なプログラムを実行する。新AI/API/有料経路・新DB・常駐scheduler・新MCP・新トップレベルProject・認証拡張を前提にしない。Lord等の製品は無断編集・Run起動しない。今回の設計承認は既存保護の緩和や本番切替の実行許可ではない。

# 2. 実確認済み現状と未達

- [現行Current #40](https://github.com/G-ACE-inc/server-core/issues/40) および [PR444](https://github.com/G-ACE-inc/server-core/pull/444)（Current全コメント中の最新PR444報告を照合）。採用Merge 2fdf07d65a6dbe73b6b7e12b00e4f93f753e6f60、PR443 Merge c3bd761b5dc185d5d07311158158403207e795a8。PR444報告：Planner98件・Continuation86件、PR/main各3/3、Gserver・Contaboの対象回帰成功、原本Artifact照合、正式残存0/8、公式12条件未認証。これは報告・Source/patchの確認であり本設計作業で再試験していない。
- [Planner実Source](https://github.com/G-ACE-inc/server-core/blob/2fdf07d65a6dbe73b6b7e12b00e4f93f753e6f60/scripts/github_project_chat_turn_gate.py) blob e86ae3ba34ad6a7e63c3a54ea2ae6ff68b5decb9、1041行。plan\_goal\_actions、pending\_binding、goal\_progress、evaluate、next\_agent\_action、evidence\_locator、method\_choice/key、evidence\_reviewを既に持つ。入力に依存する判定であり実CHATの応答を捕捉せず、URL構文は証拠取得を意味しない。
- [Continuation実Source](https://github.com/G-ACE-inc/server-core/blob/2fdf07d65a6dbe73b6b7e12b00e4f93f753e6f60/scripts/chat_cu_continuation.py) blob cee670609590eec77fe54120662a2f869162f513、750行。resume、verified\_output\_evidence、pending reconciliation、既存gh API readback、private artifact検証、late receipt回収。自動Host再投入をしない安全設計。PR443の方法識別・PR444の未決receiptによる正負判定混入防止を継承。
- [COMMAND\_ROUTINE](https://github.com/G-ACE-inc/server-core/blob/main/docs/COMMAND_ROUTINE.md)：chat\_host\_command\_[prepare.py](http://prepare.py)、構文・JSON・本文hash・readback、24桁hex request、既存host.command、必要時dev.job。
- [Host route](https://github.com/G-ACE-inc/server-core/blob/main/docs/GITHUB_PROJECT_CHAT_HOST_ROUTE.md)：既存Actions→Gateway→Receiver→Host、受付と結果分離、原本回収、資源宣言時最大4実行枠（契約上。稼働実測は別）、不明なら既存排他。実行先・資源・権限を確定する。固定Issueを埋め込まず現行登録先を読む。
- 既存[採用設計](https://github.com/G-ACE-inc/server-core/blob/main/docs/GPT_CHAT_PROJECT_AGENT_DESIGN.md) §6A–F、§11、§14と[Workspace §6](https://github.com/G-ACE-inc/server-core/blob/main/docs/G_ACE_WORKSPACE.md#6-development-routine)、[Rule #17](https://github.com/G-ACE-inc/server-core/issues/17)、[Manifest](https://github.com/G-ACE-inc/server-core/blob/main/operations/github-project-rule-plane.json)を参照。Source/CI/Host/実CHATの証拠を別管理。
- 現行の構造的不足：PlannerやContinuationに部分的プログラム化があるが、呼出→実行→観測→判断→再投入の接続がGPTの自主的操作に依存。実CHATの強制継続、独立並列実装、比較可能な製品完成、介入削減が未立証。PR444の欠陥が過去の早期終了の唯一原因とは断定しない。
- 元の正式12受入条件の番号付き承認原文は現行Current自体が未回収と明記。8残存要求や本書の新試験で代用しない。原文取得又はMasterによる明示確定まで12/12判定・全面切替は禁止。その他の実装・試験は並列継続。

# 3. 権限・規則・正本

GPT\_CHATを維持し、SERVER\_AI #16へ切替えない。Rule #17の9必須規則を全文継承：①確実なマッピング②過剰な再確認禁止③可能な限り並列④過剰検証禁止⑤障害対応効率化⑥開発目的と作業目的混同禁止⑦未完成中断禁止⑧過剰細分化禁止⑨合格検証の繰返し禁止。各規則は機械判定可能な部分と意味判断部分を分け、原文を弱めない。Workspace §6は唯一のCHAT実行手順。ManifestのGPT_CHAT development_entryで実開発開始時にCU445優先・不足機能だけCU40補完・並列表示を必須選択する（2026-12-11 Master決定）。CU445の使用は実認可済み能力・明示許可済み候補scopeに限り、正式本番切替は従来の全受入・Master承認後。二重規則・二重Writer・別Goal・無認可実行を作らない。GitHub owning Currentが実行状態正本、Notionは設計・計画・意思決定正本、Source/CI/Hostが実証正本。新しい独立DBや第二Currentを作らない。新規独立CUの登録とowner、既存Project内の隔離場所はWorkspace §4.1/4.2で確認し、未確定なら読取・ローカル設計のみ。作業名による無断トップレベル作成禁止。Master判断は目的・要件・重大な設計・保護操作・公開・費用・権限・採用切替。通常実装・試験・復旧・コマンド選択はGPT。外部AI起動禁止（個別明示許可以外）。提供元の内部状態・保護ゲートを迂回しない。

# 4. 公開資産の選定・取り込み

公開仕様を再確認した候補から、既存Python資産との接続コスト、保存基盤重複、実際の受入、ライセンス、安全、保守性で判断する。公開資産の一括導入は採用しない。以下は設計パターン採用、コード移植は実装開始時に固定SHA・対象関数・LICENSE・テスト・差分・依存を確認して最小選択する。

| 資産・一次情報 | 採用する機構 | 不採用部分・理由 |
| --- | --- | --- |
| [Taskrail](https://github.com/tessariq/taskrail)（Apache-2.0） | validate/next/start/complete/verify、spec coverage、JSON入出力、実装と合格の区別 | Go 1.26・独自Markdown台帳を追加しない。モデル非依存だが並列schedulerではない |
| [Taskgraph](https://github.com/BudEcosystem/taskgraph)（Apache-2.0） | DAG ready、atomic claim、sleep/resume、file/resource競合、done→next | Rust/SQLite・serve・remote process launcherを導入しない。既存Host lock/CASで実装 |
| [Agent Harness](https://github.com/0xenzyme/agent-harness) | goal/task/run分離、CLIとhost adapter、candidate/accepted、bounded status | 専用Node runtime/goal store、外部AI連携は重複。検証自己申告を許容しない |
| [XState persistence](https://stately.ai/docs/persistence)・[parallel](https://stately.ai/docs/parallel-states) | 明示状態、guard、snapshot/restore、独立領域 | JS依存を追加せずPythonの既存関数に遷移表を付加。並列state≠実処理並列 |
| [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence)・[interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts) | checkpoint、外部入力でresume、再実行安全 | LLM/独自checkpointer導入不要。再生時の副作用は既存IDで照合 |
| [Symphony SPEC](https://github.com/openai/symphony/blob/main/SPEC.md) | schedulerの責務分離、claim、reconcile、retry、workspace isolation | Codex/常駐オーケストレータを起動しない |
| [Spec Kit](https://github.com/github/spec-kit/blob/main/templates/commands/tasks.md)・[整合分析](https://github.github.com/spec-kit/reference/agentic-sdd.html) | 仕様→計画→タスク、依存と並列、孤立要求/矛盾検査 | 既存マッピングを使い第二のspec/plan/task台帳を作らない |
| [OPA](https://www.openpolicyagent.org/docs) | policy-as-code、入力と判定分離 | Rego/別認可サーバを追加しない。既存Rule #17/所有者保護をPython判定 |
| [GitHub Actions events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows) | 既存起動・CI・イベント・成果物 | 新規Workflow/Token/権限なし。再帰抑止、重複イベント、終了後の再起動制約を確認 |
| [Beads](https://github.com/gastownhall/beads)、[OpenHands](https://github.com/OpenHands/software-agent-sdk)、[gh-aw](https://github.com/github/gh-aw)、[TAKT](https://github.com/nrslib/takt) | 既存調査候補：永続タスク、ツール観測、権限、レビュー反復 | 追加実装必要時だけ原本再確認、外部エンジン・DBの全面導入なし |
| [Temporal](https://github.com/temporalio/temporal)、[Dagu](https://github.com/dagucloud/dagu)、[Conductor](https://github.com/conductor-oss/conductor)、[Agentflow](https://github.com/saintdle/agentflow)、[Paperclip](https://github.com/paperclipai/paperclip)、[NEEDLE](https://github.com/jedarden/NEEDLE)、[OpenWOP](https://github.com/openwop/openwop) | 先行調査候補：永続実行・依存・外部Worker | 今回の主要方式に不要。全コード・実機・版/licenseは未再確認。採用保留 |
| ライセンス確認済みは上記明示2件。第三者コードをコピーする場合は対象SHA、LICENSE、NOTICE/著作権、依存の互換性、改変表示、出典、セキュリティを確認し既存Repoの適切な記録に残す。未確認コード・[install.sh](http://install.sh)を本番実行しない。概念の再利用とコードの移植を区別。現行CU40のテストを優先し、公開資産が実際に短縮する場合だけ取り込む。Pythonで既存資産を再利用する案が初期既定。全面Go/Node/Rust置換より統合点が少ないと推定し、W0の現物比較で不成立なら同一受入のまま理由付き変更。 |  |  |

# 5. アーキテクチャと責務

Master→通常GPT→GitHub/既存ServerTerminal→独立制御ランタイム（Python CLI）→既存Planner/Generator/Evaluator/Continuation/Mapping/Rule Plane・実行adapter→既存GitHub/Host/CI/ZERO。GPTは目的の解釈、企画・設計・計画、意味的評価、公開資産選択、実装・Debug、未定型技術判断を実施。ランタイムは状態遷移、要求と証拠の照合、次作業の選択、実行可能な決定的処理の反復、競合/重複防止、チェックポイント、結果集約を行う。GPTのTool操作を代替する実際の許可済みadapterがある処理に限定して自動実行。無い場合はGPT用の具体的なaction packetを返す。GPTを呼び出す新しいモデルAPIや同一CHATの強制継続を設計しない。機械的な範囲でのみ強制する（システム上の完成遷移拒否）。GPTが入口を迂回して直接Toolを使う/応答終了することは外部システムで完全強制できない。運用・実CHAT試験で改善を測る。

| ID | モジュール | 入力→出力・実装境界 |
| --- | --- | --- |
| D01 | Entry/Context | Master原要求・既存Current・Manifest→適用Profile/Goal/revision/差分。既存読込再利用 |
| D02 | State/Mapping | 要求ID/依存/証拠→既存goal projectionとversioned checkpoint。現行保存構造をadapterで使う |
| D03 | Policy | #17、§6、権限・Scope・実effect→許可/保留/拒否と理由。既存gateを利用、真の所有者認可が優先 |
| D04 | Planner | 未達→plan\_goal\_actionsでready/代替方法/依存/競合/dispatch\_bindings。既存98回帰を保持 |
| D05 | Generator/Packet | ready→同一scopeの機械処理又はGPT作業束。入力・目的・関連パス・再利用・試験・戻り値を限定 |
| D06 | Runner/Adapter | 既存command\_prepare、GitHub/Host route→承認済み効果・実Run/Request・結果。秘密情報を渡さない |
| D07 | Evaluator | 原本receipt/Artifact/CI/Source/実利用→証拠適用性・意味判断要求。既存verifierを再利用 |
| D08 | Continuation | pendingと結果→resume/reconcile/再計画・独立ready。86回帰、PR443/444の否定結果誤混入防止 |
| D09 | Runtime Controller | 一回の操作内で状態をadvance→安全な機械工程を連続処理しWAIT/AI\_REQUIRED/完了候補。新規薄い接続コード |
| D10 | Isolation/Cutover | 現行版とのstate/branch/ID/owner分離、read-only shadow、比較、限定切替と復帰 |
| D11 | Observation | 既存CI/Current/Artifact/ZEROへ最小証拠を返す。通信・時間・介入・並列実働の計測 |
| D12 | Native GPT integration | 既存入口から短い実行契約と結果packet。説明のみで終わらずGPTが実作業、次回は未達を復元 |

# 6. 操作契約（提案インターフェース。未実装）

仮CLI名 cu40-next。実ファイル配置は所有・既存CLI入口確認後に決定する。start（新Goal又は既存再開をidempotent）、advance（自動可能処理をまとめ、ready返却）、submit（GPT成果・判断を候補登録）、reconcile（正本の結果照合）、status（必要情報だけ）、recover（元IDの状態回復）、finish（全条件検証）、pause（Master中断、未投入取消）を薄い1入口に統合。next/parallel/evaluate等はadvance内部の責務であり、別CLI往復を必須にしない。戻りJSON：schema\_version、engine\_version、mission\_id/goal\_identity、owner\_current、snapshot\_revision、phase、ready\_actions、pending\_actions、missing\_requirements、blocked（理由/証拠/復旧条件）、next\_packet、evidence\_refs、metrics、stop\_reason。入力にexpected\_revision、event/idempotency key、goal identity、操作ID、source revision、method/condition、scope、policy version。実際のsourceの名前・型は既存契約を保持し、追加は互換adapter内で行う。未知・古いversionは該当変換だけ拒否し証拠保持。submitは候補であってacceptではない。GPT packetに必要な入力、対象、Do/Do not、依存、作業束、確認すべき原文、期待結果、受入テスト、返却format、次工程を含める。秘密/不要な全ログは返さず原本への保護locatorを返す。exit 0は操作成功のみ、製品完成ではない。エラー分類と再試行可否をJSONで返す。

# 7. 永続状態・遷移・並列

Mission状態：NEW→ACTIVE→COMPLETE\_CANDIDATE→VERIFIED\_COMPLETE。ACTIVE内はREADY/IN\_FLIGHT/RESULT\_UNRESOLVED/AWAIT\_ACCEPTANCE/AI\_REQUIRED/REPAIR\_REQUIRED/REPLAN。MASTER\_PAUSED、MASTER\_DECISION\_REQUIRED、ALL\_ACTIONS\_BLOCKEDは非完成・再開可能、SCOPE\_SUPERSEDEDは旧結果回収専用。独立readyがあれば待機状態と併存する。個別actionはMAPPED→READY→CLAIMED→DISPATCH\_INTENT→IN\_FLIGHT→OBSERVED→VERIFIED又はREPAIR\_REQUIRED。未知はUNKNOWN。CI緑・receipt successはOBSERVEDであり、必要実利用が合格してのみVERIFIED。未確定receiptに新しいpositive/negative verdictを帰属させない。

- 正本Goal・要求一覧・snapshotは既存owning Currentの既存保存形式に互換投影。次世代専用engine/mission namespace（同じ既存保存基盤内）で旧CU40と書込所有を分ける。Currentのサイズ上限に沿い既存private Artifactに詳細、Currentにhashとlocator。第二DB・同じGoalの二重writer禁止。
- 原子性：実行前に同一Goal、revision、owner、resource、request ID、payload digestの意図を既存永続化経路に保存/readback、CAS又は既存等価排他を確認してclaim。write→send間のcrashはまず既存request/run/ledger照合。send→receipt間は再送禁止。照合できず副作用不明なら同操作を保留。既存のidempotency保証が実証できない操作は自動化しない。照合後、結果確定と状態更新を比較更新。重複・順序逆転・stale versionを拒否。既存保護者の許可を先に検証。lock/leaseは実行権限ではない。永続化/CAS実装が既存資産に存在しない場合は所有範囲内の最小adapterを設計し、実証前に自動dispatch禁止。
- DAGを依存閉包で選択。複数代替routeは同一受入・effectのものだけ。REUSE→CONFIGURE→PUBLIC\_ASSET→TOOL→IMPLEMENTを既定比較順とし、総残作業/待ち/統合コストの最小経路を選ぶ。異なる必要責務は競合routeにしない。既存failed\_methodsのmethod\_key、condition、revisionで再試行抑止。新しい実証ある方法のみ再投入。
- GPTが主担当として1 CHATあたり最大3独立作業束を作る（可能な場合は3、依存・認可・資源不足時は理由を示して可能数を実行）。Masterの4 CHAT並行運用に伴うCHAT負荷制限であり、既存外部Runtime/Host機械処理の能力・資源上限は維持する。機械Runnerの並列とGPTの思考並列を混同しない。既存Hostは契約上最大4、実測済み枠・資源lock・サービス排他を優先。依存/共有ファイル/同一repo書込/同一service/データ競合は直列。Toolの実並列は利用可能な機能でのみ主張。1本のGPT思考を複数AIに見せない。待機中は独立実装・試験を進める。不足時に不要作業で枠を埋めない。
- advanceはbounded loop：readyの機械処理を開始→観測→評価→再計画→再投入。時間/回数は実測・既存Tool制約内の調整値。初期は1回のHost command上限より短い処理予算（上限取得後設定）、未完で返る場合は理由・pending・ready・次packetを返しGPTが同ターンで続行。無限リトライ、人工的な待ち時間、同一失敗条件の再実行禁止。非同期の受付済み処理は既存基盤で継続するがGPT思考は自動再起動しない。

# 8. 証拠・受入・再試行

原本の相関tuple：goal\_identity、action\_identity、method/condition、repo/ref、request/run/attempt ID、source digest、payload digest、result/Artifact locator、stdout/stderr bytes/hash、exit、時間、検証者/方法。必須項目はeffect種別に対応し既存の正本を利用。秘密/保護原本をpublic Issueへ書かない。CIのhead・全required check・cancelled/skippedの区別、配備対象revision、runtime実利用、ZERO correlationを必要に応じて取得。前証拠と入力・設定・依存・revision変更閉包の比較で再利用/限定再検証。URLだけ、GPT自己申告、fixtureのみ、書類、PR/CIのみを実用合格にしない。独立評価は別テスト手法/原本と比較し外部AI不要。意味判断が必要な部分はGPTが根拠を返し、機械条件を満たした場合のみ受入。因果不明は仮説のまま。復旧経路：入力不備→同一目的の修正、通信→receipt確認後限定再試行、実処理失敗→方法見直し、権限→該当操作のみ停止、実制限→checkpoint・独立work確認、Master訂正→未投入取消・旧pending証拠保持。全要求完了の独立確認前finishは拒否。終了理由：VERIFIED\_COMPLETE、MASTER\_INTERRUPT、MASTER\_ONLY\_ACTION、ALL\_ACTIONS\_BLOCKED（全独立操作を実証的に確認）。正常な製品目的を変えない。CHAT上限・応答終了の事実と業務終了を区別。

# 9. 受入仕様（追加の次世代試験、旧12の代替ではない）

| ID | 実用受入条件 | 合格証拠 |
| --- | --- | --- |
| A01 | 現行版完全保全 | before/after git blob・既存route/state・並行稼働、rollback試験 |
| A02 | 9規則・全原要求維持 | Rule #17原文対応、旧12承認原文全項目と累積要求map、未確認なら合格不可 |
| A03 | 通常GPT→GitHub→Host実操作 | 実CHATのToolと独立receiptの相関、AI APIなし |
| A04 | 連続機械処理 | 1 advanceで2以上の実操作・観測・次操作を行う。既存権限で実証 |
| A05 | AI\_REQUIRED/resume | GPTが具体的実装→候補submit→原本検証→次工程。同一Goal |
| A06 | 状態整合 | 二重claim/重複/競合/古い状態/unknown receiptを拒否、crash 3境界復旧 |
| A07 | 並列実働 | 1 CHATあたり独立3作業束を上限として実行可能数を実測、重複なし、依存待ち中に有意な別作業。既存機械並列能力の検証を維持 |
| A08 | 規則と保護 | 未達finish拒否、権限不足/Scope drift/secret/別CU誤操作/未採用設計拒否 |
| A09 | 失敗から改善 | 同条件反復禁止、実証付き別方法・独立工程継続、元目的復帰 |
| A10 | 正しい証拠 | original stdout/stderr・Unicode/hash、CI/run/Host/ZERO・未決/古いreceiptを適切に処理 |
| A11 | Cross-CHAT | 旧会話の再貼付なしで別CHATが同Goal/nextを実行、二重実行なし |
| A12 | 実製品完成 | 認可済み同等課題で全元受入、PR/CI以外の実用確認 |
| A13 | 超時短・介入削減 | 同条件比較（計画の指標・閾値）、要求や検証削減なし |
| A14 | 切替・復帰 | 影響範囲限定、pending drain/handoff/readback、異常で旧版へ戻れる |
| A15 | 既存回帰 | Planner98・Continuation86相当（最新増分含む）、既存guard/Host安全試験に退行なし |
| 8残存要求の引継ぎ：original-twelve-source→A02、chat-attribution→A03/A11、product-delivery→A12、native-parallel→A07、continuation→A04/A05/A09/A11、comparable-time→A13、master-interventions→A13、canonical-downstream→A10/A12。現在0/8を維持。native platform CHAT IDの独立取得が不能なら証拠レベルを分離し未達を明記。新方式が技術的に運用できても旧正式条件を勝手に閉じない。 |  |  |

# 10. 移行安全・非機能

開発は既存親Repoの所有確認済みbranch/nested worktree・分離namespaceで実施。現行main、Rule #17、Workspace §6、既存Hostのサービスや設定・旧Currentを変更しない。別CU登録の実施は次の実装依頼内で既存手続きに従う。テストはfake/fixture→既存dev.jobの隔離実機→認可された同等ミッションshadow（read-only比較、同じ製品への二重実行禁止）→限定canary（単一writer）→正式切替。全旧受入・追加A01–15・比較合格・Master承認が前提。切替は旧版新規投入停止→pending確定/保全→同一Goal/要求/証拠の互換移行→readback→入口最小変更→実利用確認。rollbackは新規投入停止・未決ID照合・単一writer復帰・元証拠保存・入口復元。戻せないeffectの実行を切替に混ぜない。新規秘密、ネットワーク公開、provider変更、追加費用なし。将来外部API/MCP化はadapter交換可能にするのみ、実装対象外。ログには個人情報・秘密を含めず既存保護Artifactへの参照。CLI版・入力契約・テストを固定し、版更新で再利用証拠の適用範囲を明示。

# 11. 暫定案からの再レビューと統合差分

暫定案：既存Planner/Continuationを利用し、外部CLIで開始・next・実行・評価・継続を一括化。Taskrail/Taskgraph/XStateを候補とした。<br />二次レビューで抽出した不足と本書反映先：

| 指摘 | 統合した修正 |
| --- | --- |
| 旧版保全をbranchだけで済ませる | §3/7/10：state/owner/実行ID/single writer、shadow/canary/rollback |
| API呼び出しやGPT強制再開を暗黙に期待 | §5/7：AI\_REQUIRED、再接続、強制可能範囲の明確化 |
| URL/CIを完了とする | §8/9：実原本・実用受入・証拠レベル |
| 送信途中crash・二重実行・競合 | §7：dispatch intent、CAS、readback、unknownの保留 |
| 失敗の古い証拠で方法を誤停止 | §2/7/8：PR443/444の回帰とsettlement |
| 9規則/正式12が曖昧なまま新基準化 | §3/9：原文回収を正式切替条件とし新基準は追加のみ |
| 並列の数だけを実績とする | §7/9：実働・依存・Host枠・独立実装の分離 |
| 公開資産導入が重複基盤になる | §4：実装方式優先、既存Python、ライセンスと最小コード採否 |
| 一部障害/工期が要求削減に転化 | §7/8/計画：独立工程継続、critical path改善、全条件保持 |
| 実運用の比較分母が異なる | §9/計画：同条件、比較課題分離、時間と介入と品質 |
| Notionが第二Currentになる | §3：正本所有の分離 |
| 自己監査を独立レビューと称する | 本書の二次レビューはGPTによる設計内レビュー。独立実試験は計画で実施 |
| 残存不確実性：旧12原文、現行の全ファイル/全公開資産コードの精査、実際のstate CAS/Runner利用可能性、比較対象の認可・初回実機時間。これらはW0で原本確認し、真正な未確認事項以外の実装を妨げない。現行CU40に対する変更は実施していない。 |  |

# 12. 既存規則・設計の直接対応（統合レビュー追補）

| 旧9規則 | 実行機構 | 反証試験 |
| --- | --- | --- |
| 1 マッピング | D02/D04、全要求→依存→実装→証拠 | V02：孤立要求を残したfinish拒否 |
| 2 過剰再確認禁止 | D01/D07、変更・不足時だけ読取 | V13：同一版の重複取得計測 |
| 3 並列 | D04/D06/D09、readyと実資源 | V07：衝突・実重複時間 |
| 4 過剰検証禁止 | D07、影響閉包に限定 | V10/V15：非影響証拠を再利用 |
| 5 障害対応効率化 | D08、元ID・結果照合・方法変更 | V06/V09：再送/ループ抑止 |
| 6 目的すり替え禁止 | D02/D03、Goal固定とeffect照合 | V02/V08/V12：部分成果で閉じない |
| 7 未完成中断禁止 | D09/D12、ready維持、finish拒否 | V04/V05/V11：実際の次操作 |
| 8 過剰細分化禁止 | D04/D05、実利用単位の作業束 | V04/V13：Tool往復・成果の粒度 |
| 9 合格検証の繰返し禁止 | D07、revision/condition/変更パス | V10/V15：有効証拠保持・影響分のみ再検証 |

旧採用設計§6のA–FはそれぞれA01/A15、A10、A03–05/A07/A09、A11、A10/A12、A06/A08/A14/A15に投影する。旧§6 A–Fを正式12原文と同一視しない。

現行の文書上の「外部driver・新規gate禁止」は現行CU40に引き続き適用する。Masterの今回の決定で独立版の制御ランタイムの設計が認められたが、既存Hostの認可を上書きする新ゲートや現行版への無断適用は認められていない。新版の状態遷移guardは認可の代替ではない。

公開資産取り込みの確定範囲は設計パターン。直接コードを取り込んだと報告するには、実際の差分・原本SHA・ライセンス・試験を示す。今回の設計調査では公開仕様・CLI契約と現行中核Source・PR差分を確認したが、全19公開Repoの全コード比較や実機ベンチマークは未実施。
<!-- END ORIGINAL NOTION CONTENT -->

## 採用設計の補足：実行境界と完成主導（2026-12-11 Master指示）

この補足は既存D04/D05/D07/D08/D09/D12・A05/A07/A11–13の解釈を明確にする。原文、全要求、権限、受入、既存Workspace §6を保持し、新規制御主体・規則・ゲートを追加しない。

- GPTは開発責任者として全受入から逆算し、既存計画に沿って着手前に独立作業の方針・依存・実装対象・検証・再利用・次の補充を内部で選定し、実行可能な独立作業を初回から同時投入する。最初の通信可能境界で具体的作業説明と実状態・外部評価を一体表示する。各作業の完了結果を随時回収・評価し、全作業の終了を待たず空いた枠へ次の実行可能な作業を投入する。説明、マッピング、Agent Loopの使用、復旧、試験、Revision、作業時間は完成の手段であり、それ自体を成果判定としない。時間目標は未完成の短時間自主終了を防ぐ管理値で、全受入達成後の時間消費は不要。既存技術判断をMasterへ転嫁しない。
- D09/D12の実行境界：Runtime内部関数の返却やGPT作業予約を、通常GPT/Freecodeが実際に操作可能なpacketを受領したことと同一視しない。独立した先行作業が完了して新しいGPT作業がreadyになった場合、実際のCLI/Host/connector経路を通じてpacketが利用可能になること、実作業・submit・advance・次実作業へ進むことを検証する。Python workerの終了待ち、CLIプロセス寿命、結果配送の待機は区別する。必要な場合は既存の許可済み非同期実行・原本回収・分割を再利用し、元ID・排他・保護Writerを維持する。未追跡の常駐処理や新しいAI起動で代用しない。通常CHAT終了後の再起動は実際に提供される機能の範囲でのみ成立とし、制御不能な上限は保存・再開として扱う。
- 自己適用は実利用・完成を進めながら行い、実Sourceと呼出元、実行証拠で確認した不足だけを修正する。公開資産は現行資産との同等受入・接続コスト・完成までの総残工数で比較し、再利用で短縮できる場合に採用する。検証済み資産の再調査や別方式の重複実装は行わない。

## 実用完成への接続方針（Rev823監修・2026-12-11）

既存D01–12、A01–15、旧12/8/9規則、保護境界及び既存補足を維持する。Rev823で隔離T19/T20が実行されたが、正式InstalledRuntimeの呼出元・所有者能力・正式比較が未成立であり、並列実働も未達。部品追加ではなく利用経路の完成を優先する。

- 正式接続の所有者認可は候補SHA・Session・配置に厳密に紐付く。審査中のContabo候補と開発中の候補を区別し、審査対象をむやみに更新しない。既存認可で利用可能な固定候補の縦断試験を先行し、最終候補との差分は既存の所有者手続きで再認可・影響分検証する。旧認可の転用、自己認可、保護Writer認可との混同は禁止。既存認可が未成立の操作のみ保留する。
- 既存Runtime/CLI/Work Routineの主従を維持し、既存の所有者実行入口からInstalledRuntimeを実際に呼び、既存権限確認・単一Writer・adapter・独立検証を接続する。fixture callback、呼出元のない入口、packet表示だけでは実利用成立としない。正式接続待ちの間も許可済み隔離環境で実ミッションを完結させる。
- 作業の状態履歴と実成果を区別し、既存replanの最小影響範囲を使用する。完了済み証拠を再利用し、依存先の別名生成や過去作業の再生成を成果としない。個別要求の独立判定を全体採用判定から分離し、正式条件の不足は保持する。
- A07/A13の判定は自発的な初回実Tool投入と最初の通信可能境界での具体説明・評価付き一体表示、独立した有意な作業の重複、CI/Host待機中の別作業、完了枠の補充、Masterの追加介入の実証を用いる。既存計測では同種Toolと異種Toolの重複を区別し、同一clock・非競合資源の実原本を使用。予約、短いpatch適用、CI内部並列、説明を独立開発全体の証明にしない。実CHATの推論並列は証明不能なら不明とする。新しい管理基盤・規則・認可gateは追加しない。

**AI実成果完成の接続契約（2026-12-12監修 #7640519975）**：D06/D07/D08/D09/D11/D12の既存機能を、通常GPT/Freecodeの原要求取得→実packet消費→実Tool/原本→独立評価→必要な修正→次作業→完成へ結線する。正式T02は保護Writer・Host effect・正式反映の前提であり、許可済み候補実装・隔離実案件・独立評価準備の着手条件ではない。原Rev934の13組26未着手は実行と独立確認の組であり、未結線のowner_execution_readbackを一律Host effectにしない。既存のtyped Host/receipt、checkpoint、comparison、ZERO、formal audit、採用判断の各原本と意味に対応する評価を用い、同一元Goal・操作ID・digest・実依存・独立認可を保持して適用する。実行可能な場合は実Toolを投入し、無認可の効果・汎用PASS・別名の大量生成・復元/CIのみで正式完了としない。通常の技術判断はAIが担い、真正な認可・採用・切替の承認は既存境界を維持する。比較の失敗/打切りも実測原本として残すが品質や正式受入にはしない。全139要求、旧12/8/9、D01–12/A01–15/V01–15と既存独立評価基準は削減しない。

## CHAT上の並列実行表示（2026-12-12 Master最新決定）

既存D12/A07にWorkspace §6.2/6.3の最新共通規則を適用する。1 CHATの独立開発実働は最大3系統（A〜C）とし、実行可能なら3系統を維持する。既存の機械Runner/Host容量は変更しない。内部選定・認可確認→実行可能な独立最大3作業を初回実Tool投入→最初の通信可能境界で具体説明と実開始・戻り結果に基づく評価付き全体表示を一体化（開始不能枠は適格作業に差し替え、開始未観測はUNKNOWN）→各系統の完了/回収/失敗ごとに評価付き全体表示・具体的中間説明→次作業即投入・全体表示。長時間完了がない場合の追加表示は可能な通信境界に限る。未着手一覧・予約を実装開始証明にしない。表示は共通規則のUnicodeアイコンと短いplain行、既存progress_lines/progress_update_lines/progress_cursorを利用する。既存実行中操作を取り消し・再送せず元IDを保全し、3系統以内に収束後は上限内で補充する。全受入、実行原本、依存、認可、既存開発優先順位を維持。表示のための製品UI・別管理基盤・無駄な照会を追加せず、CHATへの直接push・一定間隔更新・実推論並列を保証しない。

### 外部評価と連携表示（Master確定・2026-12-11）

既存D06/D07/D09/D11/D12、A04/A05/A07/A10/A13の責務に統合する。1 CHAT最大3系統、開始説明→実投入→外部評価付き開始確認→外部評価付き中間全体/個別更新→回収・評価→即補充、各系統の完了/回収/失敗イベントを主契機とし、一定時間ごとの表示は必須条件にしない。Contabo外部Runtimeが同一Goal/revision/action/operationと真正な開始・生存・終了・原本回収・独立評価を照合し、既存 _status/plan_view/_state/validate_receipt/measured_work/work_receipt_reader/native_work_view/progress_lines/progress_update_lines/progress_cursor を再利用して状態行と判定を同時返却する。各行VERIFIED/UNKNOWN/MISMATCH、別項目で真正な同一clock・非競合資源の実重複と実補充を評価。過去累積・予約・読取・CI・GPT申告を実装並列証拠にしない。真の外部観測がない直接Tool/推論は不明。原本欠落・古い状態は観測時刻/revision・理由を返し、表示cursorは証拠/認可にしない。CHATは生成行を表示し、実画面配送の確認は別。中間判定にGit commitを要求・照合根拠として使用しない。コミット・実差分・必要試験は最終成果判定のみで照合し、通常の必要なSource保存・CIは維持、報告のためだけのcommit禁止。既存正式ownerの原本供給接続と一体で実装し、別台帳・新監視・別UI・余分なTool往復・新認可を追加しない。全既存受入/依存/認可/機械容量を保持する。

**元正式工程の共通結線と採用前評価（監修 #7642218390）**：元Rev934の13組26操作は現役マッピングと真正な改訂履歴、要求集合、資源、効果、実行／独立確認の依存を共通識別する。未結線の識別と実能力成立を区別し、正式Ownerの権限・Current/Writer・候補pin・元原本による照合を既存予約／reconcileに統合する。RunnerのHost結線は元実行操作からの実際の依存付替えと元request原本、用途に合う独立評価を要求する。T24の採用前評価では元要求への全対応と適用digestを保持し、監査自身・後段の採用決定・承認後切替だけを明示的に分離して実成果を独立評価する。T25を含む他の実行条件を免除しない。監査が実施されたという観測は正式合格ではない。最終audit_acceptance/finish/正式独立監査は全条件を従来どおり要求し、真正Master採用決定、限定切替、復帰の承認境界を維持する。返却イベントには実操作ID・評価・対応する原本参照と次の作業を含めるが、画面配送・実Tool開始・補充は実consumerから独立確認する。ZERO検索は元requestと正規イベントの照合を区別し、陽性イベントから別requestの成功や正式合格を推定しない。
