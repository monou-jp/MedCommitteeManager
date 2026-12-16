# -*- coding: utf-8 -*-
"""iCalendar (.ics) 生成 — Outlook / Google カレンダー / iPhone で購読可能"""
import datetime

VTIMEZONE = """BEGIN:VTIMEZONE
TZID:Asia/Tokyo
BEGIN:STANDARD
DTSTART:19700101T000000
TZOFFSETFROM:+0900
TZOFFSETTO:+0900
TZNAME:JST
END:STANDARD
END:VTIMEZONE"""


def _esc(s):
    return (s or '').replace('\\', '\\\\').replace(';', '\\;').replace(',', '\\,') \
        .replace('\r\n', '\\n').replace('\r', '\\n').replace('\n', '\\n')


def _fold(line):
    # 75 オクテットで折り返し
    b = line.encode('utf-8')
    if len(b) <= 75:
        return line
    out, cur = [], b''
    for ch in line:
        cb = ch.encode('utf-8')
        if len(cur) + len(cb) > (75 if not out else 74):
            out.append(cur.decode('utf-8'))
            cur = b''
        cur += cb
    out.append(cur.decode('utf-8'))
    return '\r\n '.join(out)


def build(meetings, tasks=(), name='委員会', host='medcommittee', link=None):
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//MedCommittee Manager//JA',
             'CALSCALE:GREGORIAN', 'METHOD:PUBLISH', 'X-WR-CALNAME:' + _esc(name),
             'X-WR-TIMEZONE:Asia/Tokyo']
    lines += VTIMEZONE.split('\n')
    for m in meetings:
        lines.append('BEGIN:VEVENT')
        lines.append('UID:meeting-%d@%s' % (m.id, host))
        lines.append('DTSTAMP:' + stamp)
        if m.start_time:
            st = datetime.datetime.combine(m.date, m.start_time)
            if m.end_time:
                et = datetime.datetime.combine(m.date, m.end_time)
            else:
                et = st + datetime.timedelta(minutes=m.committee.default_duration or 60)
            lines.append('DTSTART;TZID=Asia/Tokyo:' + st.strftime('%Y%m%dT%H%M%S'))
            lines.append('DTEND;TZID=Asia/Tokyo:' + et.strftime('%Y%m%dT%H%M%S'))
        else:
            lines.append('DTSTART;VALUE=DATE:' + m.date.strftime('%Y%m%d'))
            lines.append('DTEND;VALUE=DATE:' + (m.date + datetime.timedelta(days=1)).strftime('%Y%m%d'))
        summary = m.display_title
        if m.status == '中止':
            summary = '【中止】' + summary
            lines.append('STATUS:CANCELLED')
        lines.append('SUMMARY:' + _esc(summary))
        if m.location:
            lines.append('LOCATION:' + _esc(m.location))
        desc = m.agenda or ''
        if link:
            desc = (desc + '\n\n' if desc else '') + link('/meetings/%d' % m.id)
        if desc:
            lines.append('DESCRIPTION:' + _esc(desc))
        lines.append('END:VEVENT')
    for t in tasks:
        if not t.due_date:
            continue
        lines.append('BEGIN:VEVENT')
        lines.append('UID:task-%d@%s' % (t.id, host))
        lines.append('DTSTAMP:' + stamp)
        lines.append('DTSTART;VALUE=DATE:' + t.due_date.strftime('%Y%m%d'))
        lines.append('DTEND;VALUE=DATE:' + (t.due_date + datetime.timedelta(days=1)).strftime('%Y%m%d'))
        lines.append('SUMMARY:' + _esc('［期限］' + t.title))
        lines.append('DESCRIPTION:' + _esc('%s\n%s' % (t.committee.name, t.detail or '')))
        lines.append('END:VEVENT')
    lines.append('END:VCALENDAR')
    return '\r\n'.join(_fold(l) for l in lines) + '\r\n'
