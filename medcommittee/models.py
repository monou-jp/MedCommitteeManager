# -*- coding: utf-8 -*-
"""データベースモデル（Peewee / SQLite）"""
import datetime
import os
import secrets

from peewee import (
    SqliteDatabase, Model, CharField, TextField, IntegerField, BooleanField,
    DateField, TimeField, DateTimeField, ForeignKeyField, fn,
)

from .config import config

db = SqliteDatabase(None)

SCHEMA_VERSION = 1

# ---- 選択肢（画面・CSV で共通利用） ----
ROLES = [('admin', 'システム管理者'), ('manager', '委員会事務局'), ('user', '一般職員')]
ROLE_LABELS = dict(ROLES)

MEMBER_ROLES = ['委員長', '副委員長', '委員', '事務局', 'オブザーバー']
EDITOR_MEMBER_ROLES = ('委員長', '副委員長', '事務局')
APPROVER_MEMBER_ROLES = ('委員長', '副委員長')

COMMITTEE_CATEGORIES = ['法令・施設基準', '院内規程', 'ワーキンググループ', 'その他']

MEETING_STATUSES = ['予定', '開催済', '中止', '延期']
ATTENDANCE_STATUSES = ['出席', '欠席', '遅刻', '早退', '代理出席', 'オンライン']
ATTENDED_STATUSES = ('出席', '遅刻', '早退', '代理出席', 'オンライン')

MINUTES_STATUSES = [('draft', '下書き'), ('pending', '承認待ち'), ('returned', '差戻し'), ('approved', '承認済')]
MINUTES_STATUS_LABELS = dict(MINUTES_STATUSES)

TASK_STATUSES = ['未着手', '対応中', '保留', '完了']
TASK_PRIORITIES = ['高', '中', '低']


def now():
    return datetime.datetime.now().replace(microsecond=0)


class BaseModel(Model):
    class Meta:
        database = db


class Setting(BaseModel):
    key = CharField(primary_key=True)
    value = TextField(default='')

    @classmethod
    def get_value(cls, key, default=''):
        row = cls.get_or_none(cls.key == key)
        return row.value if row is not None else default

    @classmethod
    def set_value(cls, key, value):
        cls.insert(key=key, value=value).on_conflict_replace().execute()


class Department(BaseModel):
    name = CharField(unique=True)
    sort_order = IntegerField(default=0)


class Staff(BaseModel):
    """職員マスタ（ログインアカウントを兼ねる。username が空ならログイン不可）"""
    name = CharField()
    kana = CharField(default='')
    department = ForeignKeyField(Department, null=True, backref='staff', on_delete='SET NULL')
    job_type = CharField(default='')      # 職種（医師・看護師・薬剤師…）
    position = CharField(default='')      # 役職
    email = CharField(default='')
    username = CharField(null=True, unique=True)
    password_hash = CharField(default='')
    role = CharField(default='user')
    is_active = BooleanField(default=True)
    failed_logins = IntegerField(default=0)
    locked_until = DateTimeField(null=True)
    last_login = DateTimeField(null=True)
    ical_token = CharField(null=True, unique=True)
    notify_mail = BooleanField(default=True)
    created_at = DateTimeField(default=now)
    updated_at = DateTimeField(default=now)

    @property
    def can_login(self):
        return bool(self.username and self.password_hash and self.is_active)

    @property
    def is_admin(self):
        return self.role == 'admin'

    @property
    def is_manager(self):
        return self.role in ('admin', 'manager')

    @property
    def role_label(self):
        return ROLE_LABELS.get(self.role, self.role)

    @property
    def dept_name(self):
        return self.department.name if self.department_id else ''

    def ensure_ical_token(self):
        if not self.ical_token:
            self.ical_token = secrets.token_urlsafe(24)
            self.save()
        return self.ical_token

    # ---- 権限（リクエスト内でキャッシュ） ----
    def _memberships(self):
        cache = getattr(self, '_membership_cache', None)
        if cache is None:
            today = datetime.date.today()
            cache = {}
            q = (CommitteeMember.select()
                 .where((CommitteeMember.staff == self) & CommitteeMember.is_current_sql(today)))
            for m in q:
                cache.setdefault(m.committee_id, set()).add(m.role)
            self._membership_cache = cache
        return cache

    def member_committee_ids(self):
        return set(self._memberships().keys())

    def can_view(self, committee):
        if self.is_manager or not committee.is_confidential:
            return True
        return committee.id in self._memberships()

    def can_edit(self, committee):
        if self.is_manager:
            return True
        roles = self._memberships().get(committee.id, set())
        return bool(roles & set(EDITOR_MEMBER_ROLES))

    def can_approve(self, committee):
        if self.is_admin:
            return True
        roles = self._memberships().get(committee.id, set())
        return bool(roles & set(APPROVER_MEMBER_ROLES))


class Committee(BaseModel):
    name = CharField()
    category = CharField(default='院内規程')
    description = TextField(default='')
    legal_basis = TextField(default='')           # 根拠（医療法施行規則・施設基準 等）
    required_per_year = IntegerField(default=0)   # 年間必要開催回数（0=指定なし）
    default_location = CharField(default='')
    default_start_time = TimeField(null=True)
    default_duration = IntegerField(default=60)   # 分
    color = CharField(default='#2f6f8f')
    is_confidential = BooleanField(default=False)
    is_active = BooleanField(default=True)
    sort_order = IntegerField(default=0)
    minutes_template = TextField(default='')
    created_at = DateTimeField(default=now)

    def current_members(self, on_date=None):
        on_date = on_date or datetime.date.today()
        return (CommitteeMember.select(CommitteeMember, Staff)
                .join(Staff)
                .where((CommitteeMember.committee == self) & CommitteeMember.is_current_sql(on_date))
                .order_by(CommitteeMember.role_order_sql(), Staff.kana, Staff.name))

    def chair(self):
        m = (self.current_members().where(CommitteeMember.role == '委員長').first())
        return m.staff if m else None


class CommitteeMember(BaseModel):
    committee = ForeignKeyField(Committee, backref='memberships', on_delete='CASCADE')
    staff = ForeignKeyField(Staff, backref='memberships', on_delete='CASCADE')
    role = CharField(default='委員')
    term_start = DateField(null=True)
    term_end = DateField(null=True)
    note = CharField(default='')

    @staticmethod
    def is_current_sql(on_date):
        return (((CommitteeMember.term_start.is_null()) | (CommitteeMember.term_start <= on_date)) &
                ((CommitteeMember.term_end.is_null()) | (CommitteeMember.term_end >= on_date)))

    @staticmethod
    def role_order_sql():
        from peewee import Case
        return Case(CommitteeMember.role, [(r, i) for i, r in enumerate(MEMBER_ROLES)], 99)

    def is_current(self, on_date=None):
        on_date = on_date or datetime.date.today()
        if self.term_start and self.term_start > on_date:
            return False
        if self.term_end and self.term_end < on_date:
            return False
        return True

    def term_status(self, on_date=None):
        on_date = on_date or datetime.date.today()
        if self.term_start and self.term_start > on_date:
            return '就任前'
        if self.term_end:
            if self.term_end < on_date:
                return '任期満了'
            if (self.term_end - on_date).days <= 60:
                return '満了間近'
        return '在任'


class Meeting(BaseModel):
    committee = ForeignKeyField(Committee, backref='meetings', on_delete='CASCADE')
    seq = IntegerField(null=True)                  # 第◯回
    title = CharField(default='')
    date = DateField()
    start_time = TimeField(null=True)
    end_time = TimeField(null=True)
    location = CharField(default='')
    status = CharField(default='予定')
    agenda = TextField(default='')
    notes = TextField(default='')
    facilitator = ForeignKeyField(Staff, null=True, backref='+', on_delete='SET NULL')
    recorder = ForeignKeyField(Staff, null=True, backref='+', on_delete='SET NULL')
    notice_sent_at = DateTimeField(null=True)
    reminded_at = DateTimeField(null=True)
    created_by = ForeignKeyField(Staff, null=True, backref='+', on_delete='SET NULL')
    created_at = DateTimeField(default=now)
    updated_at = DateTimeField(default=now)

    @property
    def display_title(self):
        if self.title:
            return self.title
        if self.seq:
            return '第%d回 %s' % (self.seq, self.committee.name)
        return self.committee.name

    @property
    def minutes(self):
        cache = getattr(self, '_minutes_cache', False)
        if cache is False:
            cache = Minutes.get_or_none(Minutes.meeting == self)
            self._minutes_cache = cache
        return cache

    def attendance_summary(self):
        rows = list(Attendance.select().where(Attendance.meeting == self))
        attended = sum(1 for r in rows if r.status in ATTENDED_STATUSES)
        members = {cm.staff_id for cm in self.committee.current_members(self.date)}
        member_attended = len({r.staff_id for r in rows
                               if r.staff_id in members and r.status in ATTENDED_STATUSES})
        return {
            'recorded': len(rows),
            'attended': attended,
            'members': len(members),
            'member_attended': member_attended,
            'rate': (member_attended * 100.0 / len(members)) if members else None,
        }


class Attendance(BaseModel):
    meeting = ForeignKeyField(Meeting, backref='attendance', on_delete='CASCADE')
    staff = ForeignKeyField(Staff, null=True, backref='attendance', on_delete='CASCADE')
    guest_name = CharField(default='')     # 委員外の陪席者
    member_role = CharField(default='')    # 開催時点の委員会での役割
    status = CharField(default='出席')
    proxy_name = CharField(default='')
    note = CharField(default='')

    @property
    def display_name(self):
        return self.staff.name if self.staff_id else self.guest_name


class Minutes(BaseModel):
    meeting = ForeignKeyField(Meeting, unique=True, backref='minutes_set', on_delete='CASCADE')
    body = TextField(default='')
    status = CharField(default='draft')
    author = ForeignKeyField(Staff, null=True, backref='+', on_delete='SET NULL')
    updated_by = ForeignKeyField(Staff, null=True, backref='+', on_delete='SET NULL')
    updated_at = DateTimeField(default=now)
    submitted_by = ForeignKeyField(Staff, null=True, backref='+', on_delete='SET NULL')
    submitted_at = DateTimeField(null=True)
    approved_by = ForeignKeyField(Staff, null=True, backref='+', on_delete='SET NULL')
    approved_at = DateTimeField(null=True)
    return_comment = TextField(default='')
    revision = IntegerField(default=0)

    @property
    def status_label(self):
        return MINUTES_STATUS_LABELS.get(self.status, self.status)

    @property
    def is_locked(self):
        return self.status in ('pending', 'approved')


class MinutesHistory(BaseModel):
    minutes = ForeignKeyField(Minutes, backref='history', on_delete='CASCADE')
    revision = IntegerField(default=0)
    body = TextField(default='')
    action = CharField(default='保存')
    comment = TextField(default='')
    staff = ForeignKeyField(Staff, null=True, backref='+', on_delete='SET NULL')
    created_at = DateTimeField(default=now)


class Decision(BaseModel):
    meeting = ForeignKeyField(Meeting, backref='decisions', on_delete='CASCADE')
    content = TextField()
    sort_order = IntegerField(default=0)
    created_at = DateTimeField(default=now)


class Task(BaseModel):
    committee = ForeignKeyField(Committee, backref='tasks', on_delete='CASCADE')
    meeting = ForeignKeyField(Meeting, null=True, backref='tasks', on_delete='SET NULL')
    title = CharField()
    detail = TextField(default='')
    assignee = ForeignKeyField(Staff, null=True, backref='tasks', on_delete='SET NULL')
    assignee_note = CharField(default='')   # 部署名など自由記述
    due_date = DateField(null=True)
    status = CharField(default='未着手')
    priority = CharField(default='中')
    progress_note = TextField(default='')
    completed_at = DateTimeField(null=True)
    reminded_at = DateTimeField(null=True)
    created_by = ForeignKeyField(Staff, null=True, backref='+', on_delete='SET NULL')
    created_at = DateTimeField(default=now)
    updated_at = DateTimeField(default=now)

    @property
    def is_done(self):
        return self.status == '完了'

    def due_state(self, today=None):
        if self.is_done or not self.due_date:
            return ''
        today = today or datetime.date.today()
        d = (self.due_date - today).days
        if d < 0:
            return 'overdue'
        if d <= 7:
            return 'soon'
        return ''


class Document(BaseModel):
    meeting = ForeignKeyField(Meeting, backref='documents', on_delete='CASCADE')
    original_name = CharField()
    stored_name = CharField()
    size = IntegerField(default=0)
    uploaded_by = ForeignKeyField(Staff, null=True, backref='+', on_delete='SET NULL')
    uploaded_at = DateTimeField(default=now)

    @property
    def path(self):
        return os.path.join(config.upload_dir, self.stored_name)

    @property
    def ext(self):
        return os.path.splitext(self.original_name)[1].lower().lstrip('.')


class ActivityLog(BaseModel):
    staff = ForeignKeyField(Staff, null=True, backref='+', on_delete='SET NULL')
    staff_name = CharField(default='')
    action = CharField()
    detail = TextField(default='')
    ip = CharField(default='')
    created_at = DateTimeField(default=now, index=True)


class Session(BaseModel):
    token = CharField(primary_key=True)
    staff = ForeignKeyField(Staff, backref='sessions', on_delete='CASCADE')
    csrf_token = CharField()
    created_at = DateTimeField(default=now)
    expires_at = DateTimeField(index=True)
    ip = CharField(default='')


class MailLog(BaseModel):
    to_address = TextField()
    subject = CharField()
    body = TextField(default='')
    status = CharField(default='sent')   # sent / failed / skipped(demo・無効)
    error = TextField(default='')
    kind = CharField(default='')
    created_at = DateTimeField(default=now, index=True)


ALL_MODELS = [Setting, Department, Staff, Committee, CommitteeMember, Meeting, Attendance,
              Minutes, MinutesHistory, Decision, Task, Document, ActivityLog, Session, MailLog]


# ---- 施設設定（DB に保存し管理画面から変更） ----
SETTING_DEFAULTS = {
    'facility_name': '',
    'fiscal_start_month': '4',
    'stamp_labels': '委員長,事務局',
    'minutes_template': (
        '## 1. 前回議事録の確認\n\n'
        '## 2. 報告事項\n- \n\n'
        '## 3. 審議事項\n- \n\n'
        '## 4. その他\n\n'
        '## 次回開催予定\n'
    ),
    'reminder_days_meeting': '3',
    'reminder_days_task': '3',
}


def get_setting(key):
    v = Setting.get_value(key, None)
    if v is None:
        v = SETTING_DEFAULTS.get(key, '')
    return v


def facility_name():
    return get_setting('facility_name') or config.facility_name


def init_db(path=None):
    path = path or config.db_path
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    first = not os.path.exists(path)
    db.init(path, pragmas={'foreign_keys': 1, 'busy_timeout': 10000})
    db.connect(reuse_if_open=True)
    if first or Setting.table_exists() is False or Setting.get_value('schema_version', '') != str(SCHEMA_VERSION):
        db.create_tables(ALL_MODELS, safe=True)
        Setting.set_value('schema_version', str(SCHEMA_VERSION))
    if not config.demo_mode and Setting.get_value('demo_dataset') == '1':
        raise RuntimeError('デモデータを本番設定で使用できません。data_dir を確認してください。')
    return first


def fiscal_year_of(d=None):
    """日付 d が属する年度（開始年）を返す"""
    d = d or datetime.date.today()
    start = int(get_setting('fiscal_start_month') or 4)
    return d.year if d.month >= start else d.year - 1


def fiscal_range(fy):
    start = int(get_setting('fiscal_start_month') or 4)
    s = datetime.date(fy, start, 1)
    if start == 1:
        e = datetime.date(fy, 12, 31)
    else:
        e = datetime.date(fy + 1, start, 1) - datetime.timedelta(days=1)
    return s, e


def fiscal_months(fy):
    start = int(get_setting('fiscal_start_month') or 4)
    res = []
    y, m = fy, start
    for _ in range(12):
        res.append((y, m))
        m += 1
        if m > 12:
            m = 1
            y += 1
    return res
