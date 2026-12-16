# -*- coding: utf-8 -*-
"""パスワード・セッション・CSRF"""
import base64
import datetime
import hashlib
import hmac
import secrets

from .models import Session, Staff, now
from .config import config

PBKDF2_ITERATIONS = 600000
MAX_FAILED = 5
LOCK_MINUTES = 15


def hash_password(password):
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, PBKDF2_ITERATIONS)
    return 'pbkdf2_sha256$%d$%s$%s' % (
        PBKDF2_ITERATIONS,
        base64.b64encode(salt).decode('ascii'),
        base64.b64encode(dk).decode('ascii'))


def verify_password(password, stored):
    try:
        algo, iters, salt, digest = stored.split('$')
        if algo != 'pbkdf2_sha256':
            return False
        dk = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'),
                                 base64.b64decode(salt), int(iters))
        return hmac.compare_digest(base64.b64encode(dk).decode('ascii'), digest)
    except (ValueError, TypeError):
        return False


def validate_password_strength(pw):
    if len(pw or '') < 8:
        return 'パスワードは8文字以上にしてください。'
    if pw.isdigit() or pw.isalpha():
        return 'パスワードは英字と数字（記号）を組み合わせてください。'
    return None


def authenticate(username, password):
    """(staff, error_message) を返す。ロックアウト付き"""
    staff = Staff.get_or_none((Staff.username == username) & (Staff.is_active == True))  # noqa: E712
    generic = 'ユーザー名またはパスワードが正しくありません。'
    if staff is None or not staff.password_hash:
        # タイミング差を減らすためダミー計算
        verify_password(password or '', 'pbkdf2_sha256$%d$AAAAAAAAAAAAAAAAAAAAAA==$x' % PBKDF2_ITERATIONS)
        return None, generic
    t = now()
    if staff.locked_until and staff.locked_until > t:
        return None, 'ログイン失敗が続いたため一時的にロックされています。しばらくしてから再度お試しください。'
    if verify_password(password or '', staff.password_hash):
        staff.failed_logins = 0
        staff.locked_until = None
        staff.last_login = t
        fields = [Staff.failed_logins, Staff.locked_until, Staff.last_login]
        if int(staff.password_hash.split('$')[1]) < PBKDF2_ITERATIONS:
            staff.password_hash = hash_password(password)
            fields.append(Staff.password_hash)
        staff.save(only=fields)
        return staff, None
    staff.failed_logins += 1
    if staff.failed_logins >= MAX_FAILED:
        staff.locked_until = t + datetime.timedelta(minutes=LOCK_MINUTES)
        staff.failed_logins = 0
    staff.save(only=[Staff.failed_logins, Staff.locked_until])
    return None, generic


def create_session(staff, ip=''):
    token = secrets.token_urlsafe(32)
    Session.create(
        token=hashlib.sha256(token.encode()).hexdigest(),
        staff=staff,
        csrf_token=secrets.token_urlsafe(24),
        expires_at=now() + datetime.timedelta(hours=config.session_hours),
        ip=ip[:64],
    )
    # 期限切れセッションの掃除（たまに）
    if secrets.randbelow(20) == 0:
        Session.delete().where(Session.expires_at < now()).execute()
    return token


def load_session(token):
    if not token:
        return None
    h = hashlib.sha256(token.encode()).hexdigest()
    s = (Session.select(Session, Staff).join(Staff)
         .where((Session.token == h) & (Session.expires_at > now()) & (Staff.is_active == True))  # noqa: E712
         .first())
    if s is None or not s.staff.can_login:
        return None
    # スライディング延長（残り半分を切ったら延長）
    remain = (s.expires_at - now()).total_seconds()
    if remain < config.session_hours * 1800:
        s.expires_at = now() + datetime.timedelta(hours=config.session_hours)
        s.save()
    return s


def destroy_session(token):
    if token:
        h = hashlib.sha256(token.encode()).hexdigest()
        Session.delete().where(Session.token == h).execute()


def sign(value):
    mac = hmac.new(config.secret_key.encode(), value.encode(), hashlib.sha256).hexdigest()[:32]
    return '%s.%s' % (value, mac)


def unsign(signed):
    if not signed or '.' not in signed:
        return None
    value, mac = signed.rsplit('.', 1)
    expect = hmac.new(config.secret_key.encode(), value.encode(), hashlib.sha256).hexdigest()[:32]
    return value if mac.isascii() and hmac.compare_digest(mac, expect) else None
