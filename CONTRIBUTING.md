# 開発と貢献

[README](README.md) に従って仮想環境を作成し、依存パッケージを導入します。以下の python はその仮想環境のものを使います。

```sh
python -m unittest discover -s tests -v
python -m pip install pip-audit
python -m pip_audit -r requirements.txt
```

テストは一時ディレクトリの SQLite を使います。動作変更には権限ごとの期待結果と回帰テストを添えてください。報告や画像は架空のデータだけを使います。セキュリティ問題は [非公開で報告](SECURITY.md) してください。

本プロジェクトには AGPL-3.0-only 版と有償独自ライセンス版があります。コードの提供を希望する場合は、事前に両方での利用・再許諾条件をメンテナーと相談してください。合意が確認できるまで外部のコードは取り込みません。

## ブラウザ・メールの結合テスト

Chrome を導入した環境でプロジェクト直下から実行します。各スクリプトは新しい一時DBを使用し、実行中だけローカルにテストサーバを起動します。外部メールサーバや実運用データは不要です。

```sh
python -m pip install -r requirements-test.txt
python tests/browser_check.py
python tests/smtp_check.py
```

Edge の場合は環境変数 `BROWSER_CHANNEL` に `msedge` を指定します。ブラウザテストの通常実行では画像ファイルを変更しません。`MCM_CAPTURE_DEMO=1` を設定すると、承認待ちの医療安全管理委員会の会議を使って docs/img の5枚を更新します。年度開始直後など該当会議がない場合は画像の更新を行わないでください。

[検証項目と対象外の範囲](docs/verification.md)
