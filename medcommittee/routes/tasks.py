# -*- coding: utf-8 -*-
"""タスク（委員会の宿題・改善活動）"""
import datetime

from bottle import request, abort

from ..app import app
from .. import mailer
from ..models import Committee, Meeting, Task, Staff, TASK_STATUSES, TASK_PRIORITIES, now
from ..web import (render, go, back, flash, log, login_required, form, form_int, query, current_user,
                   get_or_404, parse_date, f_date, csv_response)
from .common import (visible_committees, visible_committee_ids, editable_committees, require_view,
                     require_edit, active_staff, staff_by_id)


def _filtered(u):
    cids = visible_committee_ids(u)
    tq = (Task.select(Task, Committee).join(Committee).where(Task.committee.in_(cids)))
    mine = query('mine') == '1'
    status = query('status', 'open')
    cid = query('committee')
    q = query('q')
    assignee = query('assignee')
    today = datetime.date.today()
    if mine:
        tq = tq.where(Task.assignee == u)
    if assignee.isdigit():
        tq = tq.where(Task.assignee == int(assignee))
    if status == 'open':
        tq = tq.where(Task.status != '完了')
    elif status == 'overdue':
        tq = tq.where((Task.status != '完了') & (Task.due_date < today))
    elif status in TASK_STATUSES:
        tq = tq.where(Task.status == status)
    if cid.isdigit():
        tq = tq.where(Task.committee == int(cid))
    if q:
        tq = tq.where(Task.title.contains(q) | Task.detail.contains(q))
    if status == '完了':
        tq = tq.order_by(Task.completed_at.desc())
    else:
        tq = tq.order_by(Task.due_date.is_null(), Task.due_date, Task.id)
    return tq, {'mine': mine, 'status': status, 'committee': cid, 'q': q, 'assignee': assignee}


@app.get('/tasks')
@login_required
def task_list():
    u = current_user()
    tq, f = _filtered(u)
    tasks = list(tq.limit(300))
    return render('tasks/list.html', active_page='tasks', tasks=tasks, f=f,
                  committees=visible_committees(u, True), statuses=TASK_STATUSES,
                  can_create=bool(editable_committees(u)), staff_list=active_staff())


@app.get('/tasks.csv')
@login_required
def task_csv():
    u = current_user()
    tq, f = _filtered(u)
    rows = []
    for t in tq:
        rows.append([t.id, t.committee.name, t.title, t.detail, t.assignee.name if t.assignee else '',
                     t.assignee_note, t.due_date.isoformat() if t.due_date else '', t.priority, t.status,
                     t.progress_note, t.created_at.strftime('%Y-%m-%d'),
                     t.completed_at.strftime('%Y-%m-%d') if t.completed_at else ''])
    return csv_response('タスク一覧_%s.csv' % datetime.date.today().isoformat(),
                        ['ID', '委員会', 'タスク', '内容', '担当者', '担当部署等', '期限', '優先度', '状態',
                         '進捗メモ', '登録日', '完了日'], rows)


def _task_from_form(t, u):
    cid = form_int('committee_id')
    c = Committee.get_or_none(Committee.id == cid) if cid else None
    if c is None:
        return '委員会を選択してください。'
    require_edit(u, c)
    t.committee = c
    t.title = form('title')
    if not t.title:
        return 'タスク名を入力してください。'
    t.detail = request.forms.getunicode('detail') or ''
    t.assignee = staff_by_id(form_int('assignee_id'))
    if t.assignee and not t.assignee.can_view(c):
        return 'この委員会を閲覧できる担当者を選択してください。'
    t.assignee_note = form('assignee_note')
    t.due_date = parse_date(form('due_date'))
    t.priority = form('priority') if form('priority') in TASK_PRIORITIES else '中'
    st = form('status') or '未着手'
    _set_status(t, st if st in TASK_STATUSES else '未着手')
    t.progress_note = request.forms.getunicode('progress_note') or ''
    mid = form_int('meeting_id')
    t.meeting = Meeting.get_or_none((Meeting.id == mid) & (Meeting.committee == c)) if mid else None
    t.updated_at = now()
    return None


def _set_status(t, st):
    if st == '完了' and t.status != '完了':
        t.completed_at = now()
    elif st != '完了':
        t.completed_at = None
    t.status = st


@app.get('/tasks/new')
@login_required
def task_new():
    u = current_user()
    committees = editable_committees(u)
    if not committees:
        abort(403, 'タスクを登録できる委員会がありません。')
    cid = int(query('committee')) if query('committee').isdigit() else committees[0].id
    if cid not in {c.id for c in committees}:
        abort(403)
    t = Task(committee=cid, status='未着手', priority='中')
    mid = query('meeting')
    if mid.isdigit():
        t.meeting = Meeting.get_or_none((Meeting.id == int(mid)) & (Meeting.committee == cid))
    return render('tasks/form.html', active_page='tasks', t=t, committees=committees, staff_list=active_staff(),
                  statuses=TASK_STATUSES, priorities=TASK_PRIORITIES, is_new=True)


@app.post('/tasks/new')
@login_required
def task_create():
    u = current_user()
    t = Task(created_by=u)
    err = _task_from_form(t, u)
    if err:
        flash(err, 'danger')
        return render('tasks/form.html', active_page='tasks', t=t, committees=editable_committees(u),
                      staff_list=active_staff(), statuses=TASK_STATUSES, priorities=TASK_PRIORITIES, is_new=True)
    t.save()
    mailer.task_assigned(t)
    log('タスク登録', '%s：%s' % (t.committee.name, t.title))
    flash('タスクを登録しました。')
    go('/tasks/%d' % t.id)


@app.get('/tasks/<tid:int>')
@login_required
def task_detail(tid):
    u = current_user()
    t = get_or_404(Task, tid)
    require_view(u, t.committee)
    can_edit = u.can_edit(t.committee)
    can_update = can_edit or t.assignee_id == u.id
    return render('tasks/detail.html', active_page='tasks', t=t, can_edit=can_edit, can_update=can_update,
                  statuses=TASK_STATUSES)


@app.get('/tasks/<tid:int>/edit')
@login_required
def task_edit(tid):
    u = current_user()
    t = get_or_404(Task, tid)
    require_edit(u, t.committee)
    meetings = list(Meeting.select().where(Meeting.committee == t.committee).order_by(Meeting.date.desc()).limit(30))
    if t.meeting_id and all(m.id != t.meeting_id for m in meetings):
        meetings.append(t.meeting)
    return render('tasks/form.html', active_page='tasks', t=t, committees=editable_committees(u),
                  staff_list=active_staff(), statuses=TASK_STATUSES, priorities=TASK_PRIORITIES,
                  is_new=False, meetings=meetings)


@app.post('/tasks/<tid:int>/edit')
@login_required
def task_update(tid):
    u = current_user()
    t = get_or_404(Task, tid)
    require_edit(u, t.committee)
    old_assignee = t.assignee_id
    err = _task_from_form(t, u)
    if err:
        flash(err, 'danger')
        go('/tasks/%d/edit' % tid)
    t.save()
    if t.assignee_id and t.assignee_id != old_assignee:
        mailer.task_assigned(t)
    log('タスク更新', t.title)
    flash('タスクを更新しました。')
    go('/tasks/%d' % tid)


@app.post('/tasks/<tid:int>/status')
@login_required
def task_status(tid):
    """担当者本人もステータスと進捗メモを更新できる"""
    u = current_user()
    t = get_or_404(Task, tid)
    require_view(u, t.committee)
    if not (u.can_edit(t.committee) or t.assignee_id == u.id):
        abort(403, 'このタスクを更新できるのは担当者と委員会の編集権限者です。')
    st = form('status')
    if st in TASK_STATUSES:
        _set_status(t, st)
    note = request.forms.getunicode('progress_note')
    if note is not None:
        add = note.strip()
        if add and form('append') == '1':
            stamp = '%s %s' % (datetime.date.today().strftime('%Y/%m/%d'), u.name)
            t.progress_note = ('%s\n[%s] %s' % (t.progress_note, stamp, add)).strip()
        elif form('append') != '1':
            t.progress_note = note
    t.updated_at = now()
    t.save()
    log('タスク状態変更', '%s → %s' % (t.title, t.status))
    flash('「%s」を %s にしました。' % (t.title, t.status))
    back('/tasks/%d' % tid)


@app.post('/tasks/<tid:int>/delete')
@login_required
def task_delete(tid):
    u = current_user()
    t = get_or_404(Task, tid)
    require_edit(u, t.committee)
    title = t.title
    t.delete_instance()
    log('タスク削除', title)
    flash('タスク「%s」を削除しました。' % title)
    go('/tasks')
