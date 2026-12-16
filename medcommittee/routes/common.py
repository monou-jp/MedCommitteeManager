# -*- coding: utf-8 -*-
"""ルート間で共有する権限チェック・クエリ"""
from bottle import abort

from ..models import Committee, Staff, Meeting


def visible_committees(user, include_inactive=False):
    q = Committee.select().order_by(Committee.sort_order, Committee.id)
    if not include_inactive:
        q = q.where(Committee.is_active == True)  # noqa: E712
    if user.is_manager:
        return list(q)
    mine = user.member_committee_ids()
    return [c for c in q if (not c.is_confidential) or c.id in mine]


def visible_committee_ids(user, include_inactive=True):
    return [c.id for c in visible_committees(user, include_inactive)]


def editable_committees(user):
    return [c for c in visible_committees(user) if user.can_edit(c)]


def require_view(user, committee):
    if not user.can_view(committee):
        abort(403, 'この委員会は非公開です。委員として登録されている職員のみ閲覧できます。')


def require_edit(user, committee):
    require_view(user, committee)
    if not user.can_edit(committee):
        abort(403, 'この委員会を編集する権限がありません（委員長・副委員長・事務局、または委員会事務局権限が必要です）。')


def active_staff():
    return list(Staff.select().where(Staff.is_active == True).order_by(Staff.kana, Staff.name))  # noqa: E712


def staff_by_id(sid):
    if not sid:
        return None
    return Staff.get_or_none(Staff.id == sid)


def meeting_query_for(user):
    ids = visible_committee_ids(user)
    return Meeting.select(Meeting, Committee).join(Committee).where(Meeting.committee.in_(ids))
