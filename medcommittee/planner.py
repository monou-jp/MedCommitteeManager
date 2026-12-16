# -*- coding: utf-8 -*-
"""年間開催計画の日付生成と、開催回数の集計"""
import calendar
import datetime

from .models import (Meeting, Committee, fiscal_months, fiscal_range, fn)


def nth_weekday(year, month, nth, weekday):
    """nth: 1〜4 / -1(最終)。weekday: 0=月"""
    cal = calendar.Calendar()
    days = [d for d in cal.itermonthdates(year, month) if d.month == month and d.weekday() == weekday]
    if nth == -1:
        return days[-1]
    if 1 <= nth <= len(days):
        return days[nth - 1]
    return None


def generate_dates(fy, pattern, interval=1, nth=1, weekday=2, day=1, start_offset=0):
    """年度 fy の開催日リストを返す

    pattern: 'weekday'（第n◯曜日） / 'day'（毎月◯日）
    interval: 1=毎月, 2=隔月, 3=四半期, 6=半年, 12=年1回
    start_offset: 年度開始月から何か月目から始めるか（0=開始月）
    """
    res = []
    for i, (y, m) in enumerate(fiscal_months(fy)):
        if i < start_offset or (i - start_offset) % max(interval, 1) != 0:
            continue
        if pattern == 'day':
            last = calendar.monthrange(y, m)[1]
            d = datetime.date(y, m, min(max(day, 1), last))
        else:
            d = nth_weekday(y, m, nth, weekday)
        if d:
            res.append(d)
    return res


def next_seq(committee, fy):
    """年度内の次の回数（第◯回）"""
    s, e = fiscal_range(fy)
    mx = (Meeting.select(fn.MAX(Meeting.seq))
          .where((Meeting.committee == committee) & (Meeting.date >= s) & (Meeting.date <= e))
          .scalar())
    return (mx or 0) + 1


def renumber(committee, fy):
    """年度内の会議を日付順に第1回〜で振り直す（中止は除外）"""
    s, e = fiscal_range(fy)
    q = (Meeting.select().where((Meeting.committee == committee) & (Meeting.date >= s) &
                                (Meeting.date <= e))
         .order_by(Meeting.date, Meeting.start_time, Meeting.id))
    n = 0
    for m in q:
        if m.status == '中止':
            if m.seq is not None:
                m.seq = None
                m.save()
            continue
        n += 1
        if m.seq != n:
            m.seq = n
            m.save()


def compliance(fy, committees=None, today=None):
    """委員会ごとの年度内開催状況（開催済・予定・必要回数・判定）"""
    today = today or datetime.date.today()
    s, e = fiscal_range(fy)
    if committees is None:
        committees = Committee.select().where(Committee.is_active == True).order_by(Committee.sort_order, Committee.id)  # noqa
    months = fiscal_months(fy)
    rows = []
    for c in committees:
        ms = list(Meeting.select().where((Meeting.committee == c) & (Meeting.date >= s) & (Meeting.date <= e))
                  .order_by(Meeting.date))
        held = [m for m in ms if m.status == '開催済']
        planned = [m for m in ms if m.status in ('予定', '延期')]
        cells = []
        for (y, mo) in months:
            mm = [m for m in ms if m.date.year == y and m.date.month == mo]
            cells.append(mm)
        req = c.required_per_year or 0
        # 経過割合から見た達成見込み
        if req:
            if today > e:
                elapsed = 1.0
            elif today < s:
                elapsed = 0.0
            else:
                elapsed = ((today - s).days + 1) / float((e - s).days + 1)
            expected_now = int(req * elapsed)
            projected = len(held) + len([m for m in planned if m.date >= today])
            if len(held) >= req:
                state = 'ok'
            elif projected < req:
                state = 'ng'        # 予定を入れても不足
            elif len(held) < expected_now - 1:
                state = 'warn'      # ペースが遅れている
            else:
                state = 'track'
        else:
            expected_now = 0
            projected = len(held) + len(planned)
            state = 'none'
        rows.append({'committee': c, 'held': len(held), 'planned': len(planned),
                     'required': req, 'cells': cells, 'state': state,
                     'projected': projected, 'expected_now': expected_now})
    return rows
