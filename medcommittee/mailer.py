# -*- coding: utf-8 -*-
"""メール送信と通知文面

config.ini の [mail] enabled=true のときだけ実際に送信します。
無効時・デモモード時は送信せず MailLog に「未送信」として記録します
（管理画面の「メール送信履歴」で文面を確認できます）。
"""
import datetime
import smtplib
import ssl
from email.mime.text import MIMEText
from email.header import Header
from email.utils import formataddr, formatdate, make_msgid

from .config import config
from .models import (MailLog, Staff, CommitteeMember, Minutes, Meeting, Task,
                     APPROVER_MEMBER_ROLES, facility_name, get_setting, now)


def _app_link(path):
    base = config.app_url
    if not base:
        try:
            from bottle import request
            from .web import url
            base = request.urlparts.scheme + '://' + request.urlparts.netloc
            return base + url(path)
        except Exception:
            return ''
    return base + path


def send(recipients, subject, body, kind=''):
    """recipients: Staff のリスト or メールアドレスのリスト。戻り値: (送信数, 状態)"""
    addrs = []
    for r in recipients:
        if isinstance(r, Staff):
            if r.email and r.notify_mail and r.is_active:
                addrs.append(r.email)
        elif r:
            addrs.append(r)
    addrs = sorted(set(addrs))
    if not addrs:
        return 0, 'no_recipient'
    subject = '[%s] %s' % (facility_name(), subject)
    if not config.mail_enabled:
        MailLog.create(to_address=', '.join(addrs), subject=subject, body=body,
                       status='skipped', kind=kind,
                       error='デモモードのため送信していません' if config.demo_mode else 'メール送信が無効です（config.ini）')
        return len(addrs), 'skipped'
    try:
        _smtp_send(addrs, subject, body)
        MailLog.create(to_address=', '.join(addrs), subject=subject, body=body, status='sent', kind=kind)
        return len(addrs), 'sent'
    except Exception as e:  # 送信失敗でも業務処理は止めない
        MailLog.create(to_address=', '.join(addrs), subject=subject, body=body,
                       status='failed', kind=kind, error=str(e)[:500])
        return 0, 'failed'


def _smtp_send(addrs, subject, body):
    msg = MIMEText(body, 'plain', 'utf-8')
    msg['Subject'] = Header(subject, 'utf-8')
    msg['From'] = formataddr((str(Header(config.mail_from_name, 'utf-8')), config.mail_from))
    msg['To'] = config.mail_from          # 宛先は BCC で送る
    msg['Date'] = formatdate(localtime=True)
    msg['Message-ID'] = make_msgid()
    if config.mail_ssl:
        server = smtplib.SMTP_SSL(config.mail_host, config.mail_port, timeout=20,
                                  context=ssl.create_default_context())
    else:
        server = smtplib.SMTP(config.mail_host, config.mail_port, timeout=20)
        if config.mail_starttls:
            server.starttls(context=ssl.create_default_context())
    try:
        if config.mail_username:
            server.login(config.mail_username, config.mail_password)
        server.sendmail(config.mail_from, addrs, msg.as_string())
    finally:
        server.quit()


def _meeting_text(m):
    from .web import f_date, f_time
    t = f_time(m.start_time)
    if m.end_time:
        t += '〜' + f_time(m.end_time)
    lines = [
        '委員会：%s' % m.committee.name,
        '会　議：%s' % m.display_title,
        '日　時：%s %s' % (f_date(m.date), t),
        '場　所：%s' % (m.location or '未定'),
    ]
    if m.agenda:
        lines += ['', '■ 議題', m.agenda]
    return '\n'.join(lines)


def meeting_notice(meeting, kind='notice'):
    members = [cm.staff for cm in meeting.committee.current_members(meeting.date)
               if cm.staff.can_view(meeting.committee)]
    head = {
        'notice': '下記のとおり委員会を開催いたします。ご出席をお願いいたします。',
        'reminder': '委員会の開催が近づきましたのでお知らせいたします。',
        'cancel': '下記の委員会は中止となりました。',
    }[kind]
    subj = {'notice': '開催案内', 'reminder': '開催リマインド', 'cancel': '開催中止'}[kind]
    body = '%s\n\n%s\n\n詳細：%s\n' % (head, _meeting_text(meeting),
                                     _app_link('/meetings/%d' % meeting.id))
    return send(members, '%s：%s %s' % (subj, meeting.committee.name, meeting.date.strftime('%m/%d')),
                body, kind='meeting_' + kind)


def minutes_submitted(minutes):
    meeting = minutes.meeting
    approvers = [cm.staff for cm in meeting.committee.current_members()
                 if cm.role in APPROVER_MEMBER_ROLES]
    body = '議事録の承認依頼が届いています。\n\n%s\n\n確認・承認：%s\n' % (
        _meeting_text(meeting), _app_link('/meetings/%d/minutes' % meeting.id))
    return send(approvers, '議事録承認依頼：%s' % meeting.display_title, body, kind='minutes_submit')


def minutes_decided(minutes, approved):
    meeting = minutes.meeting
    to = [s for s in (minutes.submitted_by, minutes.author) if s and s.can_edit(meeting.committee)]
    if approved:
        body = '議事録が承認されました。\n\n%s\n\n%s\n' % (
            _meeting_text(meeting), _app_link('/meetings/%d/minutes' % meeting.id))
        subj = '議事録承認：%s' % meeting.display_title
    else:
        body = '議事録が差し戻されました。\n\nコメント：\n%s\n\n%s\n\n修正：%s\n' % (
            minutes.return_comment, _meeting_text(meeting),
            _app_link('/meetings/%d/minutes' % meeting.id))
        subj = '議事録差戻し：%s' % meeting.display_title
    return send(to, subj, body, kind='minutes_decide')


def task_assigned(task):
    if not task.assignee or not task.assignee.can_view(task.committee):
        return 0, 'no_recipient'
    from .web import f_date
    body = 'タスクが割り当てられました。\n\n委員会：%s\nタスク：%s\n期　限：%s\n\n%s\n\n%s\n' % (
        task.committee.name, task.title, f_date(task.due_date) or 'なし',
        task.detail, _app_link('/tasks/%d' % task.id))
    return send([task.assignee], 'タスク割当：%s' % task.title, body, kind='task_assign')


def run_reminders(today=None, verbose=False):
    """cron から呼ぶ定期リマインド（manage.py remind）"""
    from .web import f_date
    today = today or datetime.date.today()
    md = int(get_setting('reminder_days_meeting') or 3)
    td = int(get_setting('reminder_days_task') or 3)
    result = {'meetings': 0, 'tasks': 0}

    # 開催 N 日前の会議
    target = today + datetime.timedelta(days=md)
    for m in Meeting.select().where((Meeting.date > today) & (Meeting.date <= target) &
                                    (Meeting.status == '予定') & (Meeting.reminded_at.is_null())):
        _, status = meeting_notice(m, 'reminder')
        if status == 'failed':
            continue
        m.reminded_at = now()
        m.save()
        result['meetings'] += 1

    # 期限 N 日以内・期限切れの未完了タスク（担当者ごとにまとめて1通／1日1回）
    limit = today + datetime.timedelta(days=td)
    start_of_day = datetime.datetime.combine(today, datetime.time.min)
    tasks = (Task.select().where((Task.status != '完了') & (Task.due_date.is_null(False)) &
                                 (Task.due_date <= limit) & (Task.assignee.is_null(False)) &
                                 ((Task.reminded_at.is_null()) | (Task.reminded_at < start_of_day))))
    by_staff = {}
    for t in tasks:
        if not t.assignee.can_view(t.committee):
            continue
        by_staff.setdefault(t.assignee_id, []).append(t)
    for sid, items in by_staff.items():
        staff = Staff.get_by_id(sid)
        lines = []
        for t in sorted(items, key=lambda x: x.due_date):
            mark = '【期限切れ】' if t.due_date < today else ''
            lines.append('・%s%s（%s／期限 %s）' % (mark, t.title, t.committee.name, f_date(t.due_date)))
        body = '期限が近い、または期限を過ぎたタスクがあります。\n\n%s\n\n一覧：%s\n' % (
            '\n'.join(lines), _app_link('/tasks?mine=1'))
        _, status = send([staff], 'タスク期限のお知らせ（%d件）' % len(items), body, kind='task_reminder')
        if status == 'failed':
            continue
        Task.update(reminded_at=now()).where(Task.id.in_([t.id for t in items])).execute()
        result['tasks'] += len(items)
    if verbose:
        print('reminders:', result)
    return result
