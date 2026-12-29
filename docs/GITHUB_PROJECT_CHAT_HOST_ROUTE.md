# GPT CHAT 共通ServerTerminal入口

## 結果返却先と容量（2026-11-28 切替準備）

`operations/github-project-bounded-host.json` の `result_return` が共通Terminal結果の返却先を定める。Issue #351 は2026-11-28 JSTに登録上限2,400件へ到達した。新しい専用先 [Issue #376](https://github.com/G-ACE-inc/server-core/issues/376) は空で作成済みで、Source契約を切替準備中。Project/Control Current の Issue #10 もGitHubのコメント上限2500件に到達済み。Actionsの依頼送信前に登録先のコメント数・open/locked状態を確認し、登録上限2400件以上、closed/locked、GitHub API不通の場合は依頼を送らず固定エラーを出す。SinkとActionsは同じ登録先を読む。Source契約の変更だけで実Hostが切り替わったとは判定しない。既存の未公開Host結果は元request IDの台帳から扱い、元コマンドを再実行しない。

切替前には新規依頼を止め、旧Issueの未公開結果とHost台帳をrequest IDごとに突き合わせる。実行済みPASSは結果だけを回収し、実行前エラーは再送しない。Host Sinkに保存された未公開FAILを廃棄する場合は、Sink publisherを停止してから `scripts/servercore_result_discard.py --result-dir <保護された結果ディレクトリ> --request-id <正確なID>` でDRY_RUNを確認し、同じ引数に `--apply` を付ける。元JSONは削除せず `discarded.reason` と時刻を追記し、publisherは以後そのIDを公開再試行しない。成功・公開済み・未知状態は拒否する。対象IDと理由は所有Currentにも残し、Host実行やGateway replayは行わない。稼働中サービスの停止・Source反映・再起動は別の本番変更として事前確認する。切替後はSink・Actions・Issue #376の一致と新規requestの相関を読戻してから通常運用へ戻す。障害時は新規送信を止め、保護台帳を維持して原因を確認する。満杯の #351/#10 へ契約を戻しても投稿は回復しない。公開Issueには結果本文やSecretを貼らない。

## 独立処理の並列化（2026-12-02 Master指示）

通常の自由 `host.command` は従来どおりHost共通排他。実行内容から触れる全資源をマッピングでき、相互に独立すると判断できる場合だけ、既存のbounded_host_requestに任意の `parallel_resources`（小文字の正規資源識別子の配列、1～8件）を付ける。例: repo:owner/project、service:owner/project-service、data:owner/project-store。これは認証済み実行者のスケジューリング宣言であり、権限付与・Shellの隔離・副作用の自動証明ではない。不明、共有Host変更、複数資源を完全に列挙できない操作は宣言しない。Contaboは対象repoも自動的にロック集合へ加える。GserverではwireのG-ACEserverはルーティング先なので、実際の対象資源を必ず宣言する。資源キーは正規化・重複拒否し、同じ資源、同じrequest ID、従来の未宣言コマンドと競合する。既存のHostロックを共有/排他で利用し、保護台帳内の資源ロックを一定順序で取得、最大4実行枠。既存service.deploy/docker操作の排他を維持する。宣言を元requestのfingerprint/ledgerと結び、再配送時の宣言変更は拒否する。既存HMAC認証・登録・Source検査・RUNNINGの不明結果非再実行は変更しない。Actions/Sender/Receiver/Host両対象のコードと稼働状態が一致してから、並列利用を開始する。

実機で判明した接続漏れ（2026-12-02）: Sender CLIが `--parallel-resources-json` をparseしていたが `validate_cli` に渡しておらず、Host側の既存排他が選択されていた。正規化した資源指定を実際のEventへ引き継ぎ、空・不正JSON・重複を送信前に拒否する。CLIからEvent/Receiverまでの両対象の回帰を追加する。Gserverの既存executorは厳密な従来のcommand schemaを維持しているため、shared transportが資源指定を検証してロックとfingerprintに使用した後、executor/preflightには従来のcommand fieldsだけを渡す。元command・署名・再実行防止は変えない。Gatewayの30秒通信期限と40秒処理の衝突は別件として扱う。

## 実行受付と結果返却の分離（2026-12-02 Master指示）

実測: Gserverの40秒処理に対しGatewayの30秒通信期限が先に来て、2 requestで4 timeout/2 circuit-openが発生。既存の署名・固定root・request fingerprint・資源排他・実行前検査を維持したまま、Gserverは実行枠確保とRUNNING台帳のfsyncが完了した時点でHTTP 202/x-gace-acceptedを返す（実行成功ではない）。既存Gateway outboxを待ち行列として再利用し、資源が競合して実行枠を確保できない新requestは実行・台帳claimなしのHTTP 429で再配送を待つ。実行中の同一fingerprintは現プロセスでliveと確認できる場合だけ受付済みを返す。RUNNINGの結果不明は再実行せず、再起動でlive扱いしない。COMPLETED台帳に検証済み結果と公開待ちを永続化してから既存署名付きResult Sinkへ送る。既存Gserver Terminalプロセス内の結果返却担当だけが未返却結果を再送し、再起動後もCOMPLETED/publication_pendingのみを再開する。コマンド再実行・新規listener/credential/daemon・コマンド本文の追加永続化は行わない。旧同期API互換を維持。長時間動作中の強制停止は結果不明であり、成功とみなさない。共通SourceとGserver既存HTTP adapterの両方のCI/稼働反映後に利用する。Contaboの同等対応は別の既存Writer/Receiver責務で行い、この変更だけで両Host完成としない。

## 容量継続（2026-12-02 Master指示）

既存の結果専用Issueを順序付きで登録する。主 #376、予備 #380・#446・#467・#485。各2,400件のdispatch上限は変更しない。Actionsはopen/unlockedかつ上限未満の最初のIssueを選ぶ。登録候補がすべて満杯または閉鎖なら従来どおり送信前に停止し、API応答不明の場合は推測で切り替えない。Sinkは公開前に元request IDのmarkerを検査し、選択したIssue番号を保護台帳に永続化してからPOSTする。再起動・不明応答後は同じ番号でmarkerを照合し、既存結果を再利用する。pin先が物理上限・閉鎖に達したと確認でき、同一markerがないときのみ登録済み候補へ移す。元コマンドを実行し直さない。Actionsは最初の結果候補を優先し、長時間未着の場合に登録候補も読み、切替中の結果を取りこぼさない。旧受領記録を削除・改変せず、公開内容はmetadata-onlyのまま。新規service/token/Gateway経路は追加しない。予備追加は同一登録契約を更新し、Actionsと稼働Sinkの一致を確認する。無制限の容量ではない。

### 容量枯渇の事前予防（Control #469 candidate）
既存のActions選択・Sinkの動的Source読込・pin・2400 dispatch/2500物理上限は変更しない。選択済Issue単独の残余がdispatch上限の10%以下（現行240 receipt）になった場合のみ順序付き後継の既知残余を追加照会し、不足又は未知なら `RESULT_TARGET_POOL_WARNING` と警告を既存Actionsの標準エラーへ出す。十分な場合は追加APIなし。選択stdoutはIssue番号のまま、未知の後継の警告は既に確認した選択を無効化せず、選択時点の未知API fail-closedは保持する。残余は瞬間観測であり未公開/実行中receiptの予約ではない。
既存Owner管理経路で `python3 scripts/servercore_result_target.py --repository G-ACE-inc/server-core --pool-health` を利用すると、登録済各Issueの状態、既知dispatch残余、登録上限の残りを安全に確認できる。未知を空きとして数えない。
`--plan-successor` は、低残余又は枯渇が確認された場合に限り、同じ登録順序/上限に対する決定的後継idempotency marker、metadata-only Issue title/body、現Source contract SHA256及び既存候補の再利用可否を出す。既存Issue全ページを読取り、同一marker/名称の候補が複数、閉鎖、非空、内容相違、又はAPI不明ならOwner reviewへ停止する。登録候補上限に達した場合も自動圧縮・履歴削除をせずOwner reviewへ停止する。認可済みOwner単一Writerが最新contractと実容量を再確認し、既存GitHub権限で候補がなお不存在の場合のみ作成し、後継が存在する場合は同一候補を再利用して既存の4ファイルSource PR・全CI・承認・稼働Sink parity・新規read-only receipt相関を通す。稼働Sinkの既存Owner読取り経路で `python3 scripts/servercore_result_sink.py --pending-capacity` を使うと、Sink未公開terminal、retryable、Writer `.publish-pending` marker、両者の重複を除いた既知未settle数を値だけで取得できる。欠損・読取り不能・不正recordはUNKNOWN、未観測実行中requestや未来receiptの予約とは主張しない。Source/実Sinkの両観測を突き合わせて安全予備を評価し、未知ならOwner容量計画の確定を止める。
既存Ownerの同一GitHub認証・単一Writer・明示承認が確立した場合のみ、`scripts/servercore_result_successor_prepare.py --expected-main <exact SHA> --expected-contract-sha256 <exact SHA256>` のread-only dry-runでidentityと現Sourceを照合できる。既存の保護決裁後に `--apply-owner-approved --approved-plan-identity <identity> --owner-single-writer-confirmed` を明示すると、同一候補の再読戻し・必要時のmetadata-only Issue作成・4pathのexact変更・既存Git branch/draft PR作成・読戻しまで準備する。権限不足・不確定な中間結果では停止し、`--recheck-unknown-only` で既存Issue/branch/PRの読戻しだけを行う。未観測の未知変更を再送しない（既存Owner記録に状態を保持し、Ownerが終端を確認するまでapplyしない）。main merge、稼働Sink更新、Host操作は実行しない。通常Actionsのread権限を拡張せず、Owner実効権限と単一Writerは別途正式確認する。GitHub hard limit、明示HTTP 429/403 rate-limit/Retry-After、未知又は不完全なAPI応答を分離し、後二者を満杯として扱わない。Ownerの真正なpending/queued観測が同一main/contractへ結び付かない限り、applyは `OWNER_RESERVATION_EVIDENCE_UNKNOWN` で停止する。GitHub-only adapterはHost/Gateway予約と外部単一Writer lockを証明できないため既定UNKNOWNであり、既存承認済みOwnerの観測adapter接続が成立するまで保護操作は実行不能。真正なpendingユニーク数＋queued数を（重複があり得るため）保守的上界として既知dispatch残余から差し引き、実コメント枯渇とは区別して `RESERVATION_LOW/RESERVATION_EXHAUSTED` を早期準備判定に使う。各外部POST直前に同一main/contract・同一Owner lock identity・pending/queued観測・低容量条件を再読し、未知/変化時は停止する。CLI確認フラグは真正なlockの代用ではない。現行最大8 successorsは有限のため永久無限切替を保証しない。旧pin/historical receiptを安全に保存する次の登録管理設計と正式受入がなければ上限時にOwner reviewへ停止する。
計画コマンド自体はPOST・Source変更・Run再送を行わない。既存Actionsのissues:read/contents:readを増権せず、保護操作の認可・単一Writer実証・実稼働反映は独立ゲートとする。

## 結果検索の効率化（2026-12-02）

Actionsはdispatch直後の検索から既存Issueの `since` を実際に利用し、該当期間だけをページ取得する。通常100件以内ではIssue metadata＋末尾2ページの最大3 HTTP readを1 readに減らす。100件超では全該当ページを取得し、ページ取得失敗は未着ではなくAPI障害として扱う。初期待機3秒、最大間隔12秒、元の240秒の期限は維持する。独立したSinkの再公開確認も元recorded_atから検索し、末尾200件より古くなった同一markerを取りこぼさない。複数markerは再公開せず異常とする。Git checkoutはcommit-local selectorに必要なHEADと親の深さ2とし、認可・Source gate・元request再実行禁止は維持する。Source変更と稼働Sinkへの反映は別に実証する。

## 遅延結果の復旧（2026-12-02）

実測: request req_20261202034700000000e388 はRun 46718536159の240秒待機を超えた後、約5秒で成功receiptが到着した。Host実行失敗と返却期限超過は異なる。通常の早期結果取得は維持し、未着時のみ追加30秒の猶予を設ける。API障害時は延長しない。全期限終了時は元Run/requestを保持し、再実行しない。継続処理では元Runの失敗した結果返却Stepと成功したdispatch、元commitのrequestと登録済み結果先を照合し、同一requestの後着receiptを取得する。元Runの結論を成功へ書き換えず、Hostの独立した成否・出力digest・結果URLを返す。元Runに他の失敗がある、照合できない、又は複数receiptの場合は復旧済みとしない。非公開出力回収とCU受入判定は別の段階とする。

## 普段の使い方（GPT CHAT）

1. 対象Repoと既存checkoutを確認し、共通の `host.command` を使う。GserverをHost targetにして、Shell本文の`cd`で確認済みの作業ディレクトリを選ぶ。`project_context.repository`はGserverの実行先を切り替えず、登録・SHA・clean/dirtyによる実行条件にもならない。RepoごとのTerminal登録や新規Workflowは要らない。未配置の場合だけ既存のGit権限・Workspace配置規則に従って初回取得する。
2. 要求コミットの `gace/server-terminal` ステータスを既存GitHub接続で読み、`target_url`のActions Run番号を取得する。request IDは要求ファイル名と同一で、Runの観測Artifactに結果URLがある。結果が未着なら同じRunを追う。PR専用Run検索やIssueコメント全件取得に依存せず、出力本文は既存の非公開経路で回収する。登録済み結果Issueの`stdout_bytes`/ `stderr_bytes`が正で本文プレビューが空なら、**出力なしや実行不能と判断しない**。元コマンドは再実行せず、同じGserver `host.command` で既存の非公開出力回収を呼ぶ。
3. 回収コマンドはGserver上の既存server-core checkoutから `python3 -B scripts/servercore_host_output_private_artifact_publish.py <元request_id> --writer-ledger --writer-dir "$HOME/.local/state/gserver-terminal/results"`。`--verify-only`は確認だけで転送しない。固定の非公開TGserver Artifact `gace-host-output-<元request_id>` を既存GitHubコネクタで取得し、元request ID・出力バイト数・SHA-256を照合して作業を続ける。既存Artifactがあれば再利用する。
4. アプリ操作はそのアプリの採用済みCompose・Gserver運用手順に従う。`service.deploy` / `docker.operation` のContabo用登録情報を、Gserverの`host.command`可否と混同しない。実際の拒否はその操作として扱い、Terminal全体を利用不能と報告しない。

公開IssueにHostの出力本文を貼らない。回収が失敗したときは元request ID・失敗段階を追跡し、原因を直して元の作業へ戻る。

## Gserver Userbot 実機テスト経路（全AI共通保護）

GPT CHATは既存の `host.command` から、対象Projectの既存checkoutでUserbot常駐プロセス用の許可制クライアントだけを呼ぶ。Server AI、Cursor、Composer、Codex、その他Gserver利用AIは各自の既存の認可済みローカル実行経路から同じクライアントを呼ぶ。Workerのセッションを別プロセスで開いたり、独立テストのために常駐サービスを停止/再起動したりしてはならない。Masterの2026-11-13訂正により、既存セッションを保持し電話番号・OTP・再ログインを使わないメンテナンス／コード有効化の通常再起動は正本の安全策に従って実行できる。未実装IPCのときは `BLOCKED_NOT_IMPLEMENTED` とし、直接Telethonへ迂回しない。保護規則・対象パス・認可・出力・検証マッピングの正本は [USERBOT_TEST_SAFETY.md](USERBOT_TEST_SAFETY.md)。

## 通常CHATの開始・別CHAT実測手順

開発手順の正本は [Work Routine §6](G_ACE_WORKSPACE.md#6-development-routine)。新しい通常CHATでも、所有Project/CU Current・適用Profile・対象Sourceをそこで復元する。古い会話の停止指示やNotion議論全文を起動指示として持ち込まない。Current取得は既存GitHub connectorの対象Issue読取で足りる。ローカルCLIが実際に使える場合だけ [対象を絞った復元](LOAD_SCOPE.md)を利用し、取得した同じ本文を読み直さない。

Host経路の別CHAT実測では、**実際の新しい2会話**が、それぞれ自分のCurrent参照・実作業のrequest/session/Run/resultを示す。Sourceだけの作業に不要なHost requestを作らず、成功済み操作を測定のために再送しない。server executorの合成sessionや同じ実行の再表示を、新しい通常CHATの採用証拠にしない。

作業中は、確認できた事実・修正内容・結果から次の操作につながる短い説明と、その後の実作業を観測する。ツール表示の件数、CHATの呼出し、Actions Run、サーバー側lookupは別に扱う。アプリ内部の計測がなければ、制限やフリーズの原因は未確認のままにする。実測結果と次の未完作業は既存Currentへ残し、途中説明を停止条件にしない。

## 共通Host実行経路

通常のCHATが使う実行経路は、既存の `G-ACE-inc/server-core` の `.github/chat-host-requests/req_*.json` → `chatgpt-live-api-verify.yml` → Gateway → Receiver → Host。AI自身がShellを構成して `host.command` に渡す。隔離作業だけ `dev.job` を使う。

**「ServerTerminalの権限がない」と判断する前に（GPTアプリCHAT）**：Gserverでは共通`host.command`の`host_target: "gserver"`を使う。Shell本文が対象checkoutへ`cd`し、そのまま確認・変更・テスト・反映を行う。`project_context`/`source_context`による登録確認、SHA固定、dirty判定、必須ファイル判定はGserver Terminalの実行条件にしない。`expected_sha`と`repo_sha`は既存wire互換の相関値であり、Gserver上のコマンド実行許可を表さない。CHAT自身に直接Shellツールがないこと、対象Repoに専用Workflowがないこと、本番操作を含むことだけを理由に、認証済み自由コマンドを拒否しない。依頼ファイルはserver-core側へ作り、実際のBash/OS/Docker/API結果を受け取って続行する。

実行可否は、そのCHATで提供されるGitHubの読取・書込・起動・結果取得機能を必要範囲で確認して判断する。標準の直接Shellがなくてもこの経路が利用可能なら実行する。利用可能性が不明な場合はUNKNOWNとし、存在しない機能や権限を推測しない。復旧後の元操作再開と、許可済み代替を確認した上での未完引継ぎは [Work Routine §6](G_ACE_WORKSPACE.md#6-development-routine) が所有する。経路説明のための不要な試験要求や同一コマンドの再送は作らない。

失敗時は実際のrequest/Runと拒否コードを確認する。`HOST_COMMAND_SHA_MISMATCH` は対象Repoの実測SHA、`SOURCE_SHA_MISMATCH` はDispatcher SHAを再確認する問題であり、権限不足と報告しない。`HOST_COMMAND_ROOT_INVALID` は登録rootの実在・Git checkoutを所有者と照合し、`HOST_COMMAND_NOT_REGISTERED` は登録漏れとして扱う。`HOST_COMMAND_BUSY` は実行基盤の一時状態。`CONCURRENT_EFFECT_DENIED` は同一Requestが `gitops_request` または `source_reflect_request` を宣言し、その `enabled` が厳密な false ではない場合だけである。キー自体が無い独立した `host.command` は同時効果ではない。明示的な有効化、不正な宣言、同一コミットの複数Request、共有targetの変更、`server_command_id` と `run_id` の併記は拒否したままにする。未知の拒否は `HOST_COMMAND_ADMISSION_DENIED` のまま理由UNKNOWNとし、推測で権限拡張しない。`service.deploy` / `docker.operation` の専用Registry・サービス・Compose等の拒否は、その操作範囲だけの問題であり、登録済みRepoへの通常 `host.command` 全体を禁止されたと解釈しない。この専用RegistryはContabo側の保護されたWriterに対するもので、Gserverの独立アプリの配備可否を判定しない。Gserverでは既存 `host.command` からGserver所有の `scripts/gserver_apps.py`（対応する独立アプリ）、`scripts/gserverctl.py`（Core）、またはアプリ所有者が採用済みのCompose手順を使える。対象アプリの手順・Compose・Docker権限を実際に確認し、出た拒否を隠さない。`gserver_apps.py` が受け付けないComposeであっても、それだけでアプリ所有者の採用済み手順を禁止しない。Gserverの既存操作手順を `host.command` から呼ぶこと自体をContabo専用Registryの迂回と扱わない。実際の結果を所有Currentへ残し、独立した通常開発を続ける。

コマンド作成時の軽い自己確認は `docs/COMMAND_ROUTINE.md`、Masterへ直接コマンドを提示する場合は `docs/MASTER_TERMINAL_COMMAND.md` を唯一の作成規則とする。このページに別のコマンド選択規則やゲートは設けない。

**2026-11-12 の実行依頼ミス**：`git fetch origin <branch>` の直後に `origin/<branch>` と要求SHAを比較して失敗した。対象checkoutの `remote.origin.fetch` が別branchだけを追跡している場合、`origin/<branch>` は更新されない。取得したコミットは `FETCH_HEAD` のSHAで確認し、必要な作業用branch/checkoutはその確認済みSHAから作る。古い追跡refを根拠に配備を止めたり、照合を省いて続行したりしない。今回の失敗requestはExit 75で停止し、Docker配備へ進んでいない。

**2026-10-16 横断Repoの結果未着を修正した条件**：`Host Writer ledger.source_sha` は**実行対象Repo**の`repo_sha`であり、`Result Sink receipt.host_sha` は共通**Dispatcher/server-core**の`expected_sha`である。別Repo（例：`seigo-gace/ai-core`）なら異なるのが正常。以前のSink Sourceはこの2値を同一と誤判断して、Writer/Sinkの保存が完了していてもIssue #10への公開を失敗させ、Actionsが240秒待っていた。[PR #296](https://github.com/G-ACE-inc/server-core/pull/296)で、Receiverの既存「実Writer request ID＋対象Repo＋target SHA照合」を維持し、SinkではWriterの実Repo/target SHAを形式検証した上で同Request ID・exit・stateを照合する。同一Repo server-coreを実行した場合は引き続きDispatcher SHAとも完全一致を要求する。別Repoの古い`expected_sha`/古いRequest JSONをテンプレとして再送しない。SHA整合に失敗したら**その時の実Hostと対象Repo HEAD**を独立取得し、新規requestで正しく指定する。過去Requestは履歴証拠でありSelectorは新規追加された単一Requestだけを実行する。Source Merge後も既存Sinkの稼働プロセス更新と未公開結果の実回収を別途検証する。

**Source Context失敗の継続判断（Agent Pool）**：Source照合付き自由コマンドは、実Hostで失敗した場合に終了コード70～76と固定短文エラーを返す。既存Result Sinkは保護Writer ledgerの認証済み`source_preflight=true`と`exit_code`・実`stderr`が完全に一致した**許可済み診断コードだけ**を`diagnostic_hint`として公開Issue・観測Artifactへ渡す。原本のstderr／stdoutや任意診断文字列は公開しない。読取器はHintとexitの対応を再検査する。新しいCHATのContinuationは、同一Request/RunとHost Result Stepの失敗をFresh確認後、`CHAT_SOURCE_SHA_MISMATCH`なら `REFRESH_TARGET_PR_HEAD_AND_REPLAN_EXISTING_WORKTREE`、必要ファイルやworkdir不足なら `CHECK_TARGET_WORKTREE_AND_REQUIRED_FILES` を選ぶ。単なる `exit 74` や信頼できないHintだけでSourceの根本原因を断定しない。元RunのSHA、Source、Issue証拠を維持して別の有意なToolを選び、誤った診断コマンドを自動再発行しない。

**複数Repo／PR worktreeの診断コマンド（Agent Pool継続実装）**：既存の `bounded_host_request` に任意の `source_context` を付けると、共通Terminal SelectorがFreeformコマンドの先頭へ実行Source照合を自動追加する。形式：`{"repository":"seigo-gace/ai-core","workdir":"/home/admin1/projects/ai-core/.worktrees/<既存PR作業環境>","source_sha":"<実際に確認した40桁SHA>","required_files":["tests/test_model_gate.py"]}`。**記載値は構造例であり、実行用SHAではない。** `source_context.repository` はHostの登録先Repoに一致し、既存の登録checkoutまたはその既存worktreeのみを指定できる。実Host上の `git rev-parse --show-toplevel`、`git rev-parse HEAD`、指定ファイルの存在を検査してから同ディレクトリで元の自由コマンドを実行する。不一致なら `CHAT_SOURCE_ROOT_MISMATCH`、`CHAT_SOURCE_SHA_MISMATCH`、`CHAT_SOURCE_REQUIRED_FILE_MISSING` を区別し、存在しないテストを「テスト失敗」と誤認しない。元の `repo_sha` は登録checkout、`source_sha` は実際に使うPR worktreeの別SHAであり両者を混同しない。任意指定を持たない従来のFreeformコマンドは**挙動を変えない**。新しいToken、Workflow、承認Gate、worktree作成、固定コマンドメニューはない。共有server-coreの補助スクリプトは別Repoの相対pathでは動かないため、必要に応じて実行Repo/ディレクトリを明示する。既にWriterへ到達せず拒否されたSHA不一致RequestはWriterの出力が存在せず、Result Sinkのメタデータで診断する。

**Gserver target例外:** 上記`source_context`自動前処理はGserverでは使用しない。Gserverの対象path、`cd`、SHA確認、dirty確認が必要なら、自由コマンド本文へ通常のShellとして記述し、その実結果を返す。

`host.command` の `expected_sha` は**共通Dispatcher（server-core Host checkout）の実測SHA**、`repo_sha` は**実行先の登録済みRepo checkoutの実測SHA**を示す。GitHub上の最新CommitやIssueに残った過去のHost SHAで両者を代用しない。同じ `G-ACE-inc/server-core` checkoutが実行対象なら両SHAは同一でなければならない。GitHubの先行CommitからHost反映を推定せず、相関済みHost結果のSHAを確認する。`SOURCE_SHA_MISMATCH` の場合は結果が返した実Host SHAを観測して原因・対象Repo HEADを再評価し、**新しいrequest_idと実測ピン**で再送する。照合無効化、事実確認なしの無限リトライ、古いRequestの再利用は行わない。

## 観測から次Actionまで（既存CU継続処理）

Actions Runの存在確認はPR限定のcommit→run検索ではなく、`GET /repos/{owner}/{repo}/actions/runs?head_sha=<commit>&per_page=100` の**全イベント検索**で行う。既存 `scripts/chat_cu_continuation.py --repository G-ACE-inc/server-core --discover-head-sha <40文字SHA>` で実行する（`gh`認証を流用）。一覧不足や重複はUNKNOWNとして扱い、0件だけでイベント未発火を原因確定しない。

Run一覧とArtifact一覧は全ページを読み、件数変動・重複ID・途中欠落を検出した場合は再読込が必要となる。Artifactは一覧全体から一意性と期限を確認し、Run ID・Workflow・Repository・head SHAを照合してから**検証済みArtifact ID**でZIPを取得する。復元ZIPは既存validatorで単一の観測JSONとrequest IDを検証する。メタデータArtifactの取得成功だけでstdout/stderr全文取得済みにはしない。成功Runで `HOST_LEDGER_RECOVERY_REQUIRED` が返る場合は、既存Host ledgerのpayload復元が残っている。

非SHA障害の診断引継ぎ：公開Issueはstderr全文を返さないので、結果は`result_verified`、Host `state`、`exit_code`、`host_sha` と `expected_sha` および相関Runの**実際の失敗Job Step**で分類する。Host非ゼロ終了を単なるstdout preview partialと誤認しない。Hostの`FAIL`は `HOST_OPERATION_FAILED`、再試行可能状態は `HOST_OPERATION_RETRYABLE`、Host SHA不一致は`HOST_SOURCE_SHA_MISMATCH`として区別する。Actionsの相関Result未着は `HOST_RESULT_NOT_RETURNED`とし、**新しいHost実行を無条件発行せず**元request IDでGateway/Receiver/Result Sinkを追跡する。ステップが実際に失敗していない場合や総Job件数が一致しない場合は因果断定を避ける。既存の `next_action` は次に行う操作の指針であり、Tool実行そのものの証拠ではない。

Hostの大容量出力でReceiverが`GACE_HOST_OUTPUT_STORED`という短いlocatorへ変換したとき、Result Sinkのpublic Issueに書く`stdout_sha256`/`stderr_sha256`と文字数はlocatorから計算してはならない。Result Sinkは同一Request ID、Host Source SHA、exit/stateを照合した既存Host Writer ledger（`servercore-service-deploy`）の**元のstdout/stderr**からbyte・文字数・SHA-256のみを計算して公開する。ledger未存在（Host admission前失敗）は従来のResult Sinkの短いデータとして扱う。相関異常は安全に失敗し、秘匿原文をIssue/Actionsの標準出力へ表示しない。これはHost全文ZIPの輸送そのものではなく、§6Bの独立照合用メタデータ信頼元を修正する作業。

Host観測の `streams[].complete` はIssue/Jobに見える**プレビューの完全性**であり、Host ledger本文の完全性ではない。`HOST_LEDGER_RECOVERY_REQUIRED` や `HOST_OUTPUT_PARTIAL` でも、SHA-256・UTF-8文字数の根拠があれば照合用メタデータとして保持するが、`output_complete=false` は維持する。旧Hostが全量の小さいプレビューだけを返しハッシュを持たないときは、欠損・truncatedでない場合に限ってそのプレビューからSHA-256と文字数を計算する。`stdout_bytes` 等でledgerを示す空プレビューを空出力と誤認してハッシュ化しない。成功RunかつHost exit0でZIPの全バイト照合が成立した場合のみ次のAcceptance確認へ進む。未反映Host RuntimeはSourceの新ロジックで稼働しているとは推測しない。

完全なHost出力ZIP（既存 `servercore_host_output_artifact_assemble.py` が生成する `stdout.txt`・`stderr.txt`・`manifest.json`）をCHAT側へ取得できた場合は、`chat_cu_continuation.py` に `--host-output-zip <取得済みローカルZIP>` を渡す。小さな観測Artifactから受け取ったrequest IDと**独立したWriter元出力の期待バイト数・SHA-256・Unicode文字数**を、ZIP内全バイト・manifestのbyte長・SHAと照合した場合**のみ**、新鮮なGitHub Runの再照合を経て `VERIFY_CU_ACCEPTANCE` へ遷移する。元の会話/Checkpoint内の `output_complete=true` やZIP内manifestだけでは合格にしない。結果の証拠にはbytes/chars/SHAのみを含め、stdout/stderr本文・秘匿情報を自動出力しない。なお、このCLI追加は **Host ledgerからActions Artifactへの実輸送や実CHATがArtifactを取得できた証明ではない**。設計§6B受入には既存Host→Actions→CHAT実機の往復証拠が別途必要。

観測済み `request_id` がある場合は、同じコマンドに `--request-id <実ID> --cu-issue-url https://github.com/G-ACE-inc/server-core/issues/40` を付け、既存Run→Artifact→Checkpoint→実Run再読込へ進む。Host失敗の相関と実Host SHAが検証されれば、Actions全体がfailureでも一般的な「Actions障害」へ戻さず、対象RepoのHost Checkout SHAを再確認して**異なる有意な修正Action**を選択する。失敗が継続した理由を恣意的に推測せず、失敗StepのGitHub再読込も行う。このスクリプト自身はHost実行やCHAT自動送信を強制せず、次の実Tool呼出は通常CHATが担う。これを実際の同一CUの複数回のACT→OBSERVE→DECIDE→ACT受入完了とはみなさない。

大容量Host結果でWriterの保存は完了していても、ReceiverからResult Sinkへの記録が失敗すればGitHub Issue/Actionsに結果が戻らない。`host.command`も他のRequestと同様に**Sink未記録をHTTP 503として返し、Gatewayは元のevent/request IDを保持して再配送**する。Host writerの同一Request ID重複検知で実コマンドを再実行しない。Gatewayの受理HTTP 202、Host Writer ledger PASS、Sinkへの記録、Issueへのpublish、Actionsのpollを別の状態として扱い、片方のPASSから他方を推測しない。旧Host runtimeが新しいSourceを使用しているとはMergeだけで推測しない。


**2026-10-16 Agent Pool Source照合・診断の整合修正（PR #299）**：任意の`source_context`を含む依頼について、Selectorは既存登録checkoutのGit common directoryと指定先worktreeの実Git common directoryを`realpath`で比較する。名称やworktreeの位置だけが一致する無関係なGit cloneを拒否する。HEAD一致だけではソースが同一といえないため、実行先worktreeで`git status --porcelain --untracked-files=all`が空であることを検査し、変更・未追跡ファイルが残る場合は`CHAT_SOURCE_DIRTY_WORKTREE`（exit76）を返して**コマンドは実行しない**。既存の許可範囲を広げたり、別RepoのSourceを書き換えたりはしない。

同Source照合が有効なRequestでは、Selectorだけが生成できる`source_preflight=true`を既存Actions/Gateway/Receiver/Host Writerへ伝え、Writer ledgerへ相関付きで保存する。Result Sinkはその記録があり、かつWriterが既知の終了コード70～76と完全一致する診断マーカーを返した場合**だけ**、短い`diagnostic_hint`を公開する。通常`host.command`が同じ文字列をstderrへ返してもSource障害と認定しない。`cd`エラーのシェル本文は抑止し、欠落時の単一診断マーカーを保つ。別CHATから既存checkpointを復元するときも、観測種別／終了コード／マーカーが整合しない組合せはSource固有の次Actionを選択しない。GitHub Workflowの正当な`...yml@main`等のref接尾辞はパス本体を照合して受け入れる。これらはSource/CI実装に関する契約であり、**Host稼働中Writer・Sink反映、機密ZIP全文輸送、Agent Loop全体の完了証拠ではない**。


**完全ZIP検証の安全境界（2026-10-16）**：GitHubの古い自動レビューで、真のHost出力であることを照合せず大きなZIPを展開すると圧縮爆弾により検証器のCPU/メモリを消費し得る点が指摘された。既存`verify_artifact_zip`ではZIP内の自己申告とは独立した**Writer由来の期待byte数＋SHA256＋Unicode文字数**を必須とし、実ZIPのメンバー宣言値と突き合わせた上で64KiBのストリーミング検証を行う。検証器の保護上限は現在、各ストリーム512MiB／合計1GiB／ZIPファイル512MiB。超過を切り詰めてPASSにはせず`HOST_OUTPUT_UNCOMPRESSED_SIZE_LIMIT`等で明示拒否する。Host Writerの原文完全保存・受信の再設計とは別の保護であり、大容量の真正ログ受入をこの上限で完了扱いしてはいけない。短い予告なく異なる条件での運用をしない。Sourceで元から途切れた出力も`source_truncated=true`を引き継ぎ、ZIP自己整合が成立してもVERIFYへ昇格させない。Host Writerが実行前障害でstdout/stderr不明の場合も空SHAを捏造しない。

**機密ZIPの公開境界（P0未達）**：このGitHub Repoは現時点で`public`であり、公開RepoのActions ArtifactにHost原文の完全ZIPを無加工でアップロードしてはいけない。GitHub ActionsのArtifactはRepoにread accessを持つGitHubユーザーへダウンロード可能（https://docs.github.com/en/actions/how-tos/manage-workflow-runs/download-workflow-artifacts）。既存WorkflowのmetadataのみのArtifactは原文とは異なる。秘匿性のある完全payloadをCHATへ戻す承認済み認証・公開防止・権限分離の経路は引き続き未確認で、Artifactを増量するだけでは解決しない。今回の受信検証改善は輸送を完成させず、要求Source/CIとHostの実運用を別ゲートで確認する。

**既存Writerからの明示的な機密回収（2026-10-17）**：保護Ledgerを既に読めるSERVER_AI、または同じ読取が実際にadmitされた通常CHATのHost操作は、既存`servercore_host_output_private_artifact_publish.py <元request_id> --writer-ledger`で、元の結果を再実行せずZIP化して既存private TGserver CIへ渡せる。`--verify-only`はローカル整合検証だけでGitHubへ送らない。Writer本文から独立取得した期待bytes/chars/SHAとZIPを照合し、宛先Repositoryがprivateであることを再確認してから、一時private release→既存CIの1日Artifactを利用する。平文の一時ZIP/TXTは0600、処理後の一時ディレクトリは削除する。Vault入力は従来どおりであり、Vault失敗からの自動fallbackや新しいHTTP公開口は追加しない。Host実行・Ledger読取の権限をこのCLIの存在から推測しない。

受取側はprivate Run/Artifact/request IDと独立した元出力メタデータを照合し、既存`--host-output-zip`で継続判断へ渡す。正常・失敗の分類をexit codeに埋めて再実行を重ねたり、候補コミットを総当たりして本文の代わりにしない。相関済みのHost失敗は本文が未取得でもまず元Run/失敗Stepを再確認し、その後に必要な範囲の回収・修正へ進む。回収ZIPの自己整合やprivate CI成功は、元Hostコマンドの成功・Source truncation不存在・実CHATの受信成功を証明しない。ブラウザの接続断・フリーズ解消も別途未検証。

**private Artifact→継続判断の接続（2026-10-17）**：CLIを使用できる実行面では、既存`chat_cu_continuation.py`の元の`--repository / --run-id / --request-id / --cu-issue-url`に`--private-output-run-id <回収済みprivate CIの実Run ID>`を加える。元Host Runの成功と出力検証状態をFresh確認してから、固定private宛先のRepository・releaseイベント・既存CI Workflow・Run SHA・Artifact ID/期限/request名を照合する。全ページ一覧の一意性を確認し、ZIPをメモリ一括取得せず一時privateファイルへ受信する。外側は`output.zip`だけを許容し、内側の全bytes/chars/SHAを独立した元Host観測と照合した場合だけ`VERIFY_CU_ACCEPTANCE`へ進む。一時ファイルは成功・失敗の両方で削除し、Receiptには相関IDと検証メタデータだけを残す。ローカル`--host-output-zip`とは排他的であり、期限切れからの新Host実行や自動再発行はしない。

通常CHATの既存GitHubコネクタには`download_workflow_artifact`がある。このセッションではprivate Artifact `12063644111`を取得し、返されたファイル参照から同一の41-byte出力を検証できた。自然言語の「Action completed」だけで本文取得済みと判断せず、構造化されたファイル参照と実バイトを確認する。コネクタのRun/Artifact一覧が先頭ページだけの場合は、完全性を推測せず既存APIのページング可能な取得経路を使う。短命のdownload URLをCurrent/Issue/Receiptへ保存しない。これは現セッションのコネクタ取得証拠であり、新しい通常CHATのCU継続やブラウザ症状の改善証拠ではない。

private CIのRun IDが未取得なら、同じ元Host識別子に`--recover-private-output`を付ける。固定private宛先のArtifact名を元request IDで絞り込んで全ページを確認し、一意で未期限切れの結果の`workflow_run.id`から既存private Runを復元する。全Runの探索やArtifact一覧の重複取得はしない。保存先がない・有効候補が複数・全候補が期限切れの場合は明示拒否し、最新版の恣意選択や元Host実行の再送をしない。有効なprivate exportが複数ある場合は、相関済みの`--private-output-run-id`で曖昧さを解消する。元Host Runとprivate Runは異なる証拠としてReceiptに残す。自動回収・明示Run・ローカルZIPは排他的。

同じ結果の再公開要求では、既存publisherもこのprivate読取器を使い、元Writer由来の期待bytes/chars/SHAと既存Artifactを全バイト照合する。既に検証できた場合は`PRIVATE_ARTIFACT_ALREADY_VERIFIED`と元のRun/Artifact IDを返し、release・CI・Artifactを追加しない。欠落または全て期限切れの場合だけ保存済み結果を再公開する。曖昧さ、権限、破損、Source照合失敗から新規公開へfallbackしない。期限切れの複製は有効候補に数えず、有効な候補同士は日時で選ばない。再公開と元Hostコマンドの再実行は別であり、後者を自動発行しない。

実行依頼のファイル形式、必要な署名・認証・SHA・登録Repo制約は既存の実装と `operations/github-project-bounded-host.json` に従う。結果は既存ActionsとHost返却で確認する。失敗時は原因を修正して作業を続ける。通常CHATでの新たなMaster承認は要求しない。

## 自由コマンドの完全性と稼働復旧

通常CHATは `host.command` / 隔離検証の `dev.job` のみを使用する。機械契約に残る互換固定コマンドは通常Actionsの選択肢ではない。自由コマンドを短く言い換えたり、圧縮・base64で伝送障害を回避しない。Senderは元のUTF-8本文の `command_sha256` を付け、Receiverは実行前に照合する。不一致は `HOST_COMMAND_TRANSPORT_CHANGED` で拒否し、壊れた本文を実行しない。既存の署名・登録Repo・SHA照合とログ秘匿は維持する。旧認証済み配送は互換受付するため、新Senderの反映と実際の長文到達証拠を別に確認する。

`GATEWAY_HTTP_*` はGateway公開入口・認証・到達性を実ステータスで確認し、対象Repo権限不足と混同しない。Receiverと既存Tunnelの常駐は `compose.chat-host.yml` に定義し、再起動は `unless-stopped`。Tunnelは既存のDNS/remote configを再利用し、Secret fileを読取専用で注入する。新しい公開Host、固定コマンド一覧、AI常駐botは追加しない。

CHATから別AIへの調査・実装・レビュー委任は、Masterの対象/目的/範囲への個別事前許可が必要。通常の自由Shell実行はAI委任ではない。Rule #17とWork Routine §6を適用し、サーバーAI用Rule #16へCHAT手順を追加しない。

要求票ファイルには旧8KiB制限を適用しない。Selectorは256KiBまでをそのまま読み、超過は `REQUEST_FILE_TOO_LARGE` と明示拒否する。Receiverの1MiB配送境界へJSONエスケープやSource前処理の余地を残す保護であり、コマンド本文を切り詰めない。

## Hostソケットの見え方と結果未着の診断

`ACCEPTED/QUEUED` の後に結果が無い場合、元のevent UUIDとwire request IDでGatewayのdelivery/outboxを追跡し、Receiverの実応答を確認する。202は配送・実行完了ではない。`DEPLOY_EXECUTOR_UNAVAILABLE` は共通Writer接続の障害であり、DebugAI処理失敗や対象Repo権限不足を推測しない。

Hostの `/run/gace` とReceiver内の同pathは名前だけでなく実device/inodeとsocketの存在・応答を比較する。親directoryが作り直されると、既存bind mountは古い空directoryを参照し続ける。ReceiverのhealthzはWriterとResult SinkへのコマンドなしRPC probeを確認し、片方でも不通なら503。短い再起動を許容し、60秒継続して不通ならReceiver自身を終了し、既存Compose restart policyによってmountを再取得する。ReceiverへDocker権限や新しいAI/監視サービスは追加しない。

Source-reflect installerのunitは共有runtime directoryを保持する設定とする。既設system unitの更新は既存のroot admissionが必要であり、Source変更だけで稼働設定更新済みとは扱わない。上記Receiverの回復はこのroot更新を前提としない。

既存要求の回復は、元ID・保存済みpayload・Writer ledger・失敗段階を確認して判断する。今回のようにWriter到達前の配送失敗なら、既存Admin replayで同一deliveryを再開し、event/request IDとSHAを維持する。実行済みなら同じIDで保存済み結果を復元し、新しいIDでコマンドを再実行しない。過去の失敗Actionsを成功へ書き換えず、回収後の結果URLを元Runに相関して残す。


### Contabo accepted-mode Source change (2026-12-02; runtime not verified)

The existing Contabo Receiver and UNIX Writer separate HTTP acceptance from the final Host result. The same registry, exact pins, fingerprint, execution lock and 90-second command bound apply. The Writer records RUNNING and a result-publication marker durably before returning the accepted receipt. The authenticated Receiver returns HTTP 202, not a terminal PASS. Live duplicates are acknowledged only after matching the original request; an orphan RUNNING record is never automatically rerun. The existing Result Sink adopts completed pending Writer records, using the original output ledger and existing publication contract; marker removal requires the same recorded result. No new service, credential, network listener or Host authority. Deploy the exact reviewed Writer and Sink before the matching Receiver image, preserve all ledgers, drain active work before any service restart, and roll back Receiver first. Source/CI evidence does not establish runtime acceptance.

### Contabo maintenance admission and source reconciliation (2026-12-02)

The observed checkout is stale and contains previously adopted local file overrides (Control #10, exact evidence #7324884256). The existing reflect guard rejects tracked dirty source. Master correction 2026-12-04: register the existing server-core Receiver only for the standard deploy permission, preserving source reflection and the existing protected OS permissions. The deployed Host registry must match the adopted Source before this is active. Do not treat a copied file, local Host access, registration, or a successful Source/CI test as runtime admission. The existing local `servercore_contabo_terminal_recover.py --preflight` reports the source and deployment blockers together, without fetching, modifying a checkout or registry, restarting services, or exposing dirty paths. Its existing default recovery operation remains Sink-only. The `--reconcile-source --expected-before <reviewed-before> --target-sha <reviewed-main>` mode uses the existing registered source-reflect authority, including the authenticated common `host.command` under the exclusive Writer lock. Master correction 2026-12-04 removes the artificial interactive-TTY restriction; no new login, credential or transport is required. Review the exact source delta and quiesce other checkout writers. It validates only the five recorded emergency-override paths, adopted blobs, exact modes/index, remote pin/fast-forward and untracked/ignored collisions. It persists and verifies a Git stash backup before clearing only those known overrides and invokes the unchanged source-reflection guard; a failed reflection on the unchanged clean base restores the saved changes and retains the backup. This is source reflection only, not a runtime deploy or new authority. The same local checkout-owner identity and protected source-reflect registration are checked before reconciliation; no TTY check substitutes for authorization. The backup is retained on success and failure. This source operation cannot authorize a Terminal rollout; the existing deployment registration and actual OS permission must admit the exact Writer/Sink/Receiver maintenance. Do not broaden the registered deployment grant, weaken clean-source checks, or reuse the active Writer as an alternative to a denied operation. Full runtime rollout remains NOT_VERIFIED.

## Registered production topology compatibility (2026-12-04)

Existing Control #10 / design §16.9 and §16.11. The same protected runtime_target Compose file and ordered compose_overrides (exact path + SHA-256) are used by deploy preflight, apply, and before/after identity. No caller-supplied Compose path or flag. Changed digests or mapping fail closed. Optional runtime_target.git_common_dir explicitly identifies the existing canonical Git common directory for a nested, registered linked worktree. The Host verifies the actual Git top-level, worktree admin directory, common dir, origin, branch, exact SHA and cleanliness; no worktree is created or inferred. Existing ordinary checkouts remain supported. Deploy retry IDs are bound to original repository, service and SHA; repeat lookup under the writer lock prevents a concurrent duplicate from executing again. No new grant, secret, executor, endpoint or registry. The existing owner-specific paired AI Core deployment remains a separate protected procedure: generic single-service deploy is not a substitute for its config, idle, authority, and rollback checks. Contabo activation and existing owner-local reconciliation are separate runtime acceptance.

A linked worktree also requires an explicitly registered existing compose_project_name; the deploy preflight and apply verify the live service's project, service and working-directory labels. A different compose_project_directory is rejected because a build from another checkout cannot attest the requested SHA. Worktree migration to a different live directory, profile/environment-specific paired deploy and owner-only credentials remain with the established project-owner procedure; do not use a generic build as a substitute.

The authenticated Receiver now preserves only allowlisted deployment failure codes and verifies the original deployment request ID and target SHA before interpreting status. Admission refusal, source drift, health failure, and lock contention are distinct. Unknown/private Writer text remains redacted; no retry of a terminal failure is authorized by this change.

**2026-12-04 — Minimal Contabo production activation.** Existing Windows SSH alias `contabo` works from Gserver through the already installed Windows OpenSSH executable (Host evidence #7398669015 and #7398756862). Use this independent authenticated administration route for the ordinary source update, exact Git-archive Receiver image build, Writer/Sink restart and Receiver activation; no new SSH account, endpoint, fixed CHAT command, separate release service or updater is required. The existing `server-core-chat-host` Compose project owns the Gateway tunnel. The old Receiver was outside Compose; adopt only `receiver` into that existing project, retaining the old container/image for rollback until live health and result delivery pass. Preserve its existing read-only Gserver result key mount, now in the base fixed Compose file. Only `receiver` is registered for deploy; no tunnel restart, generic Docker grant or other repository change. Use `server-core-bounded-host:hostsha-<exact host SHA>` built from the reviewed Git blobs with matching `org.opencontainers.image.revision`; existing deploy code requires exact pinned Compose, existing project identity, prebuilt image and healthy matching runtime. Unknown dirty tracked changes still deny. Actual first activation and end-to-end parallel execution remain to be verified.


### 2026-12-10 結果返却容量
#376/#380 は各2400件到達を確認。既存の順序付き予備登録に #446 を追加する。履歴、pin、上限、秘匿、認可は維持する。Source採用後も稼働Hostの同じ契約への反映と新規相関確認が必要。未公開結果は元IDのまま保持し、元処理を再送しない。

### 2026-12-29 結果返却容量
#376/#380/#446 は各2400件到達を確認。Master承認の既存容量後継として #467（open、0 comments）を順序付き予備登録に追加する。既存の上限・履歴・pin・秘匿・認可は維持する。Source/CIと稼働Host/Sinkの同契約反映は区別し、正規の新規read-only相関確認までRuntime復旧を確定しない。未公開結果は元IDのまま保持し、元の処理を再送しない。

### 2026-12-29 結果返却の真正性（候補）
Master承認済み・既存Publisher読戻し照合済みのGitHub不変user ID `216270240` のみを既存 result_return.publisher_user_ids に登録する。新たな認証情報、アカウント、権限、通信経路は追加しない。公開Issueのmarkerは索引であり結果認可ではない。新規Host dispatch前に登録契約を検証し、既存Sinkは現行GH認証主体と登録IDを照合、Pollは登録author・正確なIssue/要求/結果を全登録先から照合する。真正結果の重複・作者不明・読戻し不能をUNKNOWNのまま保全し、元処理の再送を禁止する。POST前のIssueと本文SHA固定、正式容量枯渇時のみ既存pin切替を維持する。過去の完全previewも同一真正author/結果証拠が必要で、新規公開はmetadataのみ。Source/CI、稼働Runtime、両Hostの実際のread-only相関を独立に検証する。既存容量・旧pinの保護、履歴/稼働登録分離の別候補は最終統合時に意味照合する。

既存late receipt復帰は原Run・原Source SHA・原Issue集合を読戻し、現行明示Publisher登録を適用する。原SourceにもPublisher登録がある場合は両者の共通許可主体だけを認める。現行activeの移動によって旧原Issueの真正readbackを否定しない一方、非active pinからの新規POST/repinは認めない。通常Pollは caller fallback省略でも現行active全体の真正結果重複を検査する。

### Control #469 — 有限 active registry の世代回転（独立候補）
active は従来の主1＋最大8 successorのまま。全候補低残余、最古Issueの真正な2400以上hard満杯、両Hostの退役対象pin未解決0・unknown0・Writer pending0・active/queued0、Gateway queued0、既存Owner lock、旧receipt inventory/source履歴の真正証拠が揃った場合にのみ、最古1件をactiveから外し、確認済み空の後継1件を同時登録するSource候補を作る。既存Git Source commitの全旧registryと旧receiptを保持し、現契約は固定長 `previous_registry`（前Source SHA・退役Issue・証拠digest・歴史退役Issue最大番号）を指す。旧履歴をactive候補へ混入させず、歴史照会は既存Gitの正確なcommit/blobをbounded read-onlyでたどる。真正Ownerの旧Source鎖検証済み最大番号と現active最大番号より大きい既存GitHub後継だけを採用し、過去非再利用の判定は毎回全歴史を走査しない。直前前世代Source/最大番号連鎖も照合する。link不正、未知、循環、旧番号再利用は停止。歴史照会が1回16 hopに達したらUNKNOWN+検証済み次Source SHAを返す。既存Ownerの読戻し証拠でそのSourceから次のread-only照会へ継続できるが、新規publication権限とはならない。歴史的照会はpublication権限を持たず、Sinkの現active外pinは従来通りfail-closed（未知旧pinを再送/repinしない）。
既存Owner CLI `--plan-registry-rotation` はread-onlyで退役証拠とSource候補を扱い、`--history-issue <number>` はread-only history lookup。stock GitHub-only adapterは両Host/Gatewayの真正退役証拠を供給できないので既定UNKNOWN。実Owner認可・lock下の再証明・Source review/全CI・稼働Sink同時反映・新規read-only実receiptは別ゲート。旧pin/receiptを持つ未解決状態では退役禁止。実機反映未実施。

### Control #469 — 予約残量の真正Owner観測候補
既存 `GET /admin/events?sourceId=server-core-github&eventId=<request_id>` は既知requestのexact metadata-only event/delivery/outbox照会であり、通常recent-list上限200は全件inventoryの証拠ではない。空eventやHTTP202 deliveredはHost不在・実行完了・GitHub結果返却を証明しない。Gateway Source/runtime identity、全Sender/Workflowの完全受入census、両Host Writer全件/共有Sink全件のSource/evidence digest、同一global admission lockとsnapshot整合性を既存認可Owner readerが実証した場合だけ `ExistingOwnerReservationObserver` を利用する。既存の per-SHA Actions concurrency は全Sender共通lockの代用にしない。dev.job実Sender ID未確定・孤児Writer RUNNING・未知delivery・部分/矛盾・429/403等はUNKNOWN。既存Writerの真正RUNNING/COMPLETED、Gserver ACKと共有Sink publishedを分離し、同一IDを一度だけ保守的に計上する。既送結果は既存receipt marker/evaluateと正規歴史対象証拠を照合、原出力/コマンド/秘密はprojectionや集計へ渡さない。未解決known IDだけをexact Gateway読戻しにかける。予約pending/queuedとOwner lock_idが各POST前に同一でない場合は停止。プログラムは新認証/endpoint/ledgerを持たず、既存承認済みOwner readerの接続が実証されるまでは標準 `GitHubOwner()` がUNKNOWNを返し、保護変更は一切行わない。

### Control #469 — 統合候補の認可・容量・回復境界
予約量観測では旧markerだけでpublished扱いせず、既存Ownerの真正なpublication Sourceレジストリ（verified Source SHA/contract）、原登録Issue、現Publisher認可と原Sourceの明示認可（存在時）を照合する。pin/本文SHAがある場合は一致必須、原文は返さずmetadataのみ。stock Ownerの真正な全件観測・全球lockが成立しない場合はUNKNOWNで止める。PR #474の4既存server-core実装/試験パスは既存Sinkのlocal query/readinessとGserver result ownerのidle封止を接続し、別Gserver PR #43のOwner回復手順と正式配備時に照合する。既存Host/mainは未変更、実配備・全球lock/全census・両Host相関・復旧/起動独立性の正式受入は別。

### Control #469 — 単調な後継事前準備（非退役・未merge Source候補）
既存Owner認可・GitHub Source CASの範囲に限り、保護された予約観測/全Sender lock が未成立でも、active/pin/履歴/上限を一切外さない空後継の**未merge draft Source準備**は独立できる。既存のread-only全登録先容量確認がUNKNOWNなら停止、既に十分なwritable standbyがある場合は準備しない。選択後に予備がない又は総残余が警告域の場合だけ既存metadata-only後継identityを作る。`--plan-monotonic-preparation` はread-only。実Owner認可があるときだけ `--apply-monotonic-owner-approved --approved-plan-identity <identity> --owner-attempt-dir <既存のOwner専用0700絶対パス>` により、決定的な既存PR専用Git branch refをatomic CREATEして今回成功した作成者のみ同一Issue marker再確認→必要なら1回のみ空Issue作成→exact readback→既存4path append-only変更→同branch non-forced fast-forward→draft PRを準備する。新規Issue/branch/PR実効権限がなければ停止し、権限を追加しない。同名refの既存/不明状態はread-only再確認のみ、同じPOSTを自動再送しない。未知時は既存Owner記録に操作ID/状態を保全し、`--recheck-monotonic-unknown-only` の不在観測も終端/再送許可にしない。主Source CAS競合、未知/throttle、登録上限、同名marker矛盾は停止。
この準備は全Sender停止・予約censusの代替でなく、退役/repin/main merge/Sink/Host変更の認可ではない。古い実行中Actionsは後から追加したfallbackを知らない可能性があるため、正式Source採用と稼働反映は従来のOwnerレビュー・CI・実配備/同一contract・実receipt受入を別ゲートで扱う。候補の先行準備で枯渇前の手作業を削減する。

空standbyの単調事前準備は既存Publisher登録と全許可・履歴を不変とし、Source draftまでに限定する。通常Host dispatch前のPublisher admission/結果真正性はそのまま。公開Issueのmarker/titleは索引であり発行主体・採用決裁とは区別する。既存OwnerのSource review・空Issue provenance・真正全球lock/全census・正式反映を別ゲートとして保持する。

事前準備の自動再実行防止: `--owner-attempt-dir` は実行Ownerが所有する既存0700ディレクトリのみ（未設定、シンボリックリンク、権限不正は停止）。remoteの最初のwrite前にidentity別0600記録を排他的に作成し、fileとdirectoryをfsyncして読戻す。この記録は成功・失敗・不明にかかわらず上書き/削除しない。次回は元Source/contract pinからreadbackのみ行い、refの不在でも再送しない。壊れた記録・保存障害・同時競合はfail-closed。実Ownerの継続認可・資格情報・保護ディレクトリ・既存管理実行主体は別途実証し、timer/Host設置や権限拡張は本候補に含めない。

Owner attempt 保護親の追加条件: 実測の state/logs 親0775は不採用。既存Owner専用0700ディレクトリは、ルートから全祖先を no-follow の descriptor 経由で開き、root/実Owner所有かつ group/other write無し、各名前と開いた inode が一致することを検証する。marker file/directory fsync 後、全外部write直前にも同じchainと marker inode/内容を再確認する。既存書込可能な親をchmodしたり、別責務ledgerへ混載したりしない。root/Owner自身による意図的な置換を許可する仕組みではなく、実在の保護親とOwner決裁は別途実証する。実経路未成立時はapply停止、unknown readbackのみ。

### Control #469 — Owner metadata-only standby scheduling candidate
既存Sinkの15秒publisher loop、SourceReflect、service-deployは権限・責務が異なり、Ownerの既存GitHub write権限を混載しない。標準user systemdの既存仕組みを使う別oneshot/timer候補は、正式採用・実Owner確認までRepo内の無効な資材に限定する（Host unit全件・linger未確認）。
`operations/systemd/user/gace-servercore-owner-successor.{service,timer}` は自動install/enableしない。実Owner uid1000、既存認可Publisher ID216270240、既存ghのpush permission、保護親とSourceファイル、既存専用0700 attempt dirが確認できるときだけ、現在のmain SHAとimmutable blobの実バイト一致を読戻す。15分後から開始し、終了後30分毎（最大2分jitter、1回10分timeout）、同一user unitと既存attemptディレクトリdescriptor flockで重複防止する。外部write直前にも既存actorを読戻し、既存PR479の単調draft準備CLI/atomic ref/永続attemptを再利用する。十分な空writable standby/不完全/throttle/登録上限では準備なし。現在identityの未知操作はreadbackのみ。別identityへの進行は既存attemptの正確な4path PR merge・現registry採用を全て読戻した場合のみ、未確認・旧退役・64件超はOwner reviewで停止。新規認証、Sink権限拡張、main merge、Host/Sink/registry切替、退役、repin、旧request再送を実行しない。
正式有効化は別の既存Owner管理操作。PR479と本候補正式Source/CI、両Host/Sink一致、現在の全Run/maintenance排他、必要時の既存独立rollback、実OwnerのGH非対話利用・保護Source chain/実行ファイル・user manager持続性を確認後のみ。既存Source・設定の安全な権限を変更しない。Unitを既存owner管理user unit dirへ正確に反映し、`systemctl --user daemon-reload`、`systemctl --user cat`/`show`で読戻し、まず既存CLI read-only planを使用。承認済みの範囲で `systemctl --user enable --now gace-servercore-owner-successor.timer` を実行する。停止は `systemctl --user disable --now gace-servercore-owner-successor.timer`、実行中oneshotの状態を読戻し終端を待つ（緊急停止時もmarkerを保全しreadbackのみ）。既存ユニット群を停止しない。正確なunitの除去/rollbackはOwnerが保存済み元資材との一致を確認して行う。新規linger、token、sudo、system-level serviceを作らない。

### Control #469 — Sink publisher thread recovery候補
既存Contabo Result Sinkのuser systemd `Restart=always` を利用する。publisher daemon thread が予期せず停止すると従来UNIX読戻しが健全に見える欠陥を、既存Server lifecycle内で検出する。停止観測後の新規ローカル接続は拒否し、既に受理済みの結果-only handlerを既存30秒I/O期限に合わせ最大35秒待つ。終端又は期限でnonzero終了し既存service manager再起動へ戻す。未確認ACK・原結果・pin・Writer pendingは保全、元命令再送禁止。通常の一時publication障害のbackoff・停止操作・容量選択を変更しない。実稼働のunit policy/readinessと同一receiptの回復は別正式受入。

### Capacity successor #485
Control #469 / adopted ordered result return: append the empty metadata-only standby under the existing Owner approval and preserve historical receipts, pin, limits and authority. Source/CI and actual running Sink parity remain separate gates; no replay.
