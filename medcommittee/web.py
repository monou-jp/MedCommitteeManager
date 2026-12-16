# -*- coding: utf-8 -*-
"""Bottle 共通ヘルパー（URL生成・テンプレート・認可・CSRF・フラッシュ）

CGI / WSGI のどちらで動いても正しい URL を出せるよう、
URL は必ず url() / static() 経由で生成します。
"""
import base64
import datetime
import functools
import json
import os
import secrets

import bottle
from bottle import request, response, redirect, abort
from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup

from .config import config, BASE_DIR
from . import auth
from .markup import render_markup
from .models import (ActivityLog, facility_name, ROLE_LABELS, MINUTES_STATUS_LABELS, now)

SESSION_COOKIE = 'mcm_session'
ANON_CSRF_COOKIE = 'mcm_csrf'
FLASH_COOKIE = 'mcm_flash'

WEEKDAYS = '月火水木金土日'
IS_CGI = 'GATEWAY_INTERFACE' in os.environ


# ------------------------------------------------------------------ URL
def base_path():
    if config.base_url:
        return config.base_url
    env = request.environ
    script = env.get('SCRIPT_NAME', '').rstrip('/')
    req_uri = env.get('REQUEST_URI')
    if script and req_uri is not None and not req_uri.startswith(script):
        # mod_rewrite で index.cgi を隠している（きれいな URL）
        return script.rsplit('/', 1)[0]
    return script


def url(path='/', **query):
    if not path.startswith('/'):
        path = '/' + path
    u = base_path() + path
    q = [(k, v) for k, v in query.items() if v not in (None, '')]
    if q:
        from urllib.parse import urlencode
        u += '?' + urlencode(q)
    return u


def static(path):
    if config.static_url:
        prefix = config.static_url
    else:
        script = request.environ.get('SCRIPT_NAME', '')
        if script.endswith('.cgi') or script.endswith('.py'):
            # CGI: static/ は Apache が直接配信
            prefix = script.rsplit('/', 1)[0] + '/static'
        else:
            prefix = base_path() + '/static'
    ver = _static_version()
    return '%s/%s?v=%s' % (prefix, path, ver)


_static_ver = None


def _static_version():
    global _static_ver
    if _static_ver is None:
        try:
            _static_ver = str(int(os.path.getmtime(os.path.join(BASE_DIR, 'static', 'css', 'app.css'))))
        except OSError:
            _static_ver = '1'
    return _static_ver


def go(path, **query):
    redirect(url(path, **query))


def back(default='/'):
    """Referer が同一サイトならそこへ戻る"""
    ref = request.get_header('Referer', '')
    host = request.get_header('Host', '')
    from urllib.parse import urlsplit
    if ref and host and '\\' not in ref and ref.startswith(('https://' + host + '/', 'http://' + host + '/')) and urlsplit(ref).scheme == request.urlparts.scheme:
        redirect(ref)
    go(default)


# ------------------------------------------------------------------ 日付ユーティリティ
def parse_date(s):
    if not s:
        return None
    try:
        return datetime.datetime.strptime(s.strip(), '%Y-%m-%d').date()
    except ValueError:
        return None


def parse_time(s):
    if not s:
        return None
    for fmt in ('%H:%M', '%H:%M:%S'):
        try:
            return datetime.datetime.strptime(s.strip(), fmt).time()
        except ValueError:
            pass
    return None


def _to_date(d):
    if isinstance(d, str):
        return parse_date(d)
    if isinstance(d, datetime.datetime):
        return d.date()
    return d


def f_date(d, fmt='full'):
    d = _to_date(d)
    if not d:
        return ''
    w = WEEKDAYS[d.weekday()]
    if fmt == 'short':
        return '%d/%d(%s)' % (d.month, d.day, w)
    if fmt == 'iso':
        return d.isoformat()
    if fmt == 'ym':
        return '%d年%d月' % (d.year, d.month)
    return '%d年%d月%d日(%s)' % (d.year, d.month, d.day, w)


def f_time(t):
    if not t:
        return ''
    if isinstance(t, str):
        t = parse_time(t)
        if not t:
            return ''
    return '%d:%02d' % (t.hour, t.minute)


def f_datetime(dt):
    if not dt:
        return ''
    if isinstance(dt, str):
        try:
            dt = datetime.datetime.strptime(dt[:19], '%Y-%m-%d %H:%M:%S')
        except ValueError:
            return dt
    return '%d/%02d/%02d %d:%02d' % (dt.year, dt.month, dt.day, dt.hour, dt.minute)


def f_size(n):
    n = n or 0
    for unit in ('B', 'KB', 'MB', 'GB'):
        if n < 1024:
            return ('%d %s' % (n, unit)) if unit == 'B' else ('%.1f %s' % (n, unit))
        n /= 1024.0
    return '%.1f TB' % n


def days_until(d):
    d = _to_date(d)
    if not d:
        return None
    return (d - datetime.date.today()).days


# ------------------------------------------------------------------ セッション・ユーザー
def _cookie_kwargs():
    secure = config.cookie_secure
    if secure == 'auto':
        is_https = (request.environ.get('HTTPS', '').lower() in ('on', '1')
                    or request.environ.get('wsgi.url_scheme') == 'https'
                    or request.get_header('X-Forwarded-Proto', '') == 'https')
    else:
        is_https = secure in ('true', '1', 'yes')
    from urllib.parse import urlsplit
    path = urlsplit(base_path()).path or '/'
    if path.endswith('.cgi') or path.endswith('.py'):
        path = path.rsplit('/', 1)[0]
    if not path.endswith('/'):
        path += '/'
    return {'httponly': True, 'samesite': 'Lax', 'secure': is_https, 'path': path}


def current_session():
    if 'mcm.session' not in request.environ:
        token = request.get_cookie(SESSION_COOKIE)
        request.environ['mcm.session'] = auth.load_session(token)
    return request.environ['mcm.session']


def current_user():
    s = current_session()
    return s.staff if s else None


def login_user(staff):
    token = auth.create_session(staff, client_ip())
    response.set_cookie(SESSION_COOKIE, token, **_cookie_kwargs())
    request.environ.pop('mcm.session', None)


def logout_user():
    auth.destroy_session(request.get_cookie(SESSION_COOKIE))
    response.delete_cookie(SESSION_COOKIE, path=_cookie_kwargs()['path'])


def client_ip():
    return request.environ.get('REMOTE_ADDR', '') or ''


def csrf_token():
    s = current_session()
    if s:
        return s.csrf_token
    tok = request.environ.get('mcm.anon_csrf')
    if tok:
        return tok
    signed = request.get_cookie(ANON_CSRF_COOKIE)
    tok = auth.unsign(signed) if signed else None
    if not tok:
        tok = secrets.token_urlsafe(18)
        response.set_cookie(ANON_CSRF_COOKIE, auth.sign(tok), **_cookie_kwargs())
    request.environ['mcm.anon_csrf'] = tok
    return tok


def check_csrf():
    sent = request.forms.get('_csrf') or request.get_header('X-CSRF-Token', '')
    expected = csrf_token()
    import hmac
    if not sent or not sent.isascii() or not hmac.compare_digest(str(sent), str(expected)):
        abort(400, '画面の有効期限が切れたか、不正なリクエストです。ページを再読み込みしてやり直してください。')


# ------------------------------------------------------------------ フラッシュメッセージ
def flash(message, kind='success'):
    items = request.environ.setdefault('mcm.flash_out', [])
    items.append([kind, message])
    data = base64.urlsafe_b64encode(json.dumps(items, ensure_ascii=False).encode()).decode()
    response.set_cookie(FLASH_COOKIE, data, **_cookie_kwargs())


def pop_flashes():
    raw = request.get_cookie(FLASH_COOKIE)
    if not raw:
        return []
    response.delete_cookie(FLASH_COOKIE, path=_cookie_kwargs()['path'])
    try:
        return json.loads(base64.urlsafe_b64decode(raw.encode()).decode())
    except Exception:
        return []


# ------------------------------------------------------------------ 操作ログ
def log(action, detail=''):
    u = current_user()
    ActivityLog.create(staff=u, staff_name=u.name if u else '', action=action,
                       detail=detail, ip=client_ip()[:64])


# ------------------------------------------------------------------ デコレータ
def login_required(func=None, role=None):
    """ログイン必須。role='manager' / 'admin' で権限制限。POST は CSRF 検証"""
    def deco(f):
        @functools.wraps(f)
        def wrapper(*a, **kw):
            u = current_user()
            if u is None:
                nxt = url(request.path) + ('?' + request.query_string if request.query_string else '')
                go('/login', next=nxt if request.method == 'GET' and request.path != '/' else None)
            if role == 'admin' and not u.is_admin:
                abort(403, 'この操作はシステム管理者のみ実行できます。')
            if role == 'manager' and not u.is_manager:
                abort(403, 'この操作は委員会事務局権限が必要です。')
            if request.method == 'POST':
                check_csrf()
            return f(*a, **kw)
        return wrapper
    if func is not None:
        return deco(func)
    return deco


def demo_block(message='デモ環境ではこの操作は無効です。'):
    if config.demo_mode:
        flash(message, 'warning')
        back()


# ------------------------------------------------------------------ テンプレート
def _icon(name, cls=''):
    return Markup('<svg class="i %s" aria-hidden="true"><use href="%s#%s"></use></svg>'
                  % (cls, static('img/icons.svg'), name))


def _csrf_input():
    return Markup('<input type="hidden" name="_csrf" value="%s">' % csrf_token())


def _nl2br(s):
    from markupsafe import escape
    return Markup('<br>'.join(escape(s or '').split('\n')))


jinja = Environment(
    loader=FileSystemLoader(os.path.join(BASE_DIR, 'templates')),
    autoescape=select_autoescape(['html', 'xml']),
    trim_blocks=True, lstrip_blocks=True,
)
jinja.filters.update({
    'date': f_date, 'time': f_time, 'datetime': f_datetime, 'filesize': f_size,
    'markup': lambda s: Markup(render_markup(s or '')), 'nl2br': _nl2br,
    'days_until': days_until,
    'weekday': lambda d: WEEKDAYS[_to_date(d).weekday()] if _to_date(d) else '',
})
jinja.globals.update({
    'url': url, 'static': static, 'icon': _icon, 'csrf_input': _csrf_input,
    'config': config, 'ROLE_LABELS': ROLE_LABELS, 'MINUTES_STATUS_LABELS': MINUTES_STATUS_LABELS,
    'IS_CGI': IS_CGI,
})


def render(name, **ctx):
    ctx.setdefault('current_user', current_user())
    ctx.setdefault('flashes', pop_flashes())
    ctx.setdefault('today', datetime.date.today())
    ctx.setdefault('facility', facility_name())
    ctx.setdefault('request', request)
    ctx['csrf_token'] = csrf_token
    return jinja.get_template(name).render(**ctx)


def get_or_404(model, pk):
    try:
        pk = int(pk)
    except (TypeError, ValueError):
        abort(404)
    obj = model.get_or_none(model.id == pk)
    if obj is None:
        abort(404, 'データが見つかりません。削除された可能性があります。')
    return obj


def form(name, default=''):
    v = request.forms.getunicode(name)
    if v is None:
        return default
    return v.strip()


def form_int(name, default=None):
    try:
        return int(form(name))
    except (TypeError, ValueError):
        return default


def query(name, default=''):
    v = request.query.getunicode(name)
    value = v.strip() if v is not None else default
    if name in ('page', 'interval', 'nth', 'weekday', 'day', 'start_offset') and value:
        if not (len(value) <= 8 and (value.isdecimal() or (name == 'nth' and value == '-1'))):
            abort(400)
        if name == 'weekday' and int(value) > 6:
            abort(400)
    if name == 'fy' and value and not (len(value) == 4 and value.isdecimal() and 1000 <= int(value) <= 9997):
        abort(400, '年度を4桁で指定してください。')
    return value


def csv_response(filename, header, rows):
    import csv
    import io
    from urllib.parse import quote
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator='\r\n')
    w.writerow(header)
    for r in rows:
        w.writerow(["'" + c if isinstance(c, str) and c.lstrip().startswith(('=', '+', '-', '@'))
                    else c for c in r])
    response.content_type = 'text/csv; charset=utf-8'
    response.set_header('Content-Disposition',
                        "attachment; filename=\"export.csv\"; filename*=UTF-8''%s" % quote(filename))
    return '﻿' + buf.getvalue()   # Excel で文字化けしないよう BOM 付き
