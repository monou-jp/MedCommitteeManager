# -*- coding: utf-8 -*-
"""システム設定・操作ログ・メール送信履歴・バックアップ"""
import datetime
import os
import platform
import sqlite3
import sys
import tempfile

import bottle
from bottle import request, response, static_file

from ..app import app
from ..config import config
from .. import mailer
from ..models import (Setting, ActivityLog, MailLog, Staff, SETTING_DEFAULTS, get_setting, db, now)
from ..web import (render, go, flash, log, login_required, form, form_int, query, current_user,
                   csv_response, demo_block, IS_CGI, f_size)

SETTING_KEYS = ['facility_name', 'fiscal_start_month', 'stamp_labels', 'minutes_template',
                'reminder_days_meeting', 'reminder_days_task']


@app.get('/admin/settings')
@login_required(role='admin')
def settings_page():
    values = {k: get_setting(k) for k in SETTING_KEYS}
    if not values['facility_name']:
        values['facility_name'] = config.facility_name
    try:
        db_size = os.path.getsize(config.db_path)
    except OSError:
        db_size = 0
    up_size = 0
    for root, _, files in os.walk(config.upload_dir):
        for f in files:
            try:
                up_size += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    sysinfo = [
        ('動作方式', 'CGI' if IS_CGI else 'WSGI（%s）' % request.environ.get('SERVER_SOFTWARE', '')),
        ('Python', '%s (%s)' % (platform.python_version(), sys.executable)),
        ('Bottle', bottle.__version__),
        ('データ保存先', config.data_dir),
        ('データベース', f_size(db_size)),
        ('添付ファイル', f_size(up_size)),
        ('メール送信', ('有効（%s:%d）' % (config.mail_host, config.mail_port)) if config.mail_enabled
         else ('無効（デモモード）' if config.demo_mode else '無効（config.ini の [mail] enabled）')),
        ('デモモード', 'オン' if config.demo_mode else 'オフ'),
        ('設定ファイル', config.path + ('' if os.path.exists(config.path) else '（未作成・既定値で動作中）')),
    ]
    return render('admin/settings.html', active_page='settings', v=values, sysinfo=sysinfo)


@app.post('/admin/settings')
@login_required(role='admin')
def settings_save():
    for k in SETTING_KEYS:
        v = request.forms.getunicode(k)
        if v is None:
            continue
        v = v.replace('\r\n', '\n')
        if k == 'fiscal_start_month':
            try:
                v = str(min(12, max(1, int(v))))
            except ValueError:
                v = '4'
        if k.startswith('reminder_days'):
            try:
                v = str(min(30, max(0, int(v))))
            except ValueError:
                v = SETTING_DEFAULTS[k]
        Setting.set_value(k, v.strip() if k != 'minutes_template' else v)
    log('システム設定更新', '')
    flash('設定を保存しました。')
    go('/admin/settings')


@app.post('/admin/test-mail')
@login_required(role='admin')
def test_mail():
    u = current_user()
    to = form('to') or u.email
    if not to:
        flash('送信先メールアドレスを入力してください。', 'danger')
        go('/admin/settings')
    n, st = mailer.send([to], 'テストメール', 'MedCommittee Manager からのテスト送信です。\n%s' % now(), kind='test')
    if st == 'sent':
        flash('%s にテストメールを送信しました。' % to)
    elif st == 'skipped':
        flash('メール送信が無効のため、送信履歴への記録のみ行いました。', 'info')
    else:
        flash('送信に失敗しました。メール送信履歴でエラー内容を確認してください。', 'danger')
    go('/admin/settings')


@app.post('/admin/reminders')
@login_required(role='admin')
def run_reminders():
    r = mailer.run_reminders()
    log('リマインド手動実行', str(r))
    flash('リマインドを実行しました（会議 %d 件・タスク %d 件）。' % (r['meetings'], r['tasks']))
    go('/admin/mails')


@app.get('/admin/backup')
@login_required(role='admin')
def backup():
    if config.demo_mode:
        demo_block('デモ環境ではバックアップのダウンロードはできません。')
    fd, tmp = tempfile.mkstemp(suffix='.db')
    os.close(fd)
    src = sqlite3.connect(config.db_path)
    dst = sqlite3.connect(tmp)
    with dst:
        src.backup(dst)
    src.close()
    dst.close()
    log('バックアップ取得', '')
    with open(tmp, 'rb') as f:
        data = f.read()
    os.remove(tmp)
    response.content_type = 'application/octet-stream'
    response.set_header('Content-Disposition', 'attachment; filename="medcommittee_%s.db"'
                        % datetime.datetime.now().strftime('%Y%m%d_%H%M'))
    return data


@app.get('/admin/logs')
@login_required(role='admin')
def logs():
    q = query('q')
    action = query('action')
    page = max(1, int(query('page') or 1))
    lq = ActivityLog.select().order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc())
    if q:
        lq = lq.where(ActivityLog.detail.contains(q) | ActivityLog.staff_name.contains(q))
    if action:
        lq = lq.where(ActivityLog.action == action)
    per = 50
    total = lq.count()
    actions = [r.action for r in ActivityLog.select(ActivityLog.action).distinct().order_by(ActivityLog.action)]
    return render('admin/logs.html', active_page='logs', logs=list(lq.paginate(page, per)), page=page,
                  pages=(total + per - 1) // per, q=q, action=action, actions=actions, total=total)


@app.get('/admin/logs.csv')
@login_required(role='admin')
def logs_csv():
    rows = [[l.created_at.strftime('%Y-%m-%d %H:%M:%S'), l.staff_name, l.action, l.detail, l.ip]
            for l in ActivityLog.select().order_by(ActivityLog.created_at.desc()).limit(20000)]
    return csv_response('操作ログ_%s.csv' % datetime.date.today().isoformat(),
                        ['日時', '職員', '操作', '内容', 'IP'], rows)


@app.get('/admin/mails')
@login_required(role='admin')
def mails():
    page = max(1, int(query('page') or 1))
    per = 30
    mq = MailLog.select().order_by(MailLog.created_at.desc(), MailLog.id.desc())
    total = mq.count()
    return render('admin/mails.html', active_page='mails', mails=list(mq.paginate(page, per)), page=page,
                  pages=(total + per - 1) // per)
