"""Run against an isolated SQLite database with no network services."""
import datetime
import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import urlencode
from wsgiref.util import setup_testing_defaults


class AppTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global app, auth, models
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cfg = Path(tmp.name) / 'test.ini'
        cfg.write_text(f'[app]\ndata_dir = {tmp.name}\ndemo_mode = true\n', encoding='utf8')
        os.environ['MCM_CONFIG'] = str(cfg)
        subprocess.run([sys.executable, 'manage.py', 'seed-demo'], check=True)
        from medcommittee.app import app
        from medcommittee import auth, models
        cls.addClassCleanup(models.db.close)

    def setUp(self):
        self.cookies = SimpleCookie()
        self.login('admin')

    def call(self, path, status=200, data=None):
        env = {}
        setup_testing_defaults(env)
        env['SERVER_PROTOCOL'] = 'HTTP/1.1'
        env['PATH_INFO'], _, env['QUERY_STRING'] = path.partition('?')
        env['HTTP_COOKIE'] = self.cookies.output(header='', sep='; ')
        if isinstance(data, bytes):
            env.update(REQUEST_METHOD='POST', CONTENT_LENGTH=str(len(data)),
                       CONTENT_TYPE='multipart/form-data; boundary=boundary')
            env['wsgi.input'] = io.BytesIO(data)
        elif data is not None:
            payload = urlencode(data).encode()
            env.update(REQUEST_METHOD='POST', CONTENT_LENGTH=str(len(payload)),
                       CONTENT_TYPE='application/x-www-form-urlencoded')
            env['wsgi.input'] = io.BytesIO(payload)

        def start(line, headers, exc_info=None):
            self.status = int(line[:3])
            for k, v in headers:
                if k.lower() == 'set-cookie':
                    self.cookies.load(v)

        result = b''.join(app(env, start)).decode()
        self.assertEqual(status, self.status, path)
        return result

    def login(self, name):
        self.cookies.clear()
        html = self.call('/login')
        token = re.search(r'name="_csrf" value="([^"]+)"', html)[1]
        self.call('/login', 303, dict(username=name, password=f'demo-{name}1', _csrf=token))
        self.token = self.cookies['mcm_session'].value
        self.session = auth.load_session(self.token)

    def test_pages(self):
        for path in ('/', '/committees', '/meetings', '/tasks', '/staff', '/staff/import',
                     '/calendar', '/profile', '/reports', '/reports/meetings.csv', '/reports/attendance',
                     '/approvals', '/admin/settings', '/admin/logs', '/admin/mails',
                     '/meetings/new', '/tasks/new', '/tasks.csv', '/staff.csv'):
            with self.subTest(path=path):
                self.call(path)
        self.call('/meetings?fy=invalid', 400)

    def test_minutes(self):
        c = models.Committee.create(name='議事録テスト')
        m = models.Meeting.create(committee=c, date=datetime.date.today())
        path = f'/meetings/{m.id}/minutes'
        self.call(path, 303, dict(version=0, body='ReviewOnlyText', action='submit', _csrf=self.session.csrf_token))
        self.assertIn('ReviewOnlyText', self.call(path))
        self.login('nurse')
        self.call('/admin/settings', 403)
        self.call(path + '/approve', 403, dict(_csrf=self.session.csrf_token))
        self.assertNotIn('ReviewOnlyText', self.call('/search?q=ReviewOnly'))
        self.login('admin')
        version = models.MinutesHistory.select().order_by(models.MinutesHistory.id.desc()).first().id
        self.call(path + '/approve', 303, dict(version=version, _csrf=self.session.csrf_token))
        self.login('nurse')
        self.assertIn('ReviewOnlyText', self.call('/search?q=ReviewOnly'))
        self.assertIn('ReviewOnlyText', self.call(path))

    def test_task_count(self):
        user = models.Staff.create(name='件数確認', username='counts', password_hash=auth.hash_password('demo-counts1'))
        committee = models.Committee.create(name='タスクテスト')
        for i in range(12):
            models.Task.create(committee=committee, title=f'担当{i}', assignee=user,
                               due_date=datetime.date.today() - datetime.timedelta(days=1))
        self.login('counts')
        self.assertIn('12<small>件（期限切れ 12）', self.call('/'))

    def test_partial_attendance(self):
        c = models.Committee.create(name='定足数テスト')
        m = models.Meeting.create(committee=c, date=datetime.date.today(), status='開催済')
        for name in ('admin', 'chair'):
            staff = models.Staff.get(models.Staff.username == name)
            models.CommitteeMember.create(committee=c, staff=staff)
        models.Attendance.create(meeting=m, staff=staff, member_role='委員')
        models.Attendance.create(meeting=m, staff=models.Staff.get(models.Staff.username == 'nurse'))
        self.assertEqual(m.attendance_summary()['rate'], 50)
        self.assertIn('過半数に達していません', self.call(f'/meetings/{m.id}'))

    def test_simultaneous_minutes(self):
        c = models.Committee.create(name='同時編集テスト')
        m = models.Meeting.create(committee=c, date=datetime.date.today())
        path = f'/meetings/{m.id}/minutes'
        data = dict(_csrf=self.session.csrf_token, version=0, action='save')
        self.call(path, 303, dict(data, body='先に保存した内容'))
        conflict = self.call(path, 409, dict(data, body='未保存の作業'))
        self.assertIn('未保存の作業', conflict)
        self.assertEqual(m.minutes.body, '先に保存した内容')
        self.assertEqual(models.MinutesHistory.select().where(models.MinutesHistory.minutes == m.minutes).count(), 1)

    def test_visibility(self):
        self.login('nurse')
        u = self.session.staff
        c = models.Committee.create(name='限定', is_confidential=True)
        t = models.Task.create(title='PrivateTask', committee=c, assignee=u, due_date=datetime.date.today())
        self.call(f'/tasks/{t.id}', 403)
        for path in ('/', '/tasks.csv', f'/staff/{u.id}', f'/ical/{u.ensure_ical_token()}.ics'):
            self.assertNotIn('PrivateTask', self.call(path))

    def test_member_roles(self):
        self.login('chair')
        u = self.session.staff
        committee = next(c for c in models.Committee.select() if u.can_edit(c))
        path = f'/committees/{committee.id}/members'
        self.call(path)
        self.call(path, 403, dict(staff_id=u.id, role='委員長', _csrf=self.session.csrf_token))
        self.login('jimu')
        self.call(path, 303, dict(staff_id=self.session.staff_id, role='委員', _csrf=self.session.csrf_token))

    def test_import(self):
        self.login('jimu')
        admin = models.Staff.get(models.Staff.username == 'admin')
        data = (f'--boundary\r\nContent-Disposition: form-data; name="_csrf"\r\n\r\n'
                f'{self.session.csrf_token}\r\n--boundary\r\n'
                'Content-Disposition: form-data; name="file"; filename="staff.csv"\r\n'
                'Content-Type: text/csv\r\n\r\n氏名,ユーザーID,在職\r\n'
                '管理者,admin,退職\r\n新規登録,,在職\r\n--boundary--\r\n')
        html = self.call('/staff/import', 200, data.encode())
        self.assertIn('管理者は更新できません', html)
        self.assertTrue(models.Staff.get_by_id(admin.id).is_active)
        self.assertTrue(models.Staff.get(models.Staff.name == '新規登録').is_active)

    def test_revoke(self):
        self.call('/profile/ical', 303, dict(_csrf=self.session.csrf_token))
        path = '/ical/' + models.Staff.get_by_id(self.session.staff_id).ical_token + '.ics'
        self.call(path)
        self.call('/profile/ical/revoke', 303, dict(_csrf=self.session.csrf_token))
        self.call(path, 404)

    def test_password(self):
        self.login('nurse')
        self.call('/profile', 400, {})
        # Test a separate non-demo login without changing the seeded accounts.
        u = models.Staff.create(name='Test', username='test', password_hash=auth.hash_password('demo-test1'))
        self.login('test')
        token = u.ensure_ical_token()
        self.call('/profile/password', 303, dict(current_password='demo-test1', new_password='updated1',
                  new_password2='updated1', _csrf=self.session.csrf_token))
        self.assertIsNone(auth.load_session(self.token))
        self.call(f'/ical/{token}.ics', 404)
        self.call('/profile')
