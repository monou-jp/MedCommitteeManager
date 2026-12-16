#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CGI エントリーポイント（Apache / レンタルサーバ用）

・1行目の Python パスはサーバに合わせて変更してください（例: #!/usr/local/bin/python3）
・パーミッションは 755（または 705）にしてください
・依存ライブラリは `pip3 install -t lib -r requirements.txt` で lib/ に入れておくと確実です
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(HERE, 'lib')
if os.path.isdir(LIB):
    sys.path.insert(0, LIB)
sys.path.insert(0, HERE)
os.chdir(HERE)

try:
    import bottle
    from medcommittee.app import app
except Exception:  # 起動できない場合は原因を表示（ライブラリ未導入など）
    import traceback
    sys.stdout.write('Status: 500 Internal Server Error\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n')
    sys.stdout.write('MedCommittee Manager を起動できませんでした。\n'
                     '依存ライブラリ（bottle / peewee / jinja2）が導入されているか確認してください。\n\n')
    if os.environ.get('MCM_SHOW_ERRORS') == '1':
        traceback.print_exc(file=sys.stdout)
    sys.exit(0)

bottle.run(app, server='cgi')
