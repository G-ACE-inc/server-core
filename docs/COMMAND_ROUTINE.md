# AI自由コマンド作成・簡易ゲート

**Profile scope:** 下記のServerTerminal/Actions送信手順はGPTアプリCHAT用。直接依頼されたSERVER_AIは通常のローカルeditor/shell/testを使用する。実行先・破損防止・Secret非表示の確認は共有するが、Actions要求・START/receipt・Master向けコマンド形式をローカル実行の条件にしない。

通常の実行は、CHAT自身が完成したShellコマンドを作成して既存の `host.command` から実行する。Gserver targetは純粋なフリーコマンド方式であり、Project登録、Git SHA、clean/dirty、本番/開発、コマンドの意味をTerminalが判定しない。対象Repoや作業ディレクトリはShell本文で`cd`して選び、既存のGitHub Actions → Gateway → Receiver → Hostを使用する。Masterに技術判断やコマンド選択を求めない。

送信・実行直前にAI自身が完成した入力を一度確認する。確認済みの事実は再利用する。
1. **破損**：対象ファイル、書込範囲、既存データ、他者の作業への影響、既存の権限・機密保護境界を確認する。
2. **誤り**：対象、実行先、パス、構文、引数、引用符、JSON形式、使用するツールの入力仕様を確認する。必要に応じ利用可能な既存の構文検査を使う。
3. **見直し**：完成したコマンド本文と実際の送信入力を照合し、不備を送信前に修正する。

検証対象は送信予定の完成入力とする。Shell/Python本文だけでなく、要求JSON、引数、実行先、パス、引用符、補助メタデータを照合し、長い会話やログから不要な文字列を要求に混入させない。利用可能な既存のローカル構文検査は、生成・送信の前に副作用なしで実行する。要求組立のみを構文検査の合格と数えない。検証後に本文・引数・実行先を変更したら影響する確認をやり直し、同じ完成入力について有効な合格証拠は再利用する。Secret形状への抵触は実際の返却理由から判定し、圧縮・符号化・別経路による検査回避を行わない。検証の自己申告やハッシュだけを実行許可・安全性承認と扱わない。

問題なければ即実行。修正可能な不備はAI自身で修正し、必要な差分確認後に実行する。実行結果を確認して開発を続ける。構文検査ツールが利用できない場合も、確認可能な範囲で自己確認し、既存の許可済み操作を進める。失敗時の原因分類・復旧・継続は既存Work Routine §6に従う。この簡易ゲートはMasterの承認、独立したテスト工程、逐次報告、入力・出力の恣意的な容量制限を増やさない。権限・認証・機密保護・不可逆操作の既存境界は守る。隔離開発が必要な場合だけ `dev.job` を使用する。

Masterへコマンドを渡す例外的な場合だけ `docs/MASTER_TERMINAL_COMMAND.md` を適用する。

生成時はShell文字列の多重連結を避け、Python本文を`.py`、Shell本文を`.sh`へ書き、既存の要求draftと`python3 scripts/chat_host_command_prepare.py --command-file <file> --language python --request-draft <draft.json> --output-directory .github/chat-host-requests`で組み立てられる。Python本文は展開しないquoted heredocへ変換する。構文確認が必要な場合はdraftなしの既存検査機能で、実行せずcompile等を行う。Gserver向け要求の組立だけでは構文検査済みと扱わない。要求ファイル名は`req_<24桁hex>.json`を自動生成し、JSONの改行・引用符はserializerへ任せる。draftのCurrent/SHA/START根拠は実際に確認したものを渡し、ツールは承認receiptや権限を作らない。draftなしならコマンドの構文確認だけを行い、要求は作成しない。

Gserver targetではSelectorとrequest assemblyは本文を変更せず、Shell/Python構文エラーも実Hostの実行結果として返す。`project_context`、`source_context`、`source_preflight`はGserverの実行ポリシーにしない。Gserver以外の既存targetでは、既存Selectorも最終本文を`bash -n`と、認識可能なquoted Python heredocのcompileで検査する。未閉鎖heredocの警告も拒否する。動的生成、inline `-c`、任意の複雑なShell内Pythonは全面解析せず、診断の`python_coverage`とparser versionを確認する。構文成功は実行先・SHAの鮮度・必要ファイル・コマンドの安全性・Runtime成功を証明しない。Source依存操作は既存`source_context`を使用し、失敗時は元の要求/Runと固定診断コードから修正する。SERVER_AI自身の通常VS実行へHost経路を強制しない。

2026-10-17の調査では、保存済み100要求の構文が正常でも、稼働Gatewayの秘匿置換・4000文字sliceを適用すると18本文が変わり11件が構文不正になった。生成と伝送を分けて検証し、エンコード等で秘匿処理を回避しない。登録済み内部配送先の正確なdata配送はGateway incident #28の設定・Source・実機証拠で別途確認する。ログの秘匿処理は維持し、credential値をコマンドへ埋め込まない。
