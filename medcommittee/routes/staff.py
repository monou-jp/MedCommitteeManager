# -*- coding: utf-8 -*-
"""職員マスタ・ログインアカウント・部署・CSV一括登録"""
import csv
import datetime
import io

from bottle import request, abort
from peewee import JOIN

from ..app import app
from .common import visible_committee_ids
from ..config import config
from .. import auth
from ..models import (Staff, Department, CommitteeMember, Committee, Attendance, Meeting, Task, Session,
                      ROLES, ROLE_LABELS, ATTENDED_STATUSES, fiscal_year_of, fiscal_range, now, db)
from ..web import (render, go, flash, log, login_required, form, form_int, query, current_user,
                   get_or_404, csv_response, demo_block)

PROTECTED_DEMO_USERS = ('admin', 'jimu', 'chair', 'nurse')


def _departments():
    return list(Department.select().order_by(Department.sort_order, Department.name))


@app.get('/staff')
@login_required(role='manager')
def staff_list():
    q = query('q')
    dept = query('dept')
    show = query('show', 'active')
    sq = Staff.select(Staff, Department).join(Department, JOIN.LEFT_OUTER).order_by(
        Department.sort_order.is_null(), Department.sort_order, Staff.kana, Staff.name)
    if show == 'active':
        sq = sq.where(Staff.is_active == True)  # noqa: E712
    elif show == 'login':
        sq = sq.where(Staff.username.is_null(False) & (Staff.is_active == True))  # noqa: E712
    elif show == 'inactive':
        sq = sq.where(Staff.is_active == False)  # noqa: E712
    if dept.isdigit():
        sq = sq.where(Staff.department == int(dept))
    if q:
        sq = sq.where(Staff.name.contains(q) | Staff.kana.contains(q) | Staff.email.contains(q) |
                      Staff.username.contains(q) | Staff.job_type.contains(q))
    staff = list(sq)
    counts = {}
    today = datetime.date.today()
    for cm in CommitteeMember.select().where(CommitteeMember.is_current_sql(today)):
        counts[cm.staff_id] = counts.get(cm.staff_id, 0) + 1
    return render('staff/list.html', active_page='staff', staff=staff, departments=_departments(),
                  q=q, dept=dept, show=show, counts=counts)


@app.get('/staff.csv')
@login_required(role='manager')
def staff_csv():
    rows = []
    for s in Staff.select().order_by(Staff.kana):
        rows.append([s.name, s.kana, s.dept_name, s.job_type, s.position, s.email, s.username or '', '',
                     s.role, '在職' if s.is_active else '退職'])
    return csv_response('職員一覧_%s.csv' % datetime.date.today().isoformat(), IMPORT_HEADER, rows)


def _account_state(s):
    return s.username, s.role, s.is_active, s.password_hash


def _save_staff(s, u, previous):
    changed = previous != _account_state(s)
    if s.id == u.id and not s.can_login:
        return '自分のログインを無効にはできません。'
    if config.demo_mode and previous[0] in PROTECTED_DEMO_USERS and changed:
        return 'デモ用アカウントのログイン設定は変更できません。'
    with db.atomic():
        if changed:
            s.ical_token = None
            if not s.username:
                s.password_hash = ''
        s.save(only=s.dirty_fields)
        if changed:
            Session.delete().where(Session.staff == s).execute()


def _staff_form(s, u):
    s.name = form('name')
    if not s.name:
        return '氏名を入力してください。'
    s.kana = form('kana')
    did = form_int('department_id')
    s.department = Department.get_or_none(Department.id == did) if did else None
    s.job_type = form('job_type')
    s.position = form('position')
    s.email = form('email')
    s.is_active = bool(form('is_active'))
    s.notify_mail = bool(form('notify_mail'))
    if u.is_admin:
        username = form('username') or None
        if username:
            dup = Staff.select().where((Staff.username == username) & (Staff.id != (s.id or 0))).exists()
            if dup:
                return 'ユーザーID「%s」は既に使われています。' % username
        if config.demo_mode and s.id and s.username in PROTECTED_DEMO_USERS and username != s.username:
            return 'デモ用アカウントのユーザーIDは変更できません。'
        s.username = username
        role = form('role')
        if role in ROLE_LABELS:
            if s.id == u.id and role != 'admin':
                return '自分自身の管理者権限は外せません。'
            s.role = role
        pw = request.forms.getunicode('password') or ''
        if pw:
            if config.demo_mode and s.username in PROTECTED_DEMO_USERS and s.id:
                return 'デモ用アカウントのパスワードは変更できません。'
            err = auth.validate_password_strength(pw)
            if err:
                return err
            s.password_hash = auth.hash_password(pw)
            s.failed_logins = 0
            s.locked_until = None
        if s.username and not s.password_hash:
            return 'ログインを許可する場合は初期パスワードを設定してください。'
    if s.id == u.id and not s.is_active:
        return '自分自身を無効にはできません。'
    s.updated_at = now()
    return None


@app.get('/staff/new')
@login_required(role='manager')
def staff_new():
    return render('staff/form.html', active_page='staff', s=Staff(is_active=True, notify_mail=True, role='user'),
                  departments=_departments(), roles=ROLES, is_new=True)


@app.post('/staff/new')
@login_required(role='manager')
def staff_create():
    u = current_user()
    s = Staff()
    err = _staff_form(s, u)
    if err:
        flash(err, 'danger')
        return render('staff/form.html', active_page='staff', s=s, departments=_departments(), roles=ROLES,
                      is_new=True)
    s.save()
    log('職員登録', s.name)
    flash('%s さんを登録しました。' % s.name)
    go('/staff')


@app.get('/staff/<sid:int>')
@login_required
def staff_detail(sid):
    u = current_user()
    s = get_or_404(Staff, sid)
    if not (u.is_manager or u.id == s.id):
        abort(403)
    today = datetime.date.today()
    fy = int(query('fy') or fiscal_year_of(today))
    fs, fe = fiscal_range(fy)
    cids = visible_committee_ids(u)
    memberships = list(CommitteeMember.select(CommitteeMember, Committee).join(Committee)
                       .where((CommitteeMember.staff == s) & CommitteeMember.committee.in_(cids))
                       .order_by(CommitteeMember.term_end.is_null(False), CommitteeMember.term_end.desc()))
    att = list(Attendance.select(Attendance, Meeting).join(Meeting)
               .where(Meeting.committee.in_(cids) & (Attendance.staff == s) & (Meeting.date >= fs) & (Meeting.date <= fe) &
                      (Meeting.status == '開催済')).order_by(Meeting.date))
    eligible = {m.id for m in Meeting.select().where(
        Meeting.committee.in_({cm.committee_id for cm in memberships}) &
        (Meeting.date >= fs) & (Meeting.date <= fe) & (Meeting.status == '開催済'))
        if any(cm.committee_id == m.committee_id and cm.is_current(m.date) for cm in memberships)}
    attended = len({a.meeting_id for a in att if a.meeting_id in eligible and a.status in ATTENDED_STATUSES})
    tasks = list(Task.select().where(Task.committee.in_(cids) & (Task.assignee == s)).order_by(Task.status == '完了', Task.due_date).limit(50))
    return render('staff/detail.html', active_page='staff', s=s, memberships=memberships, att=att,
                  attended=attended, target=len(eligible), tasks=tasks, fy=fy, today=today,
                  current_count=sum(1 for m in memberships if m.is_current(today)))


@app.get('/staff/<sid:int>/edit')
@login_required(role='manager')
def staff_edit(sid):
    s = get_or_404(Staff, sid)
    u = current_user()
    if s.is_admin and not u.is_admin:
        abort(403, 'システム管理者の情報はシステム管理者のみ編集できます。')
    return render('staff/form.html', active_page='staff', s=s, departments=_departments(), roles=ROLES,
                  is_new=False)


@app.post('/staff/<sid:int>/edit')
@login_required(role='manager')
def staff_update(sid):
    u = current_user()
    s = get_or_404(Staff, sid)
    if s.is_admin and not u.is_admin:
        abort(403)
    previous = _account_state(s)
    err = _staff_form(s, u)
    if err:
        flash(err, 'danger')
        go('/staff/%d/edit' % sid)
    err = _save_staff(s, u, previous)
    if err:
        flash(err, 'danger')
        go('/staff/%d/edit' % sid)
    log('職員更新', s.name)
    flash('%s さんの情報を更新しました。' % s.name)
    go('/staff/%d' % sid)


@app.post('/staff/<sid:int>/unlock')
@login_required(role='admin')
def staff_unlock(sid):
    s = get_or_404(Staff, sid)
    s.failed_logins = 0
    s.locked_until = None
    s.save()
    log('ロック解除', s.name)
    flash('%s さんのログインロックを解除しました。' % s.name)
    go('/staff/%d/edit' % sid)


@app.post('/staff/<sid:int>/delete')
@login_required(role='admin')
def staff_delete(sid):
    u = current_user()
    s = get_or_404(Staff, sid)
    if s.id == u.id:
        flash('自分自身は削除できません。', 'danger')
        go('/staff/%d/edit' % sid)
    if config.demo_mode and s.username in PROTECTED_DEMO_USERS:
        demo_block('デモ用アカウントは削除できません。')
    used = (Attendance.select().where(Attendance.staff == s).exists() or
            CommitteeMember.select().where((CommitteeMember.staff == s) & CommitteeMember.committee.in_(cids)).exists())
    if used:
        flash('出席記録や委員履歴があるため削除できません。退職の場合は「在職」のチェックを外してください。', 'warning')
        go('/staff/%d/edit' % sid)
    name = s.name
    s.delete_instance()
    log('職員削除', name)
    flash('%s さんを削除しました。' % name)
    go('/staff')


# ------------------------------------------------------------------ 部署
@app.get('/departments')
@login_required(role='manager')
def departments():
    rows = []
    for d in _departments():
        rows.append((d, Staff.select().where(Staff.department == d).count()))
    return render('staff/departments.html', active_page='staff', rows=rows)


@app.post('/departments')
@login_required(role='manager')
def departments_save():
    with db.atomic():
        for key in list(request.forms.keys()):
            if key.startswith('name_'):
                did = key[5:]
                d = Department.get_or_none(Department.id == did)
                if not d:
                    continue
                name = form(key)
                if form('delete_' + did):
                    if Staff.select().where(Staff.department == d).exists():
                        flash('「%s」は所属職員がいるため削除できません。' % d.name, 'warning')
                        continue
                    d.delete_instance()
                    continue
                if name and name != d.name and not Department.select().where(Department.name == name).exists():
                    d.name = name
                d.sort_order = form_int('sort_' + did, 0) or 0
                d.save()
        new = form('new_name')
        if new and not Department.select().where(Department.name == new).exists():
            Department.create(name=new, sort_order=form_int('new_sort', 0) or 0)
    log('部署更新', '')
    flash('部署を保存しました。')
    go('/departments')


# ------------------------------------------------------------------ CSV 一括登録
IMPORT_HEADER = ['氏名', 'ふりがな', '部署', '職種', '役職', 'メール', 'ユーザーID', '初期パスワード', '権限', '在職']


@app.get('/staff/import')
@login_required(role='manager')
def staff_import_page():
    return render('staff/import.html', active_page='staff', header=IMPORT_HEADER, result=None)


@app.get('/staff/import/template.csv')
@login_required(role='manager')
def staff_import_template():
    return csv_response('職員一括登録テンプレート.csv', IMPORT_HEADER, [
        ['山田 花子', 'やまだ はなこ', '看護部', '看護師', '主任', 'hanako@example.jp', 'h.yamada', 'Init2026pw', 'user', '在職'],
        ['佐藤 一郎', 'さとう いちろう', '診療部', '医師', '部長', '', '', '', '', '在職'],
    ])


@app.post('/staff/import')
@login_required(role='manager')
def staff_import():
    u = current_user()
    up = request.files.get('file')
    if not up:
        flash('CSVファイルを選択してください。', 'danger')
        go('/staff/import')
    raw = up.file.read(5 * 1024 * 1024 + 1)
    if len(raw) > 5 * 1024 * 1024:
        abort(413)
    text = None
    for enc in ('utf-8-sig', 'cp932'):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        flash('文字コードを判別できませんでした（UTF-8 または Shift_JIS で保存してください）。', 'danger')
        go('/staff/import')
    reader = csv.reader(io.StringIO(text))
    try:
        rows = list(reader)
    except csv.Error:
        abort(400, 'CSVの形式を確認してください。')
    if not rows:
        flash('CSVが空です。', 'danger')
        go('/staff/import')
    header = [h.strip() for h in rows[0]]
    idx = {h: i for i, h in enumerate(header)}
    if '氏名' not in idx:
        flash('1行目に見出し（氏名・部署…）が必要です。テンプレートをご利用ください。', 'danger')
        go('/staff/import')

    def col(r, name):
        i = idx.get(name)
        return r[i].strip() if i is not None and i < len(r) else ''

    role_map = {'システム管理者': 'admin', '委員会事務局': 'manager', '一般職員': 'user',
                'admin': 'admin', 'manager': 'manager', 'user': 'user'}
    result = {'created': 0, 'updated': 0, 'errors': []}
    with db.atomic():
        for n, r in enumerate(rows[1:], start=2):
            if not any(c.strip() for c in r):
                continue
            name = col(r, '氏名')
            if not name:
                result['errors'].append('%d行目：氏名が空です' % n)
                continue
            dname = col(r, '部署')
            dept = None
            if dname:
                dept, _ = Department.get_or_create(name=dname)
            username = col(r, 'ユーザーID') or None
            s = None
            if username:
                s = Staff.get_or_none(Staff.username == username)
            if s is None:
                q = Staff.select().where(Staff.name == name)
                q = q.where(Staff.department == dept) if dept else q.where(Staff.department.is_null())
                if q.count() > 1:
                    result['errors'].append('%d行目：同姓同名のためユーザーIDを指定してください' % n)
                    continue
                s = q.first()
                if s and username and s.username and username != s.username:
                    result['errors'].append('%d行目：既存のユーザーIDと一致しません' % n)
                    continue
            is_new = s is None
            if is_new:
                s = Staff(name=name)
            if s.is_admin and not u.is_admin:
                result['errors'].append('%d行目：管理者は更新できません' % n)
                continue
            previous = _account_state(s)
            s.kana = col(r, 'ふりがな') or s.kana or ''
            s.department = dept or s.department
            s.job_type = col(r, '職種') or s.job_type or ''
            s.position = col(r, '役職') or s.position or ''
            s.email = col(r, 'メール') or s.email or ''
            active = col(r, '在職')
            if active:
                s.is_active = active not in ('退職', '0', 'false', '無効')
            if u.is_admin:
                if username:
                    s.username = username
                role = role_map.get(col(r, '権限'))
                if role and not (s.id == u.id):
                    s.role = role
                pw = col(r, '初期パスワード')
                if pw:
                    err = auth.validate_password_strength(pw)
                    if err:
                        result['errors'].append('%d行目（%s）：%s' % (n, name, err))
                        continue
                    else:
                        s.password_hash = auth.hash_password(pw)
                if s.username and not s.password_hash:
                    result['errors'].append('%d行目（%s）：初期パスワードがないため登録を中止しました' % (n, name))
                    continue
            s.updated_at = now()
            err = _save_staff(s, u, previous)
            if err:
                result['errors'].append('%d行目（%s）：%s' % (n, name, err))
                continue
            result['created' if is_new else 'updated'] += 1
    log('職員CSV取込', '新規%d 更新%d エラー%d' % (result['created'], result['updated'], len(result['errors'])))
    return render('staff/import.html', active_page='staff', header=IMPORT_HEADER, result=result)
