# -*- coding: utf-8 -*-
"""WSGI エントリーポイント（院内サーバ用）

  ・mod_wsgi / gunicorn / waitress 等から `application` を読み込みます
      gunicorn -w 4 -b 0.0.0.0:8080 wsgi:application
      waitress-serve --listen=0.0.0.0:8080 wsgi:application
  ・単体起動（waitress があれば waitress、無ければ標準ライブラリのサーバ）
      python3 wsgi.py --host 0.0.0.0 --port 8080
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(HERE, 'lib')
if os.path.isdir(LIB):
    sys.path.insert(0, LIB)
sys.path.insert(0, HERE)

from medcommittee.app import app as application  # noqa: E402


def main():
    import bottle
    p = argparse.ArgumentParser(description='MedCommittee Manager を起動します')
    p.add_argument('--host', default='127.0.0.1', help='待ち受けアドレス（院内公開時は 0.0.0.0）')
    p.add_argument('--port', type=int, default=8080)
    p.add_argument('--server', default='auto', help='auto / waitress / wsgiref')
    a = p.parse_args()
    server = a.server
    if server == 'auto':
        try:
            import waitress  # noqa: F401
            server = 'waitress'
        except ImportError:
            server = 'wsgiref'
            print('※ waitress が無いため簡易サーバで起動します（本番運用では pip install waitress を推奨）')
    print('MedCommittee Manager: http://%s:%d/' % ('localhost' if a.host in ('0.0.0.0', '127.0.0.1') else a.host, a.port))
    bottle.run(application, host=a.host, port=a.port, server=server, quiet=False)


if __name__ == '__main__':
    main()
