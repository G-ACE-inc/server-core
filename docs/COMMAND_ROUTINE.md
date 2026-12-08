# AI自由コマンド作成・簡易ゲート

**Profile scope:** 下記のServerTerminal/Actions送信手順はGPTアプリCHAT用。直接依頼されたSERVER_AIは通常のローカルeditor/shell/testを使用する。実行先・破損防止・Secret非表示の確認は共有するが、Actions要求・START/receipt・Master向けコマンド形式をローカル実行の条件にしない。

通常の実行は、CHAT自身が完成したShellコマンドを作成して既存の `host.command` から実行する。Gserver targetは純粋なフリーコマンド方式であり、Project登録、Git SHA、clean/dirty、本番/開発、コマンドの意味をTerminalが判定しない。対象Repoや作業ディレクトリはShell本文で`cd`して選び、既存のGitHub Actions → Gateway → Receiver → Hostを使用する。Masterに技術判断やコマンド選択を求めない。

送信・実行直前にAI自身が完成した入力を一度確認する。確認済みの事実は再利用する。
1. **破損**：対象ファイル、書込範囲、既存データ、他者の作業への影響、既存の権限・機密保護境界を確認する。
2. **誤り**：対象、実行先、パス、構文、引数、引用符、JSON形式、使用するツールの入力仕様を確認する。利用可能なローカル実行環境で実際の非実行構文検査を行う。
3. **見直し**：完成した検証済み本文と、要求JSONから復元した本文・送信入力を照合する。修正後は変更箇所を再検証する。

問題なければ即実行。修正可能な不備はAI自身で修正し、必要な差分確認後に実行する。実行結果を確認して開発を続ける。ローカル検査が利用不能なら未検証と明記し、当該操作の安全な実行可否を判断する。文章上の確認を構文検査済みとしない。独立した許可済み作業は進める。この簡易ゲートはMasterの承認、独立したテスト工程、逐次報告、入力・出力の恣意的な容量制限を増やさない。権限・認証・機密保護・不可逆操作の既存境界は守る。隔離開発が必要な場合だけ `dev.job` を使用する。

Masterへコマンドを渡す例外的な場合だけ `docs/MASTER_TERMINAL_COMMAND.md` を適用する。

生成時はShell文字列の多重連結を避け、Python本文を`.py`、Shell本文を`.sh`へ書き、既存の要求draftと`python3 scripts/chat_host_command_prepare.py --command-file <file> --language python --request-draft <draft.json> --output-directory .github/chat-host-requests`で組み立てられる。Python本文は展開しないquoted heredocへ変換する。draft付きでは両Hostの著者側本文を実行せず bash -n と認識可能なquoted Python heredocのcompileで検査し、JSON parser・既存Selector入力仕様を照合する。生成ファイルのbytesと復元本文を読戻し確認し、authored_command_sha256、request_sha256、request_roundtrip_verifiedを返す。検証済みファイルをそのまま送信し、手動再生成しない。送信Toolが文字列を受け取る場合も同じJSON・本文hashを照合し、送信後は登録済み要求を読戻す。selectorが既存source_contextで包む本文は別のselected_command_sha256として区別する。Windows由来CRLFは検証前にLF化し結果に記録する。既存senderの入力契約を非送信で照合し、GITHUB_WORKFLOW_SHAは実行時に解決される書式だけを確認する。Actionsは選択済みcommandをjq -jで一時ファイルに復元し、既存senderの --host-command-file に渡す。末尾改行・UTF-8を含め送信本文を変えず、そのファイルから結果相関用SHA-256を計算する。旧 --host-command は互換維持。要求ファイル名はhelperが生成した`req_<24桁hex>.json`を本文と一緒にそのまま使用し、手入力で再構築しない。直接GitHub connectorでファイル登録する経路でhelper全体を利用できない場合も、既存の送信前確認において利用可能なローカル実行環境で`secrets.token_hex(12)`等により新規IDを生成し、最終送信パスを既存Selectorの`REQUEST.fullmatch`（`^[.]github/chat-host-requests/req_[a-f0-9]{24}[.]json# AI自由コマンド作成・簡易ゲート

**Profile scope:** 下記のServerTerminal/Actions送信手順はGPTアプリCHAT用。直接依頼されたSERVER_AIは通常のローカルeditor/shell/testを使用する。実行先・破損防止・Secret非表示の確認は共有するが、Actions要求・START/receipt・Master向けコマンド形式をローカル実行の条件にしない。

通常の実行は、CHAT自身が完成したShellコマンドを作成して既存の `host.command` から実行する。Gserver targetは純粋なフリーコマンド方式であり、Project登録、Git SHA、clean/dirty、本番/開発、コマンドの意味をTerminalが判定しない。対象Repoや作業ディレクトリはShell本文で`cd`して選び、既存のGitHub Actions → Gateway → Receiver → Hostを使用する。Masterに技術判断やコマンド選択を求めない。

送信・実行直前にAI自身が完成した入力を一度確認する。確認済みの事実は再利用する。
1. **破損**：対象ファイル、書込範囲、既存データ、他者の作業への影響、既存の権限・機密保護境界を確認する。
2. **誤り**：対象、実行先、パス、構文、引数、引用符、JSON形式、使用するツールの入力仕様を確認する。利用可能なローカル実行環境で実際の非実行構文検査を行う。
3. **見直し**：完成した検証済み本文と、要求JSONから復元した本文・送信入力を照合する。修正後は変更箇所を再検証する。

問題なければ即実行。修正可能な不備はAI自身で修正し、必要な差分確認後に実行する。実行結果を確認して開発を続ける。ローカル検査が利用不能なら未検証と明記し、当該操作の安全な実行可否を判断する。文章上の確認を構文検査済みとしない。独立した許可済み作業は進める。この簡易ゲートはMasterの承認、独立したテスト工程、逐次報告、入力・出力の恣意的な容量制限を増やさない。権限・認証・機密保護・不可逆操作の既存境界は守る。隔離開発が必要な場合だけ `dev.job` を使用する。

Masterへコマンドを渡す例外的な場合だけ `docs/MASTER_TERMINAL_COMMAND.md` を適用する。

生成時はShell文字列の多重連結を避け、Python本文を`.py`、Shell本文を`.sh`へ書き、既存の要求draftと`python3 scripts/chat_host_command_prepare.py --command-file <file> --language python --request-draft <draft.json> --output-directory .github/chat-host-requests`で組み立てられる。Python本文は展開しないquoted heredocへ変換する。draft付きでは両Hostの著者側本文を実行せず bash -n と認識可能なquoted Python heredocのcompileで検査し、JSON parser・既存Selector入力仕様を照合する。生成ファイルのbytesと復元本文を読戻し確認し、authored_command_sha256、request_sha256、request_roundtrip_verifiedを返す。検証済みファイルをそのまま送信し、手動再生成しない。送信Toolが文字列を受け取る場合も同じJSON・本文hashを照合し、送信後は登録済み要求を読戻す。selectorが既存source_contextで包む本文は別のselected_command_sha256として区別する。Windows由来CRLFは検証前にLF化し結果に記録する。既存senderの入力契約を非送信で照合し、GITHUB_WORKFLOW_SHAは実行時に解決される書式だけを確認する。Actionsは選択済みcommandをjq -jで一時ファイルに復元し、既存senderの --host-command-file に渡す。末尾改行・UTF-8を含め送信本文を変えず、そのファイルから結果相関用SHA-256を計算する。旧 --host-command は互換維持。）と同じ条件で照合する。検証した同一パス・本文を実際の登録入力に使用し、元request/Runの回収時は新規ID生成・再送をしない。JSONの改行・引用符はserializerへ任せる。draftのCurrent/SHA/START根拠は実際に確認したものを渡し、ツールは承認receiptや権限を作らない。draftなしならコマンドの構文確認だけを行い、要求は作成しない。

Gserverの受信側Selectorは引き続き本文を変更せず、自由Terminalの認可・既存実行結果を維持する。著者側の組立機能は送信前に不備を検出するが、新しいHost admission Gateにはしない。`project_context`、`source_context`、`source_preflight`はGserverの実行ポリシーにしない。Gserver以外の既存targetでは、既存Selectorも最終本文を`bash -n`と、認識可能なquoted Python heredocのcompileで検査する。未閉鎖heredocの警告も拒否する。動的生成、inline `-c`、任意の複雑なShell内Pythonは全面解析せず、診断の`python_coverage`とparser versionを確認する。構文成功は実行先・SHAの鮮度・必要ファイル・コマンドの安全性・Runtime成功を証明しない。Source依存操作は既存`source_context`を使用し、失敗時は元の要求/Runと固定診断コードから修正する。SERVER_AI自身の通常VS実行へHost経路を強制しない。

障害時は既存request/Runと実際の結果（必要なら非公開原本）を回収し、ローカル再現できる構文・入力形式、伝送不一致、実環境依存、認証・権限・安全性拒否、不明を区別する。元の処理の結果不明時は再送せず同じIDを回収する。コマンド不備と確認できた場合のみ修正・非実行再検証・既存許可内の再実行へ進む。安全性・認証・権限拒否を難読化、分割、別経路で回避しない。不明は不明のまま保持する。検証目的で本番変更コマンドを実行しない。パス・依存関係・実行先・権限・副作用は実際の対象契約やread-only証拠で確認し、ローカル構文合格を実機確認と混同しない。復旧後は元の未達作業に戻る（Workspace §6）。

2026-10-17の調査では、保存済み100要求の構文が正常でも、稼働Gatewayの秘匿置換・4000文字sliceを適用すると18本文が変わり11件が構文不正になった。生成と伝送を分けて検証し、エンコード等で秘匿処理を回避しない。登録済み内部配送先の正確なdata配送はGateway incident #28の設定・Source・実機証拠で別途確認する。ログの秘匿処理は維持し、credential値をコマンドへ埋め込まない。
