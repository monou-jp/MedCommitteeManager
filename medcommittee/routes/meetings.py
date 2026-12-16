# -*- coding: utf-8 -*-
"""会議・出席・議事録（承認ワークフロー/印刷/履歴）・決定事項・資料"""
import datetime
import difflib
import os
import secrets
from urllib.parse import quote

from bottle import request, response, abort, static_file

from ..app import app
from ..config import config
from .. import planner, mailer
from ..models import (Committee, CommitteeMember, Meeting, Attendance, Minutes, MinutesHistory, Decision,
                      Task, Document, Staff, MEETING_STATUSES, ATTENDANCE_STATUSES, ATTENDED_STATUSES,
                      TASK_PRIORITIES, fiscal_year_of, fiscal_range, get_setting, now, db)
from ..web import (render, go, back, flash, log, login_required, form, form_int, query, current_user,
                   get_or_404, parse_date, parse_time, f_date, f_time, csv_response, url)
from .common import (visible_committees, editable_committees, require_view, require_edit, active_staff,
                     staff_by_id, meeting_query_for)


# ------------------------------------------------------------------ 一覧
def _filtered_meetings(u):
    view = query('view', 'upcoming')
    cid = query('committee')
    status = query('status')
    q = query('q')
    fy = query('fy')
    today = datetime.date.today()
    mq = meeting_query_for(u)
    if cid:
        mq = mq.where(Meeting.committee == cid)
    if status:
        mq = mq.where(Meeting.status == status)
    if fy:
        s, e = fiscal_range(int(fy))
        mq = mq.where((Meeting.date >= s) & (Meeting.date <= e))
    if q:
        mq = mq.where(Meeting.title.contains(q) | Meeting.agenda.contains(q) | Committee.name.contains(q))
    if view == 'upcoming':
        mq = mq.where(Meeting.date >= today).order_by(Meeting.date, Meeting.start_time)
    elif view == 'past':
        mq = mq.where(Meeting.date < today).order_by(Meeting.date.desc(), Meeting.start_time.desc())
    else:
        mq = mq.order_by(Meeting.date.desc(), Meeting.start_time.desc())
    return mq, view


@app.get('/meetings')
@login_required
def meeting_list():
    u = current_user()
    mq, view = _filtered_meetings(u)
    page = max(1, int(query('page') or 1))
    per = 40
    total = mq.count()
    meetings = list(mq.paginate(page, per))
    minutes = {mn.meeting_id: mn for mn in Minutes.select().where(Minutes.meeting.in_([m.id for m in meetings]))} if meetings else {}
    fy_now = fiscal_year_of()
    return render('meetings/list.html', active_page='meetings', meetings=meetings, minutes=minutes,
                  view=view, committees=visible_committees(u, True), statuses=MEETING_STATUSES,
                  page=page, pages=(total + per - 1) // per, total=total,
                  fys=list(range(fy_now + 1, fy_now - 5, -1)),
                  can_create=bool(editable_committees(u)))


@app.get('/meetings.csv')
@login_required
def meeting_csv():
    u = current_user()
    mq, view = _filtered_meetings(u)
    rows = []
    for m in mq:
        mn = m.minutes
        s = m.attendance_summary()
        rows.append([m.id, m.committee.name, m.seq or '', m.display_title, m.date.isoformat(),
                     f_time(m.start_time), f_time(m.end_time), m.location, m.status,
                     mn.status_label if mn else '未作成', s['member_attended'], s['members'],
                     '%.0f' % s['rate'] if s['recorded'] and s['rate'] is not None else ''])
    return csv_response('会議一覧_%s.csv' % datetime.date.today().isoformat(),
                        ['ID', '委員会', '回', '会議名', '開催日', '開始', '終了', '場所', '状態', '議事録',
                         '出席委員', '委員数', '出席率(%)'], rows)


# ------------------------------------------------------------------ 作成・編集
def _meeting_from_form(m, u):
    cid = form_int('committee_id')
    c = Committee.get_or_none(Committee.id == cid) if cid else None
    if c is None:
        return '委員会を選択してください。'
    require_edit(u, c)
    if m.id and m.committee_id != c.id:
        return '登録済みの会議は別の委員会に移動できません。'
    m.committee = c
    m.title = form('title')
    m.date = parse_date(form('date'))
    if not m.date:
        return '開催日を入力してください。'
    m.start_time = parse_time(form('start_time'))
    m.end_time = parse_time(form('end_time'))
    if m.start_time and m.end_time and m.end_time <= m.start_time:
        return '終了時刻は開始時刻より後にしてください。'
    m.location = form('location')
    st = form('status') or '予定'
    m.status = st if st in MEETING_STATUSES else '予定'
    m.agenda = request.forms.getunicode('agenda') or ''
    m.notes = request.forms.getunicode('notes') or ''
    m.facilitator = staff_by_id(form_int('facilitator_id'))
    m.recorder = staff_by_id(form_int('recorder_id'))
    m.updated_at = now()
    return None


@app.get('/meetings/new')
@login_required
def meeting_new():
    u = current_user()
    committees = editable_committees(u)
    if not committees:
        abort(403, '会議を登録できる委員会がありません。')
    cid = form_int('committee') or (int(query('committee')) if query('committee').isdigit() else None)
    c = next((x for x in committees if x.id == cid), committees[0])
    m = Meeting(committee=c, date=parse_date(query('date')) or datetime.date.today() + datetime.timedelta(days=14),
                start_time=c.default_start_time, location=c.default_location, status='予定')
    if c.default_start_time and c.default_duration:
        end = (datetime.datetime.combine(m.date, c.default_start_time) +
               datetime.timedelta(minutes=c.default_duration)).time()
        m.end_time = end
    return render('meetings/form.html', active_page='meetings', m=m, committees=committees,
                  staff_list=active_staff(), statuses=MEETING_STATUSES, is_new=True,
                  mail_enabled=config.mail_enabled)


@app.post('/meetings/new')
@login_required
def meeting_create():
    u = current_user()
    m = Meeting(created_by=u)
    err = _meeting_from_form(m, u)
    if err:
        flash(err, 'danger')
        return render('meetings/form.html', active_page='meetings', m=m, committees=editable_committees(u),
                      staff_list=active_staff(), statuses=MEETING_STATUSES, is_new=True,
                      mail_enabled=config.mail_enabled)
    m.save()
    planner.renumber(m.committee, fiscal_year_of(m.date))
    log('会議登録', '%s %s' % (m.committee.name, m.date))
    msg = '会議を登録しました。'
    if form('send_notice'):
        n, st = mailer.meeting_notice(m)
        if st in ('sent', 'skipped'):
            m.notice_sent_at = now()
            m.save(only=[Meeting.notice_sent_at])
        msg += _mail_result_text(n, st, '開催案内')
    flash(msg)
    go('/meetings/%d' % m.id)


def _mail_result_text(n, st, what):
    if st == 'sent':
        return '%sを %d 名に送信しました。' % (what, n)
    if st == 'skipped':
        return '（%s：メール送信が無効のため送信していません。送信予定 %d 名・内容は管理画面の送信履歴で確認できます）' % (what, n)
    if st == 'failed':
        return '（%sの送信に失敗しました。メール設定を確認してください）' % what
    return '（%s：メールアドレスが登録された委員がいません）' % what


@app.get('/meetings/<mid:int>')
@login_required
def meeting_detail(mid):
    u = current_user()
    m = get_or_404(Meeting, mid)
    require_view(u, m.committee)
    att = list(Attendance.select().where(Attendance.meeting == m))
    groups = {}
    for a in att:
        groups.setdefault(a.status, []).append(a)
    can_edit = u.can_edit(m.committee)
    mn = m.minutes
    can_see_minutes = mn is not None and (mn.status == 'approved' or can_edit or u.can_approve(m.committee))
    decisions = list(Decision.select().where(Decision.meeting == m).order_by(Decision.sort_order, Decision.id))
    tasks = list(Task.select().where(Task.meeting == m).order_by(Task.id))
    docs = list(Document.select().where(Document.meeting == m).order_by(Document.uploaded_at))
    prev_m = (Meeting.select().where((Meeting.committee == m.committee) & (Meeting.date < m.date))
              .order_by(Meeting.date.desc()).first())
    next_m = (Meeting.select().where((Meeting.committee == m.committee) & (Meeting.date > m.date))
              .order_by(Meeting.date).first())
    return render('meetings/detail.html', active_page='meetings', m=m, att=att, groups=groups,
                  summary=m.attendance_summary(), can_edit=can_edit, mn=mn, can_see_minutes=can_see_minutes,
                  decisions=decisions, tasks=tasks, docs=docs, staff_list=[s for s in active_staff() if s.can_view(m.committee)] if can_edit else [],
                  priorities=TASK_PRIORITIES, statuses=MEETING_STATUSES, prev_m=prev_m, next_m=next_m,
                  attended_statuses=ATTENDED_STATUSES, mail_enabled=config.mail_enabled,
                  allowed_ext=', '.join(sorted(config.allowed_extensions)),
                  max_mb=config.max_upload_bytes // (1024 * 1024))


@app.get('/meetings/<mid:int>/edit')
@login_required
def meeting_edit(mid):
    u = current_user()
    m = get_or_404(Meeting, mid)
    require_edit(u, m.committee)
    return render('meetings/form.html', active_page='meetings', m=m, committees=[m.committee],
                  staff_list=active_staff(), statuses=MEETING_STATUSES, is_new=False,
                  mail_enabled=config.mail_enabled)


@app.post('/meetings/<mid:int>/edit')
@login_required
def meeting_update(mid):
    u = current_user()
    m = get_or_404(Meeting, mid)
    require_edit(u, m.committee)
    old_fy, old_date = fiscal_year_of(m.date), m.date
    err = _meeting_from_form(m, u)
    if err:
        flash(err, 'danger')
        go('/meetings/%d/edit' % mid)
    if old_date != m.date:
        m.reminded_at = None
    m.save()
    planner.renumber(m.committee, fiscal_year_of(m.date))
    if old_fy != fiscal_year_of(m.date):
        planner.renumber(m.committee, old_fy)
    log('会議更新', '%s %s' % (m.committee.name, m.date))
    flash('会議情報を更新しました。')
    go('/meetings/%d' % mid)


@app.post('/meetings/<mid:int>/status')
@login_required
def meeting_status(mid):
    u = current_user()
    m = get_or_404(Meeting, mid)
    require_edit(u, m.committee)
    st = form('status')
    if st not in MEETING_STATUSES:
        abort(400)
    m.status = st
    m.updated_at = now()
    m.save()
    planner.renumber(m.committee, fiscal_year_of(m.date))
    log('会議状態変更', '%s %s → %s' % (m.committee.name, m.date, st))
    msg = '状態を「%s」に変更しました。' % st
    if st == '中止' and form('notify'):
        n, s = mailer.meeting_notice(m, 'cancel')
        msg += _mail_result_text(n, s, '中止連絡')
    flash(msg)
    if st == '開催済' and not Attendance.select().where(Attendance.meeting == m).exists():
        flash('続けて出席者を記録してください。', 'info')
        go('/meetings/%d/attendance' % mid)
    go('/meetings/%d' % mid)


@app.post('/meetings/<mid:int>/notice')
@login_required
def meeting_notice(mid):
    u = current_user()
    m = get_or_404(Meeting, mid)
    require_edit(u, m.committee)
    n, st = mailer.meeting_notice(m)
    if st in ('sent', 'skipped'):
        m.notice_sent_at = now()
        m.save()
    log('開催案内送信', '%s %s' % (m.committee.name, m.date))
    flash(_mail_result_text(n, st, '開催案内').strip('（）'), 'success' if st == 'sent' else 'info')
    go('/meetings/%d' % mid)


@app.post('/meetings/<mid:int>/delete')
@login_required
def meeting_delete(mid):
    u = current_user()
    m = get_or_404(Meeting, mid)
    require_edit(u, m.committee)
    mn = m.minutes
    if mn and mn.status == 'approved' and not u.is_admin:
        flash('承認済みの議事録がある会議は、システム管理者のみ削除できます。', 'danger')
        go('/meetings/%d' % mid)
    c, fy, label = m.committee, fiscal_year_of(m.date), '%s %s' % (m.committee.name, m.date)
    for d in m.documents:
        try:
            os.remove(d.path)
        except OSError:
            pass
    m.delete_instance(recursive=True)
    planner.renumber(c, fy)
    log('会議削除', label)
    flash('会議を削除しました。')
    go('/committees/%d' % c.id)


@app.post('/meetings/<mid:int>/copy')
@login_required
def meeting_copy(mid):
    """前回の会議を元に次回を作成（議題・場所・時刻を引継ぎ）"""
    u = current_user()
    src = get_or_404(Meeting, mid)
    require_edit(u, src.committee)
    d = parse_date(form('date')) or (src.date + datetime.timedelta(days=28))
    m = Meeting.create(committee=src.committee, date=d, start_time=src.start_time, end_time=src.end_time,
                       location=src.location, agenda=src.agenda, facilitator=src.facilitator,
                       recorder=src.recorder, status='予定', created_by=u)
    planner.renumber(m.committee, fiscal_year_of(m.date))
    log('会議登録（複製）', '%s %s' % (m.committee.name, m.date))
    flash('前回の内容を引き継いで次回の会議を作成しました。日付・議題を確認してください。')
    go('/meetings/%d/edit' % m.id)


# ------------------------------------------------------------------ 出席
@app.get('/meetings/<mid:int>/attendance')
@login_required
def attendance_form(mid):
    u = current_user()
    m = get_or_404(Meeting, mid)
    require_edit(u, m.committee)
    existing = {a.staff_id: a for a in Attendance.select().where(Attendance.meeting == m) if a.staff_id}
    guests = list(Attendance.select().where((Attendance.meeting == m) & (Attendance.staff.is_null())))
    rows = []
    seen = set()
    for cm in m.committee.current_members(m.date):
        if cm.staff_id in seen:
            continue
        seen.add(cm.staff_id)
        rows.append({'staff': cm.staff, 'role': cm.role, 'att': existing.get(cm.staff_id), 'member': True})
    for sid, a in existing.items():
        if sid not in seen:
            rows.append({'staff': a.staff, 'role': a.member_role or '（委員外）', 'att': a, 'member': bool(a.member_role)})
    return render('meetings/attendance.html', active_page='meetings', m=m, rows=rows, guests=guests,
                  statuses=ATTENDANCE_STATUSES, staff_list=active_staff())


@app.post('/meetings/<mid:int>/attendance')
@login_required
def attendance_save(mid):
    u = current_user()
    m = get_or_404(Meeting, mid)
    require_edit(u, m.committee)
    roles = {cm.staff_id: cm.role for cm in m.committee.current_members(m.date)}
    with db.atomic():
        for key in list(request.forms.keys()):
            if key.startswith('status_'):
                sid = key[7:]
                st = form(key)
                if st not in ATTENDANCE_STATUSES:
                    continue
                staff = Staff.get_or_none(Staff.id == sid)
                if not staff:
                    continue
                a = Attendance.get_or_none((Attendance.meeting == m) & (Attendance.staff == staff))
                if a is None:
                    a = Attendance(meeting=m, staff=staff)
                a.status = st
                a.member_role = roles.get(staff.id, a.member_role or '')
                a.proxy_name = form('proxy_' + sid)
                a.note = form('note_' + sid)
                a.save()
            elif key.startswith('gstatus_'):
                aid = key[8:]
                a = Attendance.get_or_none((Attendance.id == aid) & (Attendance.meeting == m))
                if a:
                    if form('gdelete_' + aid):
                        a.delete_instance()
                        continue
                    a.status = form(key) if form(key) in ATTENDANCE_STATUSES else a.status
                    a.note = form('gnote_' + aid)
                    a.save()
        # 陪席者（委員以外）の追加
        extra_sid = form_int('extra_staff_id')
        if extra_sid:
            s = Staff.get_or_none(Staff.id == extra_sid)
            if s and s.id not in roles and not Attendance.select().where((Attendance.meeting == m) & (Attendance.staff == s)).exists():
                Attendance.create(meeting=m, staff=s, status='出席', note=form('extra_note') or '陪席')
        gname = form('guest_name')
        if gname:
            Attendance.create(meeting=m, guest_name=gname, status='出席', note=form('guest_note'))
    if m.status == '予定' and m.date <= datetime.date.today() and form('mark_held'):
        m.status = '開催済'
        m.save()
        planner.renumber(m.committee, fiscal_year_of(m.date))
    log('出席記録', '%s %s' % (m.committee.name, m.date))
    flash('出席を記録しました。')
    if form('stay'):
        go('/meetings/%d/attendance' % mid)
    go('/meetings/%d' % mid)


# ------------------------------------------------------------------ 議事録
def _minutes_prefill(m):
    """議題と委員会テンプレートから議事録本文の下書きを作成

    日時・場所・出席者は会議データから画面・印刷に自動表示されるため本文には含めない。
    """
    body = ''
    if m.agenda.strip():
        body += '## 議題\n'
        for line in m.agenda.strip().splitlines():
            line = line.strip().lstrip('-・*').strip()
            if line:
                body += '- %s\n' % line
        body += '\n'
    body += m.committee.minutes_template or get_setting('minutes_template')
    return body


def _attendance_lists(m):
    att = list(Attendance.select().where(Attendance.meeting == m))
    present = [a for a in att if a.status in ATTENDED_STATUSES]
    absent = [a for a in att if a.status == '欠席']
    return present, absent


def _can_see_minutes(u, m, mn):
    if mn is None:
        return False
    if mn.status == 'approved':
        return True
    return u.can_edit(m.committee) or u.can_approve(m.committee)


@app.get('/meetings/<mid:int>/minutes')
@login_required
def minutes_page(mid):
    u = current_user()
    m = get_or_404(Meeting, mid)
    require_view(u, m.committee)
    with db.atomic():
        mn = m.minutes
        can_edit = u.can_edit(m.committee)
        can_approve = u.can_approve(m.committee)
        if mn is None and not can_edit:
            flash('この会議の議事録はまだ作成されていません。', 'info')
            go('/meetings/%d' % mid)
        if mn is not None and not _can_see_minutes(u, m, mn):
            flash('議事録は承認後に閲覧できるようになります。', 'info')
            go('/meetings/%d' % mid)
        editing = can_edit and (mn is None or not mn.is_locked) and query('view') != '1'
        prefill = _minutes_prefill(m)
        history = list(MinutesHistory.select().where(MinutesHistory.minutes == mn)
                       .order_by(MinutesHistory.id.desc()).limit(30)) if mn and (can_edit or can_approve) else []
    decisions = list(Decision.select().where(Decision.meeting == m).order_by(Decision.sort_order, Decision.id))
    present, absent = _attendance_lists(m)
    return render('minutes/page.html', present=present, absent=absent, active_page='meetings', m=m, mn=mn, editing=editing,
                  can_edit=can_edit, can_approve=can_approve, prefill=prefill, history=history,
                  decisions=decisions, body=(mn.body if mn else prefill))


def _current_version(mn):
    latest = (MinutesHistory.select().where(MinutesHistory.minutes == mn)
              .order_by(MinutesHistory.id.desc()).first()) if mn else None
    return form_int('version') == (latest.id if latest else 0)


def _save_history(mn, action, u, comment=''):
    MinutesHistory.create(minutes=mn, revision=mn.revision, body=mn.body, action=action,
                          comment=comment, staff=u)


@app.post('/meetings/<mid:int>/minutes')
@login_required
def minutes_save(mid):
    u = current_user()
    m = get_or_404(Meeting, mid)
    require_edit(u, m.committee)
    body = (request.forms.getunicode('body') or '').replace('\r\n', '\n')
    action = form('action') or 'save'
    if action == 'submit' and not body.strip():
        flash('本文が空のため承認依頼できません。', 'danger')
        go('/meetings/%d/minutes' % mid)
    with db.atomic('IMMEDIATE'):
        mn = m.minutes
        if (mn and mn.is_locked) or not _current_version(mn):
            response.status = 409
            return render('minutes/conflict.html', m=m, body=body)
        if mn is None:
            mn = Minutes.create(meeting=m, body=body, author=u, updated_by=u, status='draft', revision=1)
            _save_history(mn, '作成', u)
        elif body != mn.body:
            mn.body = body
            mn.revision += 1
            mn.updated_by = u
            mn.updated_at = now()
            mn.save()
            _save_history(mn, '保存', u)
        if action == 'submit':
            mn.status = 'pending'
            mn.submitted_by = u
            mn.submitted_at = now()
            mn.return_comment = ''
            mn.save()
            _save_history(mn, '承認依頼', u)
    if action == 'submit':
        n, st = mailer.minutes_submitted(mn)
        log('議事録承認依頼', m.display_title)
        msg = '承認を依頼しました。'
        if st == 'sent':
            msg += '承認者 %d 名に通知しました。' % n
        flash(msg)
        if u.can_approve(m.committee):
            flash('あなたはこの委員会の承認者です。内容を確認して承認できます。', 'info')
        go('/meetings/%d/minutes' % mid)
    log('議事録保存', m.display_title)
    flash('下書きを保存しました（第%d版）。' % mn.revision)
    go('/meetings/%d/minutes' % mid)


@app.post('/meetings/<mid:int>/minutes/<action:re:approve|return|reopen|withdraw>')
@login_required
def minutes_workflow(mid, action):
    u = current_user()
    m = get_or_404(Meeting, mid)
    require_view(u, m.committee)
    mn = m.minutes
    if mn is None:
        abort(404)
    comment = form('comment')

    def commit(label):
        with db.atomic('IMMEDIATE'):
            if not _current_version(mn):
                flash('議事録が更新されました。最新の内容を確認してください。', 'danger')
                go('/meetings/%d/minutes' % mid)
            mn.save()
            _save_history(mn, label, u, comment)

    if action == 'approve':
        if not u.can_approve(m.committee) or mn.status != 'pending':
            abort(403, '承認権限がないか、承認待ちではありません。')
        mn.status = 'approved'
        mn.approved_by = u
        mn.approved_at = now()
        commit('承認')
        mailer.minutes_decided(mn, True)
        log('議事録承認', m.display_title)
        flash('議事録を承認しました。全職員（閲覧権限者）が閲覧できるようになりました。')
    elif action == 'return':
        if not u.can_approve(m.committee) or mn.status != 'pending':
            abort(403, '承認権限がないか、承認待ちではありません。')
        if not comment:
            flash('差戻しの理由（コメント）を入力してください。', 'danger')
            go('/meetings/%d/minutes' % mid)
        mn.status = 'returned'
        mn.return_comment = comment
        commit('差戻し')
        mailer.minutes_decided(mn, False)
        log('議事録差戻し', m.display_title)
        flash('議事録を差し戻しました。')
    elif action == 'withdraw':
        if not u.can_edit(m.committee) or mn.status != 'pending':
            abort(403)
        mn.status = 'draft'
        commit('承認依頼取消')
        log('議事録承認依頼取消', m.display_title)
        flash('承認依頼を取り消しました。編集できます。')
    elif action == 'reopen':
        if not (u.can_approve(m.committee) or u.is_admin) or mn.status != 'approved':
            abort(403, '承認済み議事録の再編集は承認者またはシステム管理者のみ可能です。')
        if not comment:
            flash('再編集の理由を入力してください（履歴に残ります）。', 'danger')
            go('/meetings/%d/minutes' % mid)
        mn.status = 'draft'
        mn.approved_by = None
        mn.approved_at = None
        commit('承認取消（再編集）')
        log('議事録承認取消', '%s：%s' % (m.display_title, comment))
        flash('承認を取り消し、下書きに戻しました。修正後に再度承認依頼してください。')
    go('/meetings/%d/minutes' % mid)


@app.get('/meetings/<mid:int>/minutes/print')
@login_required
def minutes_print(mid):
    u = current_user()
    m = get_or_404(Meeting, mid)
    require_view(u, m.committee)
    mn = m.minutes
    if not _can_see_minutes(u, m, mn):
        abort(403, '議事録は承認後に閲覧できます。')
    labels = [s.strip() for s in get_setting('stamp_labels').split(',') if s.strip()][:5]
    att = list(Attendance.select().where(Attendance.meeting == m))
    decisions = list(Decision.select().where(Decision.meeting == m).order_by(Decision.sort_order, Decision.id))
    tasks = list(Task.select().where(Task.meeting == m))
    log('議事録印刷', m.display_title)
    return render('minutes/print.html', m=m, mn=mn, labels=labels, att=att, decisions=decisions,
                  tasks=tasks, attended=ATTENDED_STATUSES)


@app.get('/meetings/<mid:int>/minutes/history/<hid:int>')
@login_required
def minutes_history(mid, hid):
    u = current_user()
    m = get_or_404(Meeting, mid)
    require_edit(u, m.committee) if not u.can_approve(m.committee) else None
    h = get_or_404(MinutesHistory, hid)
    if h.minutes.meeting_id != m.id:
        abort(404)
    prev = (MinutesHistory.select().where((MinutesHistory.minutes == h.minutes) &
                                          (MinutesHistory.id < h.id))
            .order_by(MinutesHistory.id.desc()).first())
    diff = list(difflib.unified_diff((prev.body if prev else '').splitlines(), h.body.splitlines(),
                                     lineterm='', n=2))[2:]
    return render('minutes/history.html', active_page='meetings', m=m, h=h, prev=prev, diff=diff)


# ------------------------------------------------------------------ 決定事項
@app.post('/meetings/<mid:int>/decisions')
@login_required
def decision_add(mid):
    u = current_user()
    m = get_or_404(Meeting, mid)
    require_edit(u, m.committee)
    content = request.forms.getunicode('content', '').strip()
    if not content:
        flash('決定事項の内容を入力してください。', 'danger')
        go('/meetings/%d' % mid)
    assignee = staff_by_id(form_int('assignee_id')) if form('make_task') else None
    if assignee and not assignee.can_view(m.committee):
        flash('この委員会を閲覧できる担当者を選択してください。', 'danger')
        go('/meetings/%d' % mid)
    with db.atomic('IMMEDIATE'):
        n = Decision.select().where(Decision.meeting == m).count()
        Decision.create(meeting=m, content=content, sort_order=n + 1)
        msg = '決定事項を登録しました。'
        if form('make_task'):
            t = Task.create(committee=m.committee, meeting=m, title=form('task_title') or content[:60],
                            detail=content, assignee=assignee,
                            assignee_note=form('assignee_note'), due_date=parse_date(form('due_date')),
                            priority=form('priority') or '中', created_by=u)
    if form('make_task'):
        mailer.task_assigned(t)
        msg += 'タスクも作成しました。'
    log('決定事項登録', '%s：%s' % (m.display_title, content[:40]))
    flash(msg)
    go('/meetings/%d' % mid)


@app.post('/decisions/<did:int>/edit')
@login_required
def decision_edit(did):
    u = current_user()
    d = get_or_404(Decision, did)
    require_edit(u, d.meeting.committee)
    content = request.forms.getunicode('content', '').strip()
    if content:
        d.content = content
        d.save()
        log('決定事項更新', d.meeting.display_title)
        flash('決定事項を更新しました。')
    go('/meetings/%d' % d.meeting_id)


@app.post('/decisions/<did:int>/delete')
@login_required
def decision_delete(did):
    u = current_user()
    d = get_or_404(Decision, did)
    require_edit(u, d.meeting.committee)
    mid = d.meeting_id
    d.delete_instance()
    log('決定事項削除', d.meeting.display_title)
    flash('決定事項を削除しました。')
    go('/meetings/%d' % mid)


# ------------------------------------------------------------------ 資料
@app.post('/meetings/<mid:int>/documents')
@login_required
def document_upload(mid):
    u = current_user()
    m = get_or_404(Meeting, mid)
    require_edit(u, m.committee)
    if request.content_length and request.content_length > config.max_upload_bytes + 64 * 1024:
        flash('ファイルサイズが上限（%dMB）を超えています。' % (config.max_upload_bytes // 1048576), 'danger')
        go('/meetings/%d' % mid)
    uploads = request.files.getall('file')
    os.makedirs(config.upload_dir, exist_ok=True)
    saved = []
    for up in uploads:
        if not up or not up.raw_filename:
            continue
        original = os.path.basename(up.raw_filename.replace('\\', '/'))
        ext = os.path.splitext(original)[1].lower().lstrip('.')
        if ext not in config.allowed_extensions:
            flash('「%s」は登録できないファイル形式です。' % original, 'danger')
            continue
        stored = '%s_%s.%s' % (datetime.date.today().strftime('%Y%m'), secrets.token_hex(12), ext)
        path = os.path.join(config.upload_dir, stored)
        size = 0
        with open(path, 'wb') as f:
            while True:
                chunk = up.file.read(65536)
                if not chunk:
                    break
                size += len(chunk)
                if size > config.max_upload_bytes:
                    break
                f.write(chunk)
        if size > config.max_upload_bytes:
            os.remove(path)
            flash('「%s」はサイズ上限を超えています。' % original, 'danger')
            continue
        Document.create(meeting=m, original_name=original[:200], stored_name=stored, size=size, uploaded_by=u)
        saved.append(original)
    if saved:
        log('資料アップロード', '%s：%s' % (m.display_title, '、'.join(saved)))
        flash('%d 件の資料を登録しました。' % len(saved))
    go('/meetings/%d' % mid)


@app.get('/documents/<did:int>')
@login_required
def document_download(did):
    u = current_user()
    d = get_or_404(Document, did)
    require_view(u, d.meeting.committee)
    if not os.path.exists(d.path):
        abort(404, 'ファイルが見つかりません。')
    resp = static_file(d.stored_name, root=config.upload_dir, download=True)
    inline = d.ext in ('pdf', 'png', 'jpg', 'jpeg', 'gif') and query('dl') != '1'
    disp = 'inline' if inline else 'attachment'
    resp.set_header('Content-Disposition', "%s; filename=\"document.%s\"; filename*=UTF-8''%s"
                    % (disp, d.ext, quote(d.original_name)))
    resp.set_header('Cache-Control', 'private, no-store')
    return resp


@app.post('/documents/<did:int>/delete')
@login_required
def document_delete(did):
    u = current_user()
    d = get_or_404(Document, did)
    require_edit(u, d.meeting.committee)
    mid, name = d.meeting_id, d.original_name
    try:
        os.remove(d.path)
    except OSError:
        pass
    d.delete_instance()
    log('資料削除', name)
    flash('資料「%s」を削除しました。' % name)
    go('/meetings/%d' % mid)
