# GitHub 公開前の確認

- [ ] コード、画像、アイコン、デモデータの由来と公開権限を確認する。両ライセンスで提供できる権利、第三者の表示条件、既に配布した版の契約を確認する。
- [ ] スクリーンショットは架空データだけで、旧ライセンス表記や実在の施設情報が写っていないことを確認する。
- [ ] 実運用ディレクトリを丸ごと ZIP 化しない。新しい配布用作業ツリーを用意し、下記の対象だけを追加する。
- [ ] GitHub で非公開の脆弱性報告を有効化し、連絡先を確認する。
- [ ] [テストと依存監査](../CONTRIBUTING.md) を実行し、配布物から README の試用手順を再現する。

```sh
git init -b main
git add .gitignore .gitattributes .htaccess .github LICENSE README.md CHANGELOG.md SECURITY.md CONTRIBUTING.md config.sample.ini config.demo.ini data/.htaccess docs index.cgi manage.py medcommittee requirements.txt requirements-test.txt static templates tests wsgi.py
git diff --cached --check
git diff --cached --name-only
git status --short --ignored
```

設定の実値、.secret_key、DB、バックアップ、添付、職員CSV、仮想環境、IDE情報がステージされていないことを確認します。独自の data_dir を作業ツリー内に置く場合はそのディレクトリも除外します。既存リポジトリでは追跡済みファイルと全履歴も別途点検します。秘密が漏れた場合は鍵や認証情報を更新してください。

初回コミット後は `git archive --format=zip --output=release.zip HEAD` で追跡対象だけを配布できます。
