# -*- coding: utf-8 -*-
"""開催実績（年度×月マトリクス）・出席率・タスク集計"""
import datetime

from ..app import app
from .. import planner
from ..models import (Committee, CommitteeMember, Meeting, Attendance, Task, Staff, Minutes,
                      ATTENDED_STATUSES, fiscal_year_of, fiscal_range, fiscal_months)
from ..web import render, login_required, query, current_user, get_or_404, csv_response, f_date
from .common import visible_committees, require_view


def _fy():
    try:
        return int(query('fy'))
    except ValueError:
        return fiscal_year_of()


@app.get('/reports')
@login_required
def report_meetings():
    u = current_user()
    fy = _fy()
    committees = visible_committees(u, include_inactive=False)
    rows = planner.compliance(fy, committees)
    s, e = fiscal_range(fy)
    today = datetime.date.today()
    # タスク集計
    task_stats = []
    for c in committees:
        tq = Task.select().where(Task.committee == c)
        total = tq.count()
        if not total:
            continue
        done = tq.where(Task.status == '完了').count()
        overdue = Task.select().where((Task.committee == c) & (Task.status != '完了') & (Task.due_date < today)).count()
        task_stats.append({'committee': c, 'total': total, 'done': done, 'overdue': overdue,
                           'rate': done * 100.0 / total})
    # 議事録の整備状況
    held_ids = [m.id for m in Meeting.select(Meeting.id).where((Meeting.date >= s) & (Meeting.date <= e) &
                                                               (Meeting.status == '開催済') &
                                                               Meeting.committee.in_([c.id for c in committees]))]
    approved = Minutes.select().where(Minutes.meeting.in_(held_ids) & (Minutes.status == 'approved')).count() if held_ids else 0
    return render('reports/meetings.html', active_page='reports', fy=fy, rows=rows,
                  months=fiscal_months(fy), fy_start=s, fy_end=e, task_stats=task_stats,
                  held_total=len(held_ids), approved_total=approved,
                  fys=list(range(fiscal_year_of() + 1, fiscal_year_of() - 5, -1)))


@app.get('/reports/meetings.csv')
@login_required
def report_meetings_csv():
    u = current_user()
    fy = _fy()
    rows = planner.compliance(fy, visible_committees(u))
    months = fiscal_months(fy)
    header = ['委員会', '区分', '必要回数', '開催済', '予定'] + ['%d月' % m for (_, m) in months]
    out = []
    for r in rows:
        cells = []
        for ms in r['cells']:
            marks = []
            for m in ms:
                marks.append({'開催済': '●', '予定': '○', '延期': '△', '中止': '×'}.get(m.status, '') + str(m.date.day))
            cells.append(' '.join(marks))
        out.append([r['committee'].name, r['committee'].category, r['required'] or '', r['held'], r['planned']] + cells)
    return csv_response('開催実績_%d年度.csv' % fy, header, out)


def _attendance_matrix(c, fy):
    s, e = fiscal_range(fy)
    meetings = list(Meeting.select().where((Meeting.committee == c) & (Meeting.date >= s) & (Meeting.date <= e) &
                                           (Meeting.status == '開催済')).order_by(Meeting.date))
    att = {}
    for a in Attendance.select().where(Attendance.meeting.in_([m.id for m in meetings])) if meetings else []:
        if a.staff_id:
            att[(a.staff_id, a.meeting_id)] = a
    # 年度中に在任していた委員
    members = list(CommitteeMember.select(CommitteeMember, Staff).join(Staff)
               .where((CommitteeMember.committee == c) &
                      ((CommitteeMember.term_start.is_null()) | (CommitteeMember.term_start <= e)) &
                      ((CommitteeMember.term_end.is_null()) | (CommitteeMember.term_end >= s)))
               .order_by(CommitteeMember.role_order_sql(), Staff.kana))
    seen, rows = set(), []
    for cm in members:
        if cm.staff_id in seen:
            continue
        seen.add(cm.staff_id)
        cells, n_target, n_att = [], 0, 0
        for m in meetings:
            a = att.get((cm.staff_id, m.id))
            in_term = cm.is_current(m.date) or any(
                x.is_current(m.date) for x in members if x.staff_id == cm.staff_id)
            if in_term:
                n_target += 1
                if a and a.status in ATTENDED_STATUSES:
                    n_att += 1
            cells.append({'a': a, 'in_term': in_term})
        rows.append({'cm': cm, 'cells': cells, 'target': n_target, 'attended': n_att,
                     'rate': (n_att * 100.0 / n_target) if n_target else None})
    return meetings, rows


@app.get('/reports/attendance')
@login_required
def report_attendance():
    u = current_user()
    fy = _fy()
    committees = visible_committees(u)
    cid = query('committee')
    fys = list(range(fiscal_year_of() + 1, fiscal_year_of() - 5, -1))
    if cid.isdigit():
        c = get_or_404(Committee, cid)
        require_view(u, c)
        meetings, rows = _attendance_matrix(c, fy)
        return render('reports/attendance_committee.html', active_page='attendance_report', fy=fy, c=c,
                      meetings=meetings, rows=rows, committees=committees, fys=fys)
    summary = []
    for c in committees:
        meetings, rows = _attendance_matrix(c, fy)
        target = sum(r['target'] for r in rows)
        attended = sum(r['attended'] for r in rows)
        low = [r for r in rows if r['rate'] is not None and r['rate'] < 50 and r['target'] >= 2]
        summary.append({'committee': c, 'meetings': len(meetings), 'members': len(rows),
                        'rate': (attended * 100.0 / target) if target else None, 'low': low})
    return render('reports/attendance.html', active_page='attendance_report', fy=fy, summary=summary,
                  committees=committees, fys=fys)


@app.get('/reports/attendance.csv')
@login_required
def report_attendance_csv():
    u = current_user()
    fy = _fy()
    cid = query('committee')
    c = get_or_404(Committee, cid)
    require_view(u, c)
    meetings, rows = _attendance_matrix(c, fy)
    header = ['氏名', '部署', '役割', '対象回数', '出席回数', '出席率(%)'] + [
        '第%s回 %s' % (m.seq or '', m.date.strftime('%m/%d')) for m in meetings]
    out = []
    for r in rows:
        line = [r['cm'].staff.name, r['cm'].staff.dept_name, r['cm'].role, r['target'], r['attended'],
                '%.0f' % r['rate'] if r['rate'] is not None else '']
        for cell in r['cells']:
            if not cell['in_term']:
                line.append('－')
            elif cell['a']:
                line.append(cell['a'].status)
            else:
                line.append('未記録')
        out.append(line)
    return csv_response('出席状況_%s_%d年度.csv' % (c.name, fy), header, out)
