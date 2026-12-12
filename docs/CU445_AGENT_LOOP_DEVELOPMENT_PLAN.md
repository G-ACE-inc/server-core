# CU40次世代版｜超時短・実装並列開発計画 v1.0

> CU445 #445 / 2026-12-11 JST Master-directed relocation. On adoption of this documents-only PR and the corresponding CU445-scoped Rule #17 exception, this repository document is the adopted specification/plan for CU445; the Notion source below is historical. The original content is retained verbatim below, including historical statements about authority, proposals, and non-implementation. Only the authority location changes; all original requirements, IDs, dependencies, tests, old 12 missing-original condition, historical decisions and production cutover gates remain. No change to CU40 or other CUs. This document is not runtime evidence or adoption of the product.

- Owning Current: [CU445 #445](https://github.com/G-ACE-inc/server-core/issues/445)
- Corresponding canonical document: [Design](CU445_AGENT_LOOP_DESIGN.md)
- Original Notion page: https://app.notion.com/p/432cdcf128e48178a1a7c6a354d8b50b
- Original last-edited timestamp: 2026-12-10T01:04:41.397Z
- Original page content: 135 lines; exact Notion-flavored Markdown, no summary or requirement substitutions. Notion mentions retain their original URLs in the preserved content.

<!-- BEGIN ORIGINAL NOTION CONTENT -->
対応する設計正本：<mention url="https://app.notion.com/p/432cdcf128e48163922acdb5c3b59962">CU40次世代版｜外部実行型Agent Loop 統合開発設計 v1.0（正本）</mention>。D/Aの定義は設計正本を参照する。

版：v1.0／2026-12-10 JST／Master決定に基づく外部実行型Agent Loopの独立開発計画正本。現行CU40（PR415〜444と有効な後続成果）を維持し、次世代版を短期で実用完成させる。今回の作業は設計と計画の登録のみ。実開発・登録・本番変更は未実施。識別名・所要時間・閾値は本計画の技術提案、正式製品名は未確定。

# 1. 成果物・実行原則

成果物は通常GPTが既存GitHub/ServerTerminal経由で使用できる独立した外部実行型Agent Loop。既存CU40のPython部品と試験を取り込み、公開資産は必要な実装方式/関数のみ採用。既存製品の完成を目的とし、Loop改良自体を目的にしない。全旧要求・9規則・12正式受入・8残存投影・追加A01–15を維持。現行版破壊、新規DB/scheduler/外部AI、有料API、権限拡張、別製品の無断開発なし。設計・試験・実行の対応は本計画のW/T IDを既存Current/Work Graphに投影し、別台帳を作らない。採用済み設計と現在のSource/CI/Hostの証拠は[現行CU40 Current](https://github.com/G-ACE-inc/server-core/issues/40)・[PR444](https://github.com/G-ACE-inc/server-core/pull/444)・[Rule #17](https://github.com/G-ACE-inc/server-core/issues/17)・[Workspace §6](https://github.com/G-ACE-inc/server-core/blob/main/docs/G_ACE_WORKSPACE.md#6-development-routine)を参照。

# 2. 時短方式・工期

全面書き直しや公開資産を一括インストールする方法は採らない。現行Planner・Continuation・Host送受信・CI・原本検証を維持し、既存関数を呼ぶ薄いPython runtimeとadapterを先に繋ぐ。最初から小さな縦断動作（start→機械action→実結果→GPT action→submit→next→finish拒否/合格）を通し、以後は未達受入単位で拡張する。旧資産をコピーする場合も固定SHAと回帰を維持し、互換に使える場合はimport/adapter優先。重複基盤を作らない。公開部品の採用判断は1責務につき既存/設定/公開/自作を比較し、差分LOC・依存数・統合試験・実行待ちを含む最短経路。先行調査だけでターン終了しない。<br />工期目標（初回実開発の着手T0からの実働目安、実測ではなく計画値。既存Host上限・実CHAT/CI待ちに依存）：W0 0〜45分、W1〜W3 45〜180分（独立並列）、W4 180〜300分、W5 300〜420分、W6 420〜540分。最短1実働日（約9時間）を目標とし、旧12原文・許可済み実案件証拠が揃わなければ正式切替時間は確定不可。時間を消費する目的で待たない。30分を要求する既存継続開発タスクが適用される場合は実働の目標として尊重し、完成/真正制限以外で短時間終了しない。CHATが終わっても保存済み実行は保持、AIが必要なら次回接続が必要。自動タスクの新設・変更は本計画に含めない。<br />各Wave着手で実行可能数・全残存受入・critical path・既存再利用・実並列・実行後補充を内部選定し、適格作業を初回から実投入、最初の通信可能境界で説明と評価付き実状態を一体表示。目標を超過したときは原因（待ち・再作業・資産不適合・スコープ競合・実制限）を実測で分解し、同じ受入のまま方法変更。未達を削る/勝手な期限延長/完了捏造は禁止。受入まで作業を進めるが納期保証ではない。

# 3. W0：基準凍結・実装の足場（T0〜45分目標）

| ID | 具体作業・資産 | 依存 | 完了証拠 |
| --- | --- | --- | --- |
| T01 | Manifestの必須development_entry→GPT\_CHAT/LOAD\_SCOPE/#17/§6/現行Current/latest adopted SHAを確認。CU40の全累積要求・旧12承認原文の探索履歴から未探索の権威ある原本のみ確認。未回収は別要件として保持 | なし | baseline SHA/9規則/8残存/原文status、変更なし |
| T02 | 既存親Repo・owner・active PR/branch・実パス・dirty/stash・登録状態を確認、独立開発scope/namespace/単一writerを既存手続きで確定。現行版を凍結するのではなく現行開発の有効な更新を保持し、次世代の固定参照SHAを使う | T01 | §4.1/4.2 preflight、隔離場所、旧版hash/readback。別トップレベル作成なし |
| T03 | 現行Python source/CLI/テスト、Work Graph/Current保存、CAS/排他、command\_prepare、Host実行/受付/結果/CI/ZERO adapterの関数と呼出元、現行の未実装境界を棚卸し | T01 | D01〜D12ごとの実ファイル・関数・依存・既存テストmap |
| T04 | Taskrail cmd/internal、Taskgraph src/tests、Agent Harness CLI、XState/LangGraph/Symphony/Spec Kit/OPA必要箇所を現物照合。固定SHA/license/NOTICE/依存/移植コスト/代替、必要な場合だけ安全な隔離試験。既存Pythonで短縮できる責務は再実装しない | T03の該当責務 | asset採否・版・採用関数・根拠、license未確認コードなし |
| T05 | D01〜D12・A01〜15と9/12/8/累積を既存mapに結合、実際の受入対応のないtask・依存cycle・未確定権限の検出。既存98/86相当の回帰をbaseline採用し差分だけ再試験 | T01–03 | 対応表、旧版未変更、W1〜3のready packets |
| T01の旧12原文回収が失敗してもT02〜T05及び安全な実装を止めない。全面切替だけ保留。T03とT04は対象単位で重ね、全棚卸し完了待ちを作らない。 |  |  |  |

# 4. W1〜W3：独立並列実装（45〜180分目標）

実際の資源・共有ファイルを確認して1 CHATあたり最大3の独立開発作業束を選択し、異なるpath/ownerに分ける。A/B/C/D等の既存論理分担は削除せず、空き枠への補充で全範囲を処理する。仮の論理パスはD番号であり実ファイルはT03で確定。既存Planner/Continuationのファイルは原則直接変更せずadapterで呼び、必要な互換修正は隔離版内でのみ行う。

| ID | lane・具体作業 | 依存 | 受入/成果 |
| --- | --- | --- | --- |
| T06 | A：D01/D02 Entry・goal state adapter。原要求・Profile・revision・既存snapshotを読込し、差分だけ更新、旧版scope混入を拒否 | T02/03 | A01–03/A06：既存goalでstart/restart、stale拒否 |
| T07 | A：D03/D09 明示状態遷移・policyの機械判定、finish guard、state CAS/claim/intent/receipt紐付け。XState/Taskrailの遷移方式を既存Pythonで実装 | T06 | A06/A08、状態表とnegative test、旧9/12保持 |
| T08 | B：D04/D05 既存plan\_goal\_actionsとpending\_bindingを呼び、DAG・代替route・資源競合・packetを構成。Taskgraph/Spec Kitの依存/coverageを既存mapに投影 | T03/T05 | A07/A09/A15、既存98回帰＋欠落/循環/競合 |
| T09 | B：D12 GPT packetとsubmit（候補）接続、必要最小情報・Do/Do not・実作業・テスト・返却。曖昧な生成物は再計画へ | T08 | A03/A05、候補≠合格 |
| T10 | C：D06 既存command\_prepare・既存Host/GitHub/CI adapter、許可済み定型操作のexecute/readback、実Request ID/Run/Artifact、明示的な非対応route | T03/T02 | A03/A04/A06、送信重複なし、dry run/隔離実操作 |
| T11 | C：D07/D08 resume/verified\_output\_evidenceを再利用し、pending settlementと原本hashを評価、PR443/444の挙動維持 | T03/T10の契約 | A09/A10/A15、既存86回帰、未確定の正負混入拒否 |
| T12 | D：D10/D11 隔離と試験資産。旧版非変更検査、既存テストベース、比較用入力/期待/観測、時間・介入・並列実績の収集 | T02/T05 | A01/A13/A15、既存結果再利用、比較fixture |
| T13 | E（独立可能時）：旧12原文の未探索source、原本証拠適用性、ライセンス・保護観点の負試験設計。実装を妨げずA02を解決 | T01/T04 | 原文取得又は具体的未回収理由、実装laneとして偽装しない |
| A/B/C/Dは契約schemaを先に共有し、共通schemaの編集者は1名（GPTが所有）に限定。CI待ちはT07〜12の別作業・修正に使う。Hostの実行並列は既存上限・同一資源lockで制限。3系統のラベルを付けただけで並列合格としない。各lane終了→次の依存解放済みtaskを即補充。 |  |  |  |

# 5. W4：統合・障害修正（180〜300分目標）

| ID | 作業 | 依存 | 実結果 |
| --- | --- | --- | --- |
| T14 | start/advance/submit/reconcile/recover/status/finish/pauseを薄いCLIに統合。advanceで機械処理を連続反復し、AI\_REQUIRED packetを返す。既存実行予算内で安全に終了しstate保持 | T07–11 | D09、A03–05：縦断動作（まず隔離、次に実Host） |
| T15 | atomic claim/CAS、dispatch intent、送信前/送信後/結果保存前crash、重複・順序逆転・scope改定・不明副作用の故障注入。既存ID/台帳から回復、unsafe自動再送拒否 | T14/T12 | A06/A08/A09：負試験と回復証拠 |
| T16 | 並列ready refill・共有resource・依存cycle・別route・NO\_PROGRESS・待機中独立実装の検証。実行可能な異なる操作のタイムラインを採取 | T14/T08 | A07/A09、実並列と待機を分離 |
| T17 | 現行回帰とsource/CI、証拠影響範囲を照合。両Hostで既存経路の隔離版テスト、長大UTF-8・原本照合は既存証拠適用性確認＋影響分のみ | T14/T11/T12 | A01/A10/A15、CIとlive別 |
| T18 | 障害を修正し再試験。受入未達をD/Taskへ戻し、同一失敗方法の反復を避ける。機械的な試験に外部AI不要 | T15–17の個別結果 | 不合格→修正→実回帰、残未達一覧 |
| 統合した縦断CLIで実際に次の操作が動くまで、部品実装やCIだけでW4完成としない。 |  |  |  |

# 6. W5：実CHATと実案件比較（300〜420分目標）

| ID | 作業 | 依存 | 合格 |
| --- | --- | --- | --- |
| T19 | 通常GPTから既存GitHub→ServerTerminalで隔離版を起動。同一ターンで2回以上ACT→OBSERVE→DECIDE→ACT、1 advanceで2以上の機械効果、AI\_REQUIREDで実コード候補→submit→検証→次作業 | T14/T15 | A03/A04/A05、実Tool/receipt/原本、fixture不可 |
| T20 | 明示中断/タイムアウトの安全試験。別CHATでMasterに全文再貼付させず同一Goal/次作業を復元。AI再接続の制約を区別。旧pending IDを照合して重複なし | T19 | A06/A11、native相関の証拠レベル明記 |
| T21 | 認可済み実案件の同等課題を現行版と次世代版で比較。同じ起点SHA/要求/モデル/Tool/費用・権限/負荷帯。独立隔離の同等ミッション又は実許可された独立作業。Lordを勝手に改変・再実行しない。shadowはread-only | T17/T19 | A07/A12/A13、元要求の実用合格 |
| T22 | 既存ZERO/Host/Source/CI/Artifactを同一Goalと相関しreadback。実利用経路と欠落を特定。Masterの再指示・通常技術判断要求の回数を記録 | T19/T21 | A10/A12/A13、canonical-downstream証拠 |
| T23 | 比較で弱い指標/未達があれば該当D/Tに戻り方法修正、対象受入を再試験。実案件未許可・元12未回収ならそのゲートのみ保留、独立試験継続 | T20–22 | 全未達の実証的分類、受入表更新 |

# 7. W6：採用準備・安全切替（420〜540分目標）

| ID | 作業 | 依存 | 合格 |
| --- | --- | --- | --- |
| T24 | 原12・9規則・累積・8残存・追加A01–15の全対応/証拠を検証。旧12原文未取得・実CHAT/製品証拠不足なら正式切替不可 | T18–23/T01 | 全項目個別判定、未達を消さない |
| T25 | canary/rollbackを隔離環境で実演。single writer、旧版pending drain、互換移行、失敗時旧入口復帰、未決ID保持、元証拠保存。現行本番を変更しない | T17/T20 | A01/A14、復旧後の実操作証拠 |
| T26 | 最終比較・移行差分・保護境界・ロールバック条件をMasterに提示。旧CU40は残す。採用可否はMaster。未承認でlive切替しない | T24/T25 | 採否に必要な証拠、全Gate結果 |
| T27 | Masterが正式採用を明示した後のみ、承認範囲の既存適用入口を限定切替、実稼働readback、問題時rollback。正常な限定実運用の確認後に全面切替を判断 | T26＋承認 | A14、運用後確認、旧版復帰可能 |
| W6の採用準備と実切替は区別する。現行CU40を削除する工程は存在しない。新方式の実装完了を製品受入や切替完了に置き換えない。 |  |  |  |

# 8. 検証マトリクス（Aは設計の追加受入。旧12とは別）

| Test | 試験/失敗系を含む期待 | 対応 |
| --- | --- | --- |
| V01 | 旧版before/after blob・route・state・owner差分なし。隔離から旧本番に誤書込拒否 | A01/T02/T12/T25 |
| V02 | 9規則原文と旧12承認原文・累積要求全件にD/T/Vと証拠、孤立要求ゼロ。原文不明はMISSING | A02/T01/T05/T24 |
| V03 | 実GPT→GitHub/Host操作を実IDで確認、偽URL/別Goal拒否 | A03/T19 |
| V04 | 一度のadvanceで2以上の実機械operation→observe→next、返却は集約＋原本ref | A04/T14/T19 |
| V05 | AI\_REQUIRED→実装候補→submit→試験合格/不合格→次task、自己申告完了拒否 | A05/T09/T19 |
| V06 | 2並列claim、重複submit、stale revision、unknown、3 crash境界、scope supersedeで副作用二重ゼロ | A06/T15/T20 |
| V07 | 1 CHATあたり最大3の独立作業束（可能なら3）、利用可能枠で実重複時間、競合抑止、待ち中別有意作業。単独GPT実装とHost処理を分離 | A07/T16/T21 |
| V08 | finish未達拒否、owner/path/secret/承認/別CU/未採用設計の負試験、実認可が優先 | A08/T07/T15 |
| V09 | 元失敗fingerprintの再試行抑止、実証ある変更strategyで復帰、別独立task継続、目的維持 | A09/T08/T11/T16 |
| V10 | request/run/attempt/source/hash/UTF8/exit一致、CI cancelled/stale/partial、原本欠落、ZERO readback | A10/T11/T17/T22 |
| V11 | 別CHAT・中断復元後の本当に異なる次Toolと元Goal、元操作再実行ゼロ | A11/T20 |
| V12 | 実認可済み製品課題の全受入と実利用、部分CIのみ拒否 | A12/T21/T22 |
| V13 | baseline/nextの同等条件比較、時間/Tool/介入/品質、欠落分母を非合格とする | A13/T21/T23 |
| V14 | canary・rollback・両版のsingle writerとpendingの安全移管、旧版実動 | A14/T25/T27 |
| V15 | Planner98・Continuation86相当と後続有効回帰、既存source/Host protection退行なし | A15/T17 |
| 負試験は隔離された安全な入力で実施。旧実機合格が適用可能なら再実行しない。変更された境界のみ追加検証。全要件に対応するテストが揃うことと合格することを区別。V01〜V15は未実施。 |  |  |

# 9. 比較と採用基準（新規提案閾値）

同等難易度・同じ受入・同じ初期状態・権限・モデル・Tool条件で原則3組以上の実用課題を比較。課題ごとの開始時刻、実作業/待ち/AI再接続、完了、CI/Host、独立並列時間、Master介入、コストを記録し中央値と全失敗を併記。条件差・未完成試行・失敗を除外しない。実案件を増やす権限がなければ不足分をNOT\_MEASURED、正式切替はしない。旧版未完成試行は打ち切りとして比較し、完成時間の比率を捏造しない。実運用で確認した完成率は100%（採用対象課題の全受入。一般の全開発の成功保証ではない）。

| 指標 | 採用目標（未実測） |
| --- | --- |
| 品質・受入 | 旧正式12全件、9規則、8残存の正式解決、追加A01–15全件、全比較課題の元要求100%、新規重大回帰0 |
| 安全 | 無許可effect/重複副作用/旧版破壊/誤完了0 |
| 総所要時間 | 同等の完成対で中央値30%以上削減を目標、退行しないことを必須 |
| Tool往復 | 同等完了課題で中央値30%以上削減を目標 |
| Master介入 | 通常コマンド入力0、同等課題の再指示中央値50%以上削減を目標。旧版0なら0維持 |
| 並列 | 独立可能な工程を実測し、旧版より有効待ち時間削減。並列数だけでは合格しない |
| 継続 | 中断復元ケース100%、機械操作の自動連続実行、AI\_REQUIREDを正しく返す |
| 費用 | 追加有料AI/API費用0、既存Actions/Host資源・権限内 |
| 正式切替の必須条件は品質/安全/継続/費用と実測の速度・介入の改善（速度または介入の少なくとも一方は実改善、他方の非退行）。30%/50%等の目標未達時は理由・実データを示し改善又はMasterが採用判断。旧12を削減する例外なし。Masterの切替承認を必須とする。機械処理時間の短縮とCHATの強制継続を混同しない。 |  |

# 10. 実行中の運用・終了契約

各タスクは要求→設計D→作業T→実ファイル/関数→V→証拠→残作業を既存Currentに対応付ける。実行可能なものを即投入、結果待ちの独立task補充。検証済み文脈を再利用し毎ターン全読込しない。既知のTool不具合は元のrequestから回収して元作業へ戻る。失敗時は方法/資産/依存/粒度を変える根拠を明示して実行。障害だけの報告、調査だけ、CI待ち、記録だけで終了しない。実際の制限、Master明示中断又は保護判断は対象操作のみ停止。全独立作業が阻害された場合は正確な理由、証拠、最小復旧条件と次packetを保存。実行済みと未実行、Source/CI/Host/実CHAT、設計/計画/採用を分離。現行版を保持するため両版への同一effect投入禁止。新しいCHATが起動しても旧Currentを上書きしない。<br />次の実開発依頼に対する最初の実行：T01–T05の現物確認を差分で行い、独立したT06/T08/T10/T12のreadyを同ターン中に投入する。設計だけを繰り返さずT14の縦断CLIの実稼働を最優先にする。

# 11. 暫定計画の二次レビューと統合

暫定の「資産調査→部品実装→統合試験→切替」では不十分だった。レビューで①元12不明を停止条件と誤適用する危険、②owner/既存パスを決めずに新Projectを作る危険、③部品完了が製品完成にすり替わる危険、④機械並列とGPT並列の混同、⑤送信途中のcrash、⑥試験分母の不一致、⑦同じ製品の二重実行、⑧GPTの応答終了を強制防止できない点、⑨切替承認と復帰、⑩時間保証の捏造、⑪公開ライセンス/依存コスト、⑫旧証拠の再利用と影響差分、を洗い出した。T01–05で正本/所有/資産、T06–18で隔離と実行・障害、T19–23で本物のCHAT・比較、T24–27で旧12/新受入と安全切替を対応付けて統合した。V01〜15で全追加A01〜15をカバー。自己レビューであり第三者や実機検証を行ったものではない。<br />未解決：旧12の承認原文、既存状態保存のCAS/原子性の実装確認、全公開ソースの固定版/直接コード移植可否、実案件の比較許可・同等条件・実測、実際のCHAT/Host/CIの時間制限。W0以降で現物に照合する。設計の目的・受入を変更する承認は別途必要。今回、現行CU40/GitHub/Hostへの変更はゼロ。

# 12. 実装責務と工程の完全対応（統合レビュー追補）

| 設計責務 | 実装Task | 検証 |
| --- | --- | --- |
| D01 Entry | T06 | V02/V03/V11 |
| D02 State/Mapping | T06/T07 | V02/V06 |
| D03 Policy | T07 | V08 |
| D04 Planner | T08 | V07/V09/V15 |
| D05 Generator/Packet | T08/T09 | V04/V05 |
| D06 Runner/Adapter | T10/T14 | V03/V04/V06 |
| D07 Evaluator | T11 | V08/V10/V15 |
| D08 Continuation | T11/T14 | V06/V09/V11/V15 |
| D09 Runtime Controller | T07/T14 | V04/V05/V06/V09 |
| D10 Isolation/Cutover | T02/T12/T25/T27 | V01/V14 |
| D11 Observation | T12/T17/T22 | V10/V13 |
| D12 Native GPT integration | T09/T19/T20 | V03/V05/V11 |

最短クリティカルパスは所有/接続確認→既存Planner・Runner・Stateのadapter→T14縦断実行→T19通常GPT実操作→T21実用受入→T24/T25採用準備。旧12原文の不足解消は独立laneで並行し、正式受入・切替だけを阻害する。W0の結果でCAS/Runnerが不成立なら、当該adapterを修正するかGPT手動action packetへ限定し、実際の自動連続実行条件が達成するまでA04/A06を未達とする。機能削減で合格させない。

工期の9時間、比較3組、30%/50%は今回AIが設定した暫定管理値（Master確定済み納期ではない）。初回実装時に観測した実時間と残依存で再見積りし、完成条件を削らずに時短策を選ぶ。
<!-- END ORIGINAL NOTION CONTENT -->

## 開発計画の補足：既存工程の実行・受入境界（2026-12-11 Master指示）

設計の「実行境界と完成主導」補足を既存工程へ適用する。既存T01–27、D01–12、A/V各15、旧12・8・9規則・累積要求を保持し、新規工程や管理台帳は追加しない。

| 既存工程 | 実行・検証の補足 |
| --- | --- |
| T08/T09 | 全体完成を優先し、既存対応関係から実行可能な独立作業を選択。内部で方針・依存・認可を確認し、適格な独立作業を初回実投入。最初の通信可能境界で具体説明と外部評価付き実状態を一体表示。観測・予約・説明を実装と区別する。 |
| T14/T16・V04/V05/V07 | 同じRuntimeの実CLI/Host/connector境界で、速い独立作業の結果を回収し、無関係な遅い処理を待つ必要なく次GPT作業が利用可能となり、実作業開始・成果提出・後続実行へつながるか検証する。内部関数試験と呼出側実測を区別し、問題が実証された場合だけ修正する。競合・資源制約・元IDを保持。 |
| T19/T20 | 通常GPT/Freecodeの実際の作業消費・submit・advance・次作業、上限時の保存・別CHAT再開を実証する。復元成功だけで継続合格としない。自動再起動の能力は未実証のまま主張しない。 |
| T21–23 | 同等条件の実案件完成・介入・総所要時間・品質の比較を優先し、実利用で判明した欠陥を該当工程へ戻す。既存合格を反復せず、認可待ちは該当操作だけ保留。 |

内部選定した並列方針と実投入・初回一体表示の実績を既存Workspace §6に従い照合し、完了した作業から次を補充する。開発時間は完成の代用ではない。Rev609以降の実際のCurrentを起点とし、接続・実利用・全受入を優先する。正式採用・切替の既存Master承認境界は変更しない。

## Rev823以降の完成優先実行順（2026-12-11監修）

T01–27、V01–15の原依存・合格条件、全要求と旧12/8/9規則は変更しない。正式採用と隔離実利用の証拠を区別し、以下の実行単位で既存計画を遂行する。新しいTask ID・台帳・制御主体は追加しない。

1. T02/T06/T07/T10/T11：既存Control #10・PR449/450所有者経路で、既に申請された正確なContabo候補pinの審査・配置・実readback、Receiverの正規参照、独立Writer/実行/評価能力を接続し、既存InstalledRuntimeの実呼出元から縦断動作させる。pin審査を無関係な候補更新でやり直さない。固定候補と最新候補の相違は保持し、最新正式運用前に実差分と再認可を確認。認可されていない操作は実行しない。
2. T14–T21：認可待ちと独立に、許可済み隔離経路で実際の未完成ミッションを、初期要求から実Source生成/修正、試験、独立評価、次作業、完成まで通す。T19/T20の既存観測を再実行しない。T21の3組は既成patch再適用で代用せず、同等条件で両方式が実際に課題を遂行する。正式実利用との差は未達として保持する。Lordその他のCUは無断変更しない。
3. T16/T22：実行可能な最大3独立作業束（対象・依存・成果・検証・補充）を内部選定し、初回から実Toolを同時投入する。最初の通信可能境界で具体説明・実状態・外部評価を一体表示する。最初の完了から結果評価・次作業補充を実施。既存実行原本から区間・資源・次操作・Master追加指示前後を照合し、CI/Host待機中の有意な別作業を確認。利用可能数が少ないときは実依存・競合・認可に基づき理由を示す。無意味な並列や時間稼ぎはしない。
4. T17/T23/T24/T25：既存の原本・Source・回帰・個別評価を要求に直接対応させ、適用可能な証拠をまとめて独立判定する。未決原本は同じIDで扱い、不明を合格へ変えない。旧12承認原文の不足と正式接続未達は該当正式判定のみ保留。再計画は実変更の必要範囲だけとし、下流の大量再生成・全受入の待ち合わせを目的にしない。T26/T27は従前どおり全正式受入とMaster採用承認を要求する。

実行結果がない着手説明、ready=0、CONTINUATION_REVIEW_REQUIRED、認可申請、CI待ち、復元、保存を終了理由にしない。既存の停止契約をそのまま適用する。各完了単位から次を実行し、最終成果は実利用・実ミッション完成・介入/時間改善・正式受入で判断する。

既存T06–T25の13組の正式実行/独立確認は、次の実能力・意味別原本に接続する（正式な依存を削除しない。許可済み候補実装・隔離実案件・独立評価準備はT02正式認可待ちから独立して進め、成果を元要求/操作へ相関する）。

- T06/T07：既存run_registered_owner_transferとProtectedStoreの真正移管、単一Writer、Current投影。元操作と独立確認は既存checkpoint読戻しに結線し、認可・原本がなければ未達。
- T10/T11・T17：既存command_prepare/Host sender/receipt/独立原本回収、必要時のみbind_owner_host_effectとbind_owner_successor。両Hostの個別認可・同一候補Source・各真正原本を照合。
- T19/T20：通常GPT/Freecodeの実packet→Tool→submit→advance→修正・次実作業・成果完成。別CHAT実再開は同一Goal/未決ID/新しい実Toolを要求。fixtureや単なる復元は正式実利用にしない。
- T21/T22/T23：同条件の独立実開発3組をcompare_original_trialsの真正inventory/reader/authorizerで評価し、元T21実行・独立確認へ同一原本を適用する。失敗/打切りを含め、品質不合格と実測成立を区別。T22はzero_search_route等の既存CHAT/Host/CI/Artifact原本相関、T23は実測欠陥に対応する実修正・独立再評価。
- T24の2組：全139・旧12/8/9・A/Vの個別受入と独立FormalAuditを、既存audit_acceptance/audit_progress/auditと真正inventory・独立verifierで結合。未供給の原本/判定はUNKNOWN、形式的なHost commandや汎用PASSを禁止。
- T25/T26/T27：既存fencing/rollback/旧版復帰・実操作、Masterの真正採用原文、明示承認後の限定切替・実稼働readbackをそれぞれ独立確認。認可なしに保護状態を変更しない。

既存26操作への結線は必要な場合だけ最小replan/submit/reconcileを用いる。元40工程・139要求、受入基準、承認境界を保持し、作業数・CI・Revisionを完成の代用としない。

## 並列作業の着手・即時補充表示（2026-12-11 Master決定）

T16/T19/T22を含む全実開発に、Manifestの必須development_entryから設計の「CHAT上の並列実行表示」を適用する。CU445の認可済み利用可能能力を主とし、不足能力のみ既存CU40/Work Routineで補完、同一Goalへ結果を戻す。正式切替はT27の承認を維持する。内部選定・認可確認 → 最大3独立作業の初回実Tool投入（開始不能枠は適格作業に差し替え） → 最初の通信可能境界で具体説明と実開始/戻り結果に基づく評価付き全体表示を一体化 → 各系統の完了・回収・失敗ごとの評価付き全体表示・具体的中間説明 → 空き枠への次作業即投入・全体表示、を実行可能な残作業がある限り継続する。回収済みは評価完了と区別し、必要な評価・修正も次作業として実行する。既存依存・資源・認可を守り、実行可能な作業数が不足する場合は理由を短く示す。表示のために開発を止めず、別の機能や計測・管理基盤を作らない。全既存監修指示（並列CHAT負荷上限・表示方法のみMaster最新決定が優先）・未実装優先・受入条件を維持する。既存機械Runner/Host容量は変更しない。

### 外部評価付き表示の実装・検証（Master確定・2026-12-11）

T10/T11/T14/T16/T19/T22に設計の外部評価を統合し、正式ownerの真正な原本reader→既存Runtime判定→既存CLI出力→CHATの開始/中間全体・更新/補充表示を同一Goalで実接続する。最大3独立CHAT束、既存機械容量は維持。V04/V05/V07/V10/V11/V13の既存条件で、各表示のrevision/元ID/原本照合、実開始・実終了・重複・競合・補充、原本なしUNKNOWN、矛盾MISMATCH、切断復元を確認。同期Toolに架空の途中状態を作らない。表示出力の評価と実CHAT配送確認を分離する。中間報告ごとに既存応答で外部判定を返すが、コミットを中間判定に使用しない。最終成果判定だけでexact commit/parent/path/blob/diff/必要試験と元工程を照合する。通常の必要な保存/CIを妨げず、報告用commitや新管理工程を増やさない。正式起動・元未完成工程の接続を先行し、表示/計測だけを独立目的にしない。既存の全受入と安全境界を維持する。

### 全接続と循環解消（監修 #7642218390）

既存T06/T07、T10/T11、T17、T19–T27の13組26操作を元Rev934の現役lineageで識別し、既存の用途別原本評価、予約・reconcile、Current投影に結線する。操作名のsuffixだけで認可しない。採用前T24は実行済み成果の独立評価を先行し、監査自身・T26/T27の後段条件を明示して循環を避ける。後段条件を正式受入から削除せず、T25の真正なcanary/rollback及び実作業条件を維持する。採用前監査の実施／個別評価／正式受入／Master採用決定／限定切替／最終独立監査を分け、古い原本や変更された状態での評価反映を拒否する。T22は正規イベント原本と既存requestの原本を別々に照合する。通常GPT/Freecodeは既存返却契約の実行・評価・次作業を消費して完遂し、返却packet・fixture・CIのみで実利用成立としない。元139要求・全13組・残40工程・全受入と既存認可を維持する。
