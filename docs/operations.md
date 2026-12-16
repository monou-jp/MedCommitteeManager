# 本番導入と運用

## 1. 初回セットアップ

Python 3.14 を使用する Linux の例です。Windows では Python のパスを `.venv\Scripts\python.exe` に読み替えます。時刻と年度計算はサーバのローカル時刻を使います。iCal は日本時間固定です。旧 v1 の DB には対応していません。

デモとは別の新しいディレクトリに展開し、専用のOSユーザーで作業します。アプリ一式は Web 公開ディレクトリの外に置きます。

```sh
cd /opt/medcommittee
umask 077
unset MCM_CONFIG
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt waitress
cp config.sample.ini config.ini
```

Windows でデモから切り替える場合は新しい PowerShell で作業します。設定のコピーは `Copy-Item config.sample.ini config.ini` です。既存の設定は上書きしないでください。

[設定例](../config.sample.ini) の次の項目を編集します。

| 項目 | 本番での設定 |
|---|---|
| app.data_dir | 例 `/var/lib/medcommittee`。空の専用ディレクトリを作成し実行ユーザーだけに読み書きを許可。相対指定はアプリのルート基準 |
| app.facility_name | 施設名。管理画面の値が優先 |
| app.demo_mode / debug | 両方 false |
| app.cookie_secure | HTTPS で true。ローカル HTTP で試すときのみ auto |
| app.base_url | 通常は空欄。サブパスなら `/committee` など |
| app.session_hours | 既定8時間。利用中は延長 |
| app.allowed_extensions / max_upload_mb | 必要な形式だけ許可。既定20 MB。複数ファイルは合計サイズにも上限あり |
| mail.enabled | 初期値 false。送信を有効にする場合は HTTPS の app_url、host、port、from_address を設定。認証には use_starttls または use_ssl を有効化 |

`MCM_CONFIG` を指定すると設定ファイルを切り替えられます。管理コマンド・常駐サービス・定期処理で同じ設定を使用してください。secret_key が空欄なら初回にデータディレクトリに鍵が生成されます。

```sh
.venv/bin/python manage.py init
.venv/bin/python wsgi.py --server waitress --host 127.0.0.1 --port 8080
```

対話式で管理者ID・氏名・固有の長いパスワードを入力します。起動コマンドをサービス管理機能に登録し、HTTPS リバースプロキシからのみ接続させます。許可するホストを限定し、転送ヘッダーはプロキシで上書きします。アプリ用ポートを外部に開放しないでください。

CGI を選ぶ場合は Apache で `index.cgi` だけを CGI として割り当て、`static/` のみを静的配信します。仮想環境の Python の絶対パスを先頭行に指定し、実行権限を付与します。PATH_INFO を有効にし、必要なら base_url と static_url を設定します。同梱の .htaccess は補助です。設定・データ・ソース一式を公開領域に置かないでください。

## 2. 初期運用

1. 管理者でシステム設定を開き、施設名・年度開始月・押印欄・通知日数を設定します。
2. 部署と職員を登録します。CSV 取込はテンプレートを使い、同姓同名や上書き対象を事前に確認します。ログインID・権限・初期パスワードの設定は管理者のみ可能です。
3. 委員会を作成し、公開範囲、必要開催回数、委員・役割・任期を登録します。年間計画で候補日を確認し、開催日を選択して登録します。
4. 会議に議題・出席・決定事項を記録し、議事録の承認を依頼します。同じ議事録を複数人が編集中に更新が競合した場合は、未保存の本文をコピーし、別タブで最新版を開いて差分を反映します。承認後の印刷物には現在の出席・タスク情報なども反映されるため、確定時点の記録が必要なら別途保存します。

一般職員は公開委員会と現在委員を務める非公開委員会を閲覧でき、担当タスクを更新できます。委員長・副委員長・委員会内の事務局はその委員会を編集できます。委員の登録・役割・任期・公開範囲の変更は全体の委員会事務局とシステム管理者に限ります。承認は委員長・副委員長・システム管理者が行えます。全体の委員会事務局は非公開を含む全委員会と職員マスタを扱えます。未承認本文・履歴は編集者と承認者に限定されます。会議資料・決定事項・タスクは議事録承認前でも委員会の閲覧者に表示されます。

## 3. 保守と復旧

以下はプロジェクト直下で仮想環境の Python を使います。

| コマンド | 用途 |
|---|---|
| `python manage.py create-admin USER` | 管理者追加 |
| `python manage.py set-password USER` | パスワード再設定とロック解除。既存セッション・購読URLも失効 |
| `python manage.py remind` | 開催・期限通知。毎朝1回、cron またはタスクスケジューラから実行 |
| `python manage.py backup /secure/backup --keep 14` | SQLite のみを専用フォルダに保存。古い medcommittee_*.db は世代数に従い削除 |

**管理画面とコマンドのDBバックアップには添付ファイルが含まれません。** 定期的に書き込みを停止し、DB、uploads、.secret_key、設定を同じ時点で保護された別媒体に保存します。更新前にも一式を保全します。

復旧はサービスと定期処理を停止し、現在の状態を退避してから、空の保存先に同じ時点のDBを medcommittee.db として配置し、uploads と鍵・設定を戻します。所有者と権限を確認し、同じ版のアプリで送信を止めた状態でログイン・会議・添付・集計を検証してから運用を再開します。復元時には旧パスワードや購読URLも戻るので、失効済みアカウントを再確認します。
