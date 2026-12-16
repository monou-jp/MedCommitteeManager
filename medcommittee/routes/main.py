# -*- coding: utf-8 -*-
"""ログイン・ダッシュボード・カレンダー・検索・個人設定・iCal"""
import calendar as pycal
import datetime

from urllib.parse import urljoin

from bottle import request, response, abort

from ..app import app
from ..config import config
from .. import auth, ical, planner
from ..models import (Staff, Committee, Meeting, Minutes, Task, ActivityLog, CommitteeMember,
                      fiscal_year_of, APPROVER_MEMBER_ROLES, now)
from ..web import (render, url, go, flash, log, login_required, login_user, logout_user,
                   form, query, check_csrf, current_user, client_ip, parse_date, demo_block)
from .common import visible_committees, visible_committee_ids, meeting_query_for

DEMO_ACCOUNTS = [
    ('admin', 'demo-admin1', 'システム管理者', '全機能・設定'),
    ('jimu', 'demo-jimu1', '委員会事務局（医療安全管理室）', '全委員会の編集'),
    ('chair', 'demo-chair1', '医療安全委員会 委員長（副院長）', '議事録の承認'),
    ('nurse', 'demo-nurse1', '一般職員（看護部）', '閲覧・自分のタスク'),
]


# ------------------------------------------------------------------ 認証
@app.get('/login')
def login_page():
    if current_user():
        go('/')
    return render('login.html', demo_accounts=DEMO_ACCOUNTS if config.demo_mode else None,
                  next=query('next'))


@app.post('/login')
def login_do():
    check_csrf()
    username = form('username')
    password = request.forms.getunicode('password') or ''
    nxt = form('next')
    staff, err = auth.authenticate(username, password)
    if staff is None:
        from ..models import ActivityLog as AL
        AL.create(staff=None, staff_name=username[:50], action='ログイン失敗', detail='', ip=client_ip()[:64])
        return render('login.html', error=err, username=username, next=nxt,
                      demo_accounts=DEMO_ACCOUNTS if config.demo_mode else None)
    login_user(staff)
    ActivityLog.create(staff=staff, staff_name=staff.name, action='ログイン', ip=client_ip()[:64])
    # オープンリダイレクト防止：自サイト内パスのみ
    if nxt and nxt.startswith('/') and not nxt.startswith('//') and '\\' not in nxt and nxt.isprintable():
        from bottle import redirect
        redirect(nxt)
    go('/')


@app.post('/logout')
def logout():
    check_csrf()
    logout_user()
    go('/login')


@app.get('/logout')
def logout_get():
    go('/')


# ------------------------------------------------------------------ ダッシュボード
@app.get('/')
@login_required
def dashboard():
    u = current_user()
    today = datetime.date.today()
    committees = visible_committees(u)
    cids = [c.id for c in committees]
    mine = u.member_committee_ids()

    upcoming = list(Meeting.select(Meeting, Committee).join(Committee)
                    .where(Meeting.committee.in_(cids) & (Meeting.date >= today) &
                           (Meeting.status.in_(['予定', '延期'])))
                    .order_by(Meeting.date, Meeting.start_time).limit(8))
    assigned = Task.select(Task, Committee).join(Committee).where(
        Task.committee.in_(visible_committee_ids(u)) & (Task.assignee == u) & (Task.status != '完了'))
    my_tasks = list(assigned.order_by(Task.due_date.is_null(), Task.due_date, Task.id).limit(10))
    my_task_count = assigned.count()
    my_overdue = assigned.where(Task.due_date < today).count()

    # 議事録が未完了（開催済なのに未作成・下書き・差戻し）で自分が編集できるもの
    editable_ids = [c.id for c in committees if u.can_edit(c)]
    minutes_todo = []
    if editable_ids:
        held = (Meeting.select(Meeting, Committee).join(Committee)
                .where(Meeting.committee.in_(editable_ids) & (Meeting.status == '開催済'))
                .order_by(Meeting.date.desc()).limit(60))
        for m in held:
            mn = m.minutes
            if mn is None or mn.status in ('draft', 'returned'):
                minutes_todo.append(m)
        minutes_todo = minutes_todo[:6]

    # 承認待ち
    q = Minutes.select(Minutes, Meeting).join(Meeting).where(Minutes.status == 'pending')
    approve_ids = [c.id for c in committees if u.can_approve(c)]
    approvals = list(q.where(Meeting.committee.in_(approve_ids))) if approve_ids else []

    # 開催回数アラート
    fy = fiscal_year_of(today)
    comp = planner.compliance(fy, [c for c in committees if c.required_per_year])
    alerts = [r for r in comp if r['state'] in ('ng', 'warn')]

    month_end = today + datetime.timedelta(days=30)
    count_30 = (Meeting.select().where(Meeting.committee.in_(cids) & (Meeting.date >= today) &
                                      (Meeting.date <= month_end) & (Meeting.status == '予定')).count())

    logs = []
    if u.is_admin:
        logs = list(ActivityLog.select().where(ActivityLog.action != 'ログイン')
                    .order_by(ActivityLog.created_at.desc()).limit(8))

    # 任期満了間近
    expiring = []
    if u.is_manager:
        lim = today + datetime.timedelta(days=60)
        expiring = list(CommitteeMember.select(CommitteeMember, Committee, Staff)
                        .join(Committee).switch(CommitteeMember).join(Staff)
                        .where((CommitteeMember.term_end >= today) & (CommitteeMember.term_end <= lim))
                        .order_by(CommitteeMember.term_end).limit(8))

    return render('dashboard.html', active_page='dashboard', upcoming=upcoming, my_tasks=my_tasks,
                  my_overdue=my_overdue, my_task_count=my_task_count, minutes_todo=minutes_todo, approvals=approvals,
                  alerts=alerts, fy=fy, count_30=count_30, logs=logs, mine=mine,
                  expiring=expiring, committee_count=len(committees))


# ------------------------------------------------------------------ 承認待ち一覧
@app.get('/approvals')
@login_required
def approvals():
    u = current_user()
    committees = visible_committees(u, include_inactive=True)
    approve_ids = [c.id for c in committees if u.can_approve(c)]
    edit_ids = [c.id for c in committees if u.can_edit(c)]
    pending = []
    if approve_ids:
        pending = list(Minutes.select(Minutes, Meeting).join(Meeting)
                       .where((Minutes.status == 'pending') & Meeting.committee.in_(approve_ids))
                       .order_by(Minutes.submitted_at))
    returned = []
    if edit_ids:
        returned = list(Minutes.select(Minutes, Meeting).join(Meeting)
                        .where((Minutes.status.in_(['returned', 'draft'])) & Meeting.committee.in_(edit_ids))
                        .order_by(Meeting.date.desc()).limit(50))
    recent = list(Minutes.select(Minutes, Meeting).join(Meeting)
                  .where((Minutes.status == 'approved') &
                         Meeting.committee.in_([c.id for c in committees]))
                  .order_by(Minutes.approved_at.desc()).limit(15))
    return render('approvals.html', active_page='approvals', pending=pending, returned=returned,
                  recent=recent, can_approve_any=bool(approve_ids))


# ------------------------------------------------------------------ カレンダー
@app.get('/calendar')
@login_required
def calendar_view():
    u = current_user()
    ym = query('ym')
    today = datetime.date.today()
    try:
        y, m = [int(x) for x in ym.split('-')]
        if not 2 <= y <= 9998:
            raise ValueError
        first = datetime.date(y, m, 1)
    except (ValueError, AttributeError):
        first = today.replace(day=1)
    only_mine = query('mine') == '1'
    cal = pycal.Calendar(firstweekday=6)  # 日曜始まり
    weeks = cal.monthdatescalendar(first.year, first.month)
    start, end = weeks[0][0], weeks[-1][-1]
    cids = visible_committee_ids(u)
    if only_mine:
        cids = [c for c in cids if c in u.member_committee_ids()]
    meetings = list(Meeting.select(Meeting, Committee).join(Committee)
                    .where(Meeting.committee.in_(cids) & (Meeting.date >= start) & (Meeting.date <= end))
                    .order_by(Meeting.start_time))
    tq = Task.select(Task, Committee).join(Committee).where(
        Task.committee.in_(cids) & (Task.due_date >= start) & (Task.due_date <= end) & (Task.status != '完了'))
    if only_mine:
        tq = tq.where(Task.assignee == u)
    tasks = list(tq)
    by_day = {}
    for mt in meetings:
        by_day.setdefault(mt.date, {'meetings': [], 'tasks': []})['meetings'].append(mt)
    for t in tasks:
        by_day.setdefault(t.due_date, {'meetings': [], 'tasks': []})['tasks'].append(t)
    prev_m = (first - datetime.timedelta(days=1)).replace(day=1)
    next_m = (first + datetime.timedelta(days=32)).replace(day=1)
    return render('calendar.html', active_page='calendar', weeks=weeks, first=first, by_day=by_day,
                  prev_m=prev_m, next_m=next_m, only_mine=only_mine,
                  can_create=any(u.can_edit(c) for c in visible_committees(u)))


# ------------------------------------------------------------------ 検索
@app.get('/search')
@login_required
def search():
    u = current_user()
    q = query('q')
    results = {'committees': [], 'meetings': [], 'minutes': [], 'tasks': []}
    if q:
        cids = visible_committee_ids(u)
        terms = [t for t in q.replace('　', ' ').split(' ') if t]
        cq = Committee.select().where(Committee.id.in_(cids))
        mq = Meeting.select(Meeting, Committee).join(Committee).where(Meeting.committee.in_(cids))
        nq = Minutes.select(Minutes, Meeting).join(Meeting).where(Meeting.committee.in_(cids))
        tq = Task.select(Task, Committee).join(Committee).where(Task.committee.in_(cids))
        editors = [c.id for c in visible_committees(u, True) if u.can_edit(c) or u.can_approve(c)]
        nq = nq.where((Minutes.status == 'approved') | Meeting.committee.in_(editors))
        if len(terms) > 20:
            abort(400, '検索語は20個までです。')
        for t in terms:
            cq = cq.where(Committee.name.contains(t) | Committee.description.contains(t) |
                          Committee.legal_basis.contains(t))
            mq = mq.where(Meeting.title.contains(t) | Meeting.agenda.contains(t) |
                          Meeting.location.contains(t) | Meeting.notes.contains(t) | Committee.name.contains(t))
            nq = nq.where(Minutes.body.contains(t))
            tq = tq.where(Task.title.contains(t) | Task.detail.contains(t) | Task.progress_note.contains(t))
        results['committees'] = list(cq.limit(30))
        results['meetings'] = list(mq.order_by(Meeting.date.desc()).limit(50))
        results['minutes'] = list(nq.order_by(Meeting.date.desc()).limit(50))
        results['tasks'] = list(tq.order_by(Task.created_at.desc()).limit(50))
        for mn in results['minutes']:
            mn.snippet = _snippet(mn.body, terms[0])
    total = sum(len(v) for v in results.values())
    return render('search.html', q=q, results=results, total=total)


def _snippet(text, term, width=60):
    text = (text or '').replace('\n', ' ')
    i = text.find(term)
    if i < 0:
        return text[:width * 2]
    s = max(0, i - width)
    return ('…' if s else '') + text[s:i + len(term) + width] + ('…' if i + len(term) + width < len(text) else '')


# ------------------------------------------------------------------ 個人設定
@app.get('/profile')
@login_required
def profile():
    u = current_user()
    feed_url = ''
    if u.ical_token:
        feed_url = urljoin(request.url, url('/ical/%s.ics' % u.ical_token))
    return render('profile.html', active_page='profile', feed_url=feed_url)


@app.post('/profile')
@login_required
def profile_save():
    u = current_user()
    u.email = form('email')
    u.notify_mail = bool(form('notify_mail'))
    u.updated_at = now()
    u.save(only=[Staff.email, Staff.notify_mail, Staff.updated_at])
    log('個人設定更新', u.name)
    flash('個人設定を保存しました。')
    go('/profile')


@app.post('/profile/password')
@login_required
def profile_password():
    u = current_user()
    if config.demo_mode and u.username in [a[0] for a in DEMO_ACCOUNTS]:
        demo_block('デモ用アカウントのパスワードは変更できません。')
    cur = request.forms.getunicode('current_password') or ''
    new = request.forms.getunicode('new_password') or ''
    new2 = request.forms.getunicode('new_password2') or ''
    if not auth.verify_password(cur, u.password_hash):
        flash('現在のパスワードが正しくありません。', 'danger')
        go('/profile')
    if new != new2:
        flash('新しいパスワードが一致しません。', 'danger')
        go('/profile')
    err = auth.validate_password_strength(new)
    if err:
        flash(err, 'danger')
        go('/profile')
    u.password_hash = auth.hash_password(new)
    from ..models import Session, db
    with db.atomic():
        u.ical_token = None
        u.save(only=[Staff.password_hash, Staff.ical_token])
        Session.delete().where(Session.staff == u).execute()
        login_user(u)
    log('パスワード変更', u.name)
    flash('パスワードを変更しました。')
    go('/profile')


@app.post('/profile/ical')
@login_required
def profile_ical():
    u = current_user()
    import secrets
    u.ical_token = secrets.token_urlsafe(24)
    u.save(only=[Staff.ical_token])
    log('カレンダー購読URL発行', u.name)
    flash('カレンダー購読用URLを発行しました（以前のURLは無効になりました）。')
    go('/profile')


# ------------------------------------------------------------------ iCal
@app.post('/profile/ical/revoke')
@login_required
def revoke_ical():
    u = current_user()
    u.ical_token = None
    u.save(only=[Staff.ical_token])
    log('カレンダー購読URL無効化', u.name)
    flash('購読URLを無効にしました。')
    go('/profile')


@app.get('/ical/<token>.ics')
def ical_feed(token):
    u = Staff.get_or_none((Staff.ical_token == token) & (Staff.is_active == True))  # noqa: E712
    if not token or u is None or not u.can_login:
        abort(404)
    today = datetime.date.today()
    cids = list(u.member_committee_ids())
    meetings = list(Meeting.select(Meeting, Committee).join(Committee)
                    .where(Meeting.committee.in_(cids) &
                           (Meeting.date >= today - datetime.timedelta(days=180))))
    tasks = list(Task.select(Task, Committee).join(Committee)
                 .where(Task.committee.in_(visible_committee_ids(u)) & (Task.assignee == u) & (Task.status != '完了')))
    host = request.urlparts.netloc or 'medcommittee'
    base = request.urlparts.scheme + '://' + request.urlparts.netloc
    body = ical.build(meetings, tasks, name='委員会（%s）' % u.name, host=host,
                      link=lambda p: urljoin(base, url(p)))
    response.content_type = 'text/calendar; charset=utf-8'
    response.set_header('Cache-Control', 'private, no-store')
    return body


@app.get('/meetings/<mid:int>.ics')
@login_required
def meeting_ics(mid):
    from ..web import get_or_404
    from .common import require_view
    m = get_or_404(Meeting, mid)
    require_view(current_user(), m.committee)
    base = request.urlparts.scheme + '://' + request.urlparts.netloc
    body = ical.build([m], name=m.committee.name, host=request.urlparts.netloc or 'medcommittee',
                      link=lambda p: urljoin(base, url(p)))
    response.content_type = 'text/calendar; charset=utf-8'
    response.set_header('Content-Disposition', 'attachment; filename="meeting-%d.ics"' % m.id)
    return body
