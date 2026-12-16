# -*- coding: utf-8 -*-
"""委員会・委員（任期）・年間開催計画"""
import datetime

from bottle import request, abort

from ..app import app
from .. import planner
from ..models import (Committee, CommitteeMember, Meeting, Task, Staff, MEMBER_ROLES,
                      COMMITTEE_CATEGORIES, fiscal_year_of, fiscal_range, now, db)
from ..web import (render, go, flash, log, login_required, form, form_int, query, current_user,
                   get_or_404, parse_date, parse_time, f_date)
from .common import (visible_committees, require_view, require_edit, active_staff)

COLORS = ['#1d6b74', '#2b5f9e', '#7a4fa3', '#b4483c', '#c27c0e', '#3c7a3e', '#5b6770', '#a63d6f']


@app.get('/committees')
@login_required
def committee_list():
    u = current_user()
    show = query('show', 'active')
    cat = query('category')
    committees = visible_committees(u, include_inactive=(show == 'all'))
    if cat:
        committees = [c for c in committees if c.category == cat]
    fy = fiscal_year_of()
    comp = {r['committee'].id: r for r in planner.compliance(fy, committees)}
    today = datetime.date.today()
    info = {}
    for c in committees:
        nxt = (Meeting.select().where((Meeting.committee == c) & (Meeting.date >= today) &
                                      (Meeting.status == '予定')).order_by(Meeting.date).first())
        info[c.id] = {
            'members': c.current_members().count(),
            'chair': c.chair(),
            'next': nxt,
            'open_tasks': Task.select().where((Task.committee == c) & (Task.status != '完了')).count(),
        }
    return render('committees/list.html', active_page='committees', committees=committees,
                  comp=comp, info=info, fy=fy, show=show, category=cat,
                  categories=COMMITTEE_CATEGORIES, mine=u.member_committee_ids())


def _committee_form_save(c):
    c.name = form('name')
    c.category = form('category') or '院内規程'
    c.description = form('description')
    c.legal_basis = form('legal_basis')
    c.required_per_year = max(0, form_int('required_per_year', 0) or 0)
    c.default_location = form('default_location')
    c.default_start_time = parse_time(form('default_start_time'))
    c.default_duration = max(0, form_int('default_duration', 60) or 60)
    import re
    color = form('color')
    c.color = color if re.fullmatch('#[0-9a-fA-F]{6}', color) else COLORS[0]
    if current_user().is_manager:
        c.is_confidential = bool(form('is_confidential'))
    c.is_active = bool(form('is_active'))
    c.sort_order = form_int('sort_order', 0) or 0
    c.minutes_template = request.forms.getunicode('minutes_template') or ''
    return c


@app.get('/committees/new')
@login_required(role='manager')
def committee_new():
    c = Committee(color=COLORS[Committee.select().count() % len(COLORS)], is_active=True)
    return render('committees/form.html', active_page='committees', c=c, categories=COMMITTEE_CATEGORIES,
                  colors=COLORS)


@app.post('/committees/new')
@login_required(role='manager')
def committee_create():
    c = _committee_form_save(Committee())
    if not c.name:
        flash('委員会名を入力してください。', 'danger')
        return render('committees/form.html', active_page='committees', c=c,
                      categories=COMMITTEE_CATEGORIES, colors=COLORS)
    c.save()
    log('委員会登録', c.name)
    flash('委員会「%s」を登録しました。続けて委員を登録してください。' % c.name)
    go('/committees/%d/members' % c.id)


@app.get('/committees/<cid:int>')
@login_required
def committee_detail(cid):
    u = current_user()
    c = get_or_404(Committee, cid)
    require_view(u, c)
    today = datetime.date.today()
    fy = int(query('fy') or fiscal_year_of(today))
    s, e = fiscal_range(fy)
    meetings = list(Meeting.select().where((Meeting.committee == c) & (Meeting.date >= s) & (Meeting.date <= e))
                    .order_by(Meeting.date, Meeting.start_time))
    comp = planner.compliance(fy, [c])[0]
    tasks = list(Task.select().where((Task.committee == c) & (Task.status != '完了'))
                 .order_by(Task.due_date.is_null(), Task.due_date))
    members = list(c.current_members())
    return render('committees/detail.html', active_page='committees', c=c, meetings=meetings,
                  comp=comp, fy=fy, tasks=tasks, members=members, can_edit=u.can_edit(c),
                  tab='overview')


@app.get('/committees/<cid:int>/edit')
@login_required
def committee_edit(cid):
    u = current_user()
    c = get_or_404(Committee, cid)
    require_edit(u, c)
    return render('committees/form.html', active_page='committees', c=c, categories=COMMITTEE_CATEGORIES,
                  colors=COLORS)


@app.post('/committees/<cid:int>/edit')
@login_required
def committee_update(cid):
    u = current_user()
    c = get_or_404(Committee, cid)
    require_edit(u, c)
    _committee_form_save(c)
    if not c.name:
        flash('委員会名を入力してください。', 'danger')
        go('/committees/%d/edit' % cid)
    c.save()
    log('委員会更新', c.name)
    flash('委員会情報を更新しました。')
    go('/committees/%d' % cid)


@app.post('/committees/<cid:int>/delete')
@login_required(role='admin')
def committee_delete(cid):
    c = get_or_404(Committee, cid)
    name = c.name
    n = Meeting.select().where(Meeting.committee == c).count()
    if n and form('confirm_name') != name:
        flash('会議記録が %d 件あります。削除する場合は確認欄に委員会名を正確に入力してください。'
              '通常は「廃止（無効）」に変更することをおすすめします。' % n, 'warning')
        go('/committees/%d/edit' % cid)
    for m in Meeting.select().where(Meeting.committee == c):
        for d in m.documents:
            _remove_file(d.path)
    c.delete_instance(recursive=True)
    log('委員会削除', name)
    flash('委員会「%s」を削除しました。' % name)
    go('/committees')


def _remove_file(path):
    import os
    try:
        os.remove(path)
    except OSError:
        pass


# ------------------------------------------------------------------ 委員（任期）
@app.get('/committees/<cid:int>/members')
@login_required
def committee_members(cid):
    u = current_user()
    c = get_or_404(Committee, cid)
    require_view(u, c)
    show = query('show', 'current')
    today = datetime.date.today()
    q = (CommitteeMember.select(CommitteeMember, Staff).join(Staff)
         .where(CommitteeMember.committee == c)
         .order_by(CommitteeMember.role_order_sql(), Staff.kana, CommitteeMember.term_start.desc()))
    rows = list(q)
    if show == 'current':
        rows = [r for r in rows if r.is_current(today) or (r.term_start and r.term_start > today)]
    member_ids = set(r.staff_id for r in rows if r.is_current(today))
    return render('committees/members.html', active_page='committees', c=c, rows=rows, show=show,
                  staff_list=active_staff(), roles=MEMBER_ROLES, can_edit=u.is_manager,
                  member_ids=member_ids, tab='members')


@app.post('/committees/<cid:int>/members')
@login_required(role='manager')
def committee_member_add(cid):
    u = current_user()
    c = get_or_404(Committee, cid)
    require_edit(u, c)
    ids = request.forms.getall('staff_id')
    role = form('role') or '委員'
    if role not in MEMBER_ROLES:
        abort(400)
    ts, te = parse_date(form('term_start')), parse_date(form('term_end'))
    if ts and te and te < ts:
        flash('任期の終了日が開始日より前になっています。', 'danger')
        go('/committees/%d/members' % cid)
    added = []
    for sid in ids:
        s = Staff.get_or_none(Staff.id == sid)
        if not s:
            continue
        CommitteeMember.create(committee=c, staff=s, role=role, term_start=ts, term_end=te,
                               note=form('note'))
        added.append(s.name)
    if added:
        log('委員追加', '%s：%s（%s）' % (c.name, '、'.join(added), role))
        flash('%d 名を%sとして登録しました。' % (len(added), role))
    else:
        flash('職員を選択してください。', 'warning')
    go('/committees/%d/members' % cid)


@app.post('/members/<mid:int>/edit')
@login_required(role='manager')
def committee_member_update(mid):
    u = current_user()
    m = get_or_404(CommitteeMember, mid)
    require_edit(u, m.committee)
    m.role = form('role') or m.role
    m.term_start = parse_date(form('term_start'))
    m.term_end = parse_date(form('term_end'))
    if m.role not in MEMBER_ROLES or (m.term_start and m.term_end and m.term_start > m.term_end):
        abort(400, '役割と任期を確認してください。')
    m.note = form('note')
    m.save()
    log('委員更新', '%s：%s' % (m.committee.name, m.staff.name))
    flash('%s さんの委員情報を更新しました。' % m.staff.name)
    go('/committees/%d/members' % m.committee_id)


@app.post('/members/<mid:int>/delete')
@login_required(role='manager')
def committee_member_delete(mid):
    u = current_user()
    m = get_or_404(CommitteeMember, mid)
    require_edit(u, m.committee)
    cid, name = m.committee_id, m.staff.name
    m.delete_instance()
    log('委員削除', '%s：%s' % (m.committee.name, name))
    flash('%s さんを委員名簿から削除しました（退任の場合は任期終了日の設定をおすすめします）。' % name)
    go('/committees/%d/members' % cid)


@app.post('/committees/<cid:int>/members/renew')
@login_required(role='manager')
def committee_member_renew(cid):
    """選択した委員を新任期で再任（旧レコードは任期満了として残す）"""
    u = current_user()
    c = get_or_404(Committee, cid)
    require_edit(u, c)
    ids = request.forms.getall('member_id')
    ts, te = parse_date(form('term_start')), parse_date(form('term_end'))
    if not ts or ts == datetime.date.min or (te and te < ts):
        flash('新しい任期の開始日と終了日を確認してください。', 'danger')
        go('/committees/%d/members' % cid)
    n = 0
    with db.atomic():
        for mid in dict.fromkeys(ids):
            m = CommitteeMember.get_or_none((CommitteeMember.id == mid) & (CommitteeMember.committee == c))
            if not m:
                continue
            if m.term_start and ts <= m.term_start:
                abort(400, '再任の開始日は旧任期の開始日より後にしてください。')
            if not m.term_end or m.term_end >= ts:
                m.term_end = ts - datetime.timedelta(days=1)
                m.save()
            CommitteeMember.create(committee=c, staff=m.staff, role=m.role, term_start=ts, term_end=te)
            n += 1
    log('委員再任', '%s：%d名' % (c.name, n))
    flash('%d 名を新しい任期（%s〜%s）で再任しました。' % (n, f_date(ts), f_date(te) or '定めなし'))
    go('/committees/%d/members' % cid)


# ------------------------------------------------------------------ 年間開催計画
@app.get('/committees/<cid:int>/plan')
@login_required
def committee_plan(cid):
    u = current_user()
    c = get_or_404(Committee, cid)
    require_edit(u, c)
    fy = int(query('fy') or fiscal_year_of() + (1 if datetime.date.today().month in (2, 3) else 0))
    p = {
        'pattern': query('pattern', 'weekday'),
        'interval': int(query('interval') or 1),
        'nth': int(query('nth') or 2),
        'weekday': int(query('weekday') or 2),
        'day': int(query('day') or 15),
        'start_offset': int(query('start_offset') or 0),
        'start_time': query('start_time') or (c.default_start_time.strftime('%H:%M') if c.default_start_time else '17:30'),
        'location': query('location') or c.default_location,
    }
    if not query('interval') and c.required_per_year:
        p['interval'] = max(1, 12 // c.required_per_year)
    preview = None
    s, e = fiscal_range(fy)
    existing = list(Meeting.select().where((Meeting.committee == c) & (Meeting.date >= s) & (Meeting.date <= e))
                    .order_by(Meeting.date))
    if query('preview'):
        dates = planner.generate_dates(fy, p['pattern'], p['interval'], p['nth'], p['weekday'], p['day'],
                                       p['start_offset'])
        ex_months = set((m.date.year, m.date.month) for m in existing)
        preview = [{'date': d, 'dup': (d.year, d.month) in ex_months} for d in dates]
    return render('committees/plan.html', active_page='committees', c=c, fy=fy, p=p, preview=preview,
                  existing=existing, fy_start=s, fy_end=e, tab='plan')


@app.post('/committees/<cid:int>/plan')
@login_required
def committee_plan_create(cid):
    u = current_user()
    c = get_or_404(Committee, cid)
    require_edit(u, c)
    fy = form_int('fy', fiscal_year_of())
    if not 1000 <= fy <= 9997:
        abort(400)
    st = parse_time(form('start_time'))
    loc = form('location')
    dates = [parse_date(form('date_%s' % i)) for i in request.forms.getall('pick')]
    start, end = fiscal_range(fy)
    if not dates or any(not d or not start <= d <= end for d in dates):
        abort(400, '開催日は対象年度内で指定してください。')
    dates = sorted(set(dates))
    created = 0
    with db.atomic():
        for d in dates:
            Meeting.create(committee=c, date=d, start_time=st, location=loc, status='予定',
                           created_by=u, agenda='')
            created += 1
        planner.renumber(c, fy)
    log('年間計画作成', '%s：%d年度 %d件' % (c.name, fy, created))
    flash('%d年度の会議を %d 件登録しました。第◯回は日付順に自動採番しています。' % (fy, created))
    go('/committees/%d' % cid, fy=fy)


@app.post('/committees/<cid:int>/renumber')
@login_required
def committee_renumber(cid):
    u = current_user()
    c = get_or_404(Committee, cid)
    require_edit(u, c)
    fy = form_int('fy', fiscal_year_of())
    if not 1000 <= fy <= 9997:
        abort(400)
    planner.renumber(c, fy)
    flash('%d年度の回数（第◯回）を日付順に振り直しました。' % fy)
    go('/committees/%d' % cid, fy=fy)
