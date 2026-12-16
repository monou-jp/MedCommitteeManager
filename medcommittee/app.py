# -*- coding: utf-8 -*-
"""アプリケーション本体（Bottle）

WSGI: wsgi.py の `application`
CGI : index.cgi から bottle の CGIServer で実行
"""
import datetime
import os
import traceback
import threading

import bottle
from bottle import Bottle, request, response, static_file

from .config import config, BASE_DIR
from .models import db, init_db, Minutes, Meeting, Task, Committee, CommitteeMember, APPROVER_MEMBER_ROLES
from . import web

bottle.BaseRequest.MEMFILE_MAX = 2 * 1024 * 1024
bottle.debug(config.debug)

app = Bottle()

_db_ready = False
_init_lock = threading.Lock()


@app.hook('before_request')
def _before():
    global _db_ready
    if not _db_ready:
        with _init_lock:
            if not _db_ready:
                init_db()
                _db_ready = True
    db.connect(reuse_if_open=True)
    if request.method == 'POST':
        if request.content_length < 0 or request.content_length > config.max_upload_bytes + 65536:
            bottle.abort(413)


@app.hook('after_request')
def _after():
    h = response.set_header
    h('X-Content-Type-Options', 'nosniff')
    h('X-Frame-Options', 'SAMEORIGIN')
    h('Referrer-Policy', 'same-origin')
    h('Content-Security-Policy',
      "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
      "img-src 'self' data:; frame-ancestors 'self'; form-action 'self'; base-uri 'self'")
    if not response.get_header('Cache-Control'):
        h('Cache-Control', 'no-store')


def nav_counts(user):
    if user is None:
        return {}
    today = datetime.date.today()
    from .routes.common import visible_committee_ids
    my_overdue = (Task.select().where(Task.committee.in_(visible_committee_ids(user)) &
                                      (Task.assignee == user) & (Task.status != '完了') &
                                      (Task.due_date < today)).count())
    q = Minutes.select().join(Meeting).where(Minutes.status == 'pending')
    if not user.is_admin:
        cids = [c for c, roles in user._memberships().items() if roles & set(APPROVER_MEMBER_ROLES)]
        q = q.where(Meeting.committee.in_(cids)) if cids else None
    approvals = q.count() if q is not None else 0
    return {'my_overdue': my_overdue, 'approvals': approvals}


web.jinja.globals['nav_counts'] = nav_counts
_orig_render = web.render


def render(name, **ctx):
    u = web.current_user()
    ctx.setdefault('nav', nav_counts(u))
    return _orig_render(name, **ctx)


web.render = render


# ---- 静的ファイル（WSGI 実行時。CGI では Apache が直接配信） ----
@app.get('/static/<path:path>')
def _static(path):
    resp = static_file(path, root=os.path.join(BASE_DIR, 'static'))
    resp.set_header('Cache-Control', 'public, max-age=604800')
    return resp


# ---- エラーページ ----
def _error_page(err, title):
    try:
        msg = err.body if isinstance(err.body, str) and err.body else ''
        tpl = 'error.html'
        return web.render(tpl, title=title, message=msg, code=err.status_code)
    except Exception:
        return '<h1>%s</h1>' % title


@app.error(400)
def _e400(err):
    return _error_page(err, '不正なリクエスト')


@app.error(403)
def _e403(err):
    return _error_page(err, 'アクセス権限がありません')


@app.error(404)
def _e404(err):
    if err.body and 'Not found' in str(err.body):
        err.body = ''
    return _error_page(err, 'ページが見つかりません')


@app.error(413)
def _e413(err):
    return _error_page(err, 'ファイルが大きすぎます')


@app.error(500)
def _e500(err):
    if err.exception and not config.debug:
        # 詳細はサーバーログ（stderr）へ
        import sys
        sys.stderr.write(''.join(traceback.format_exception(type(err.exception), err.exception,
                                                            err.exception.__traceback__)))
        err.body = '処理中にエラーが発生しました。時間をおいて再度お試しください。解決しない場合はシステム管理者へご連絡ください。'
    return _error_page(err, 'システムエラー')


# ---- ルート登録 ----
from .routes import main, committees, meetings, tasks, staff, reports, admin  # noqa: E402,F401
