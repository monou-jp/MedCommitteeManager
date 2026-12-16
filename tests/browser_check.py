"""Isolated browser integration test. Run as a standalone process from project root."""
import datetime
import os
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from urllib.request import Request, urlopen
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright
from waitress import create_server

ROOT = Path(__file__).resolve().parents[1]


def visit(page, path, status=200):
    response = page.goto(path)
    assert response.status == status, (path, response.status)


def submit(page, scope='form.card[method=post]'):
    page.locator(scope + ' button[type=submit].btn-primary').click()


def select_person(page, field, name):
    option = page.locator(f'select[name={field}] option').filter(has_text=name).first
    page.select_option(f'select[name={field}]', option.get_attribute('value'))


def capture_demo(page):
    # Capture only the freshly seeded fixture, before editing any data.
    dest = ROOT / 'docs' / 'img'
    page.set_viewport_size({'width': 1440, 'height': 940})
    visit(page, '/approvals')
    link = page.locator('tr').filter(has_text='医療安全管理委員会').first.locator('a').first
    minutes = link.get_attribute('href')
    for name, path in [('dashboard', '/'), ('report', '/reports'), ('minutes', minutes),
                       ('meeting', minutes.rsplit('/', 1)[0]), ('print', minutes + '/print')]:
        visit(page, path)
        assert '（デモ）' in page.inner_text('body')
        assert 'MIT License' not in page.inner_text('body')
        if name == 'print':
            page.set_viewport_size({'width': 1000, 'height': 1250})
        page.screenshot(path=dest / (name + '.png'), full_page=name == 'print')
    page.set_viewport_size({'width': 1280, 'height': 800})


def check(browser, origin):
    errors = []
    pages = []
    for role in ('admin', 'jimu', 'chair', 'nurse'):
        p = browser.new_page(base_url=origin)
        pages.append(p)
        p.set_default_timeout(3000)
        p.on('dialog', lambda d: d.accept())
        p.on('pageerror', lambda e: errors.append(str(e)))
        p.on('response', lambda r: errors.append((r.url, r.status)) if r.status >= 500 else None)
        visit(p, '/login')
        p.click(f'[data-demo-user={role}]')
        assert p.url == origin + '/', p.url
        print('login', role, flush=True)
    a, j, c, n = pages
    if os.environ.get('MCM_CAPTURE_DEMO') == '1':
        capture_demo(c)
    visit(j, '/meetings/new')
    j.select_option('[name=committee_id]', label='医療安全管理委員会')
    j.fill('[name=title]', '操作試験会議')
    j.fill('[name=date]', datetime.date.today().isoformat())
    j.fill('[name=agenda]', 'テスト議題')
    submit(j)
    meeting = urlsplit(j.url).path
    assert meeting.split('/')[-1].isdigit(), j.inner_text('body')[:500]
    j.click('form[action$="/notice"] button')
    j.click('form[action$="/status"] button')
    j.click('[data-att-all="出席"]')
    total = j.locator('.att-row[data-member="1"]').count()
    j.fill('[name=guest_name]', '外部陪席')
    select_person(j, 'extra_staff_id', '高田')
    submit(j, 'form[method=post]:has([name=guest_name])')
    assert '外部陪席' in j.inner_text('body')
    assert f'{total} / {total} 名' in j.inner_text('body')
    j.click('[data-open=dlg-upload]')
    j.set_input_files('[name=file]', dict(name='議題.txt', mimeType='text/plain', buffer=b'attachment'))
    submit(j, '#dlg-upload')
    assert '議題.txt' in j.inner_text('body'), j.inner_text('body')[:400]
    j.click('[data-open=dlg-decision]')
    j.fill('#dlg-decision [name=content]', '決定事項テスト')
    j.check('[name=make_task]')
    j.fill('[name=task_title]', '担当テスト')
    select_person(j, 'assignee_id', '吉岡')
    submit(j, '#dlg-decision')
    visit(n, meeting)
    n.get_by_text('担当テスト', exact=True).click()
    n.select_option('[name=status]', '完了')
    n.fill('[name=progress_note]', '対応完了テスト')
    submit(n, 'form[action$="/status"]')
    assert '対応完了テスト' in n.inner_text('body')
    task = urlsplit(n.url).path
    visit(j, task + '/edit')
    j.select_option('select[name=meeting_id]', '')
    submit(j)
    assert not j.locator(f'a[href="{meeting}"]').count()
    print('task updated')
    minutes = meeting + '/minutes'
    visit(j, minutes)
    visit(c, minutes)
    j.fill('[name=body]', '初版の本文')
    j.click('[data-save]')
    c.fill('[name=body]', '別の画面からの変更')
    c.click('[data-save]')
    assert '今回の入力は保存していません' in c.inner_text('body')
    assert c.input_value('textarea[readonly]') == '別の画面からの変更'
    j.reload()
    assert j.input_value('[name=body]') == '初版の本文'
    j.fill('[name=body]', '初版の本文')
    j.click('[data-confirm-submit]')
    visit(c, minutes)
    visit(a, minutes)
    c.fill('form[action$="/return"] [name=comment]', '追記してください')
    c.click('form[action$="/return"] button')
    visit(j, minutes)
    assert '追記してください' in j.inner_text('body')
    j.fill('[name=body]', '改訂した本文')
    j.click('[data-confirm-submit]')
    a.click('form[action$="/approve"] button')
    assert '最新の内容を確認' in a.inner_text('body')
    visit(c, minutes)
    c.click('form[action$="/approve"] button')
    visit(n, minutes + '/print')
    assert '改訂した本文' in n.inner_text('body')
    print('minutes approved')
    visit(c, minutes)
    c.locator('a[href*="/history/"]').first.click()
    assert '改訂した本文' in c.inner_text('body')
    visit(n, '/admin/settings', 403)
    visit(n, meeting + '/edit', 403)
    visit(c, '/staff', 403)
    visit(j, '/admin/settings', 403)
    visit(a, '/admin/settings')
    a.fill('[name=facility_name]', '試験病院')
    submit(a)
    assert '試験病院' in a.inner_text('body')
    a.fill('[name=to]', 'qa@example.invalid')
    a.click('form[action$="/test-mail"] button')
    a.click('form[action$="/reminders"] button')
    visit(a, '/admin/mails')
    assert 'qa@example.invalid' in a.inner_text('body')
    visit(a, '/admin/logs')
    visit(a, '/departments')
    a.fill('[name=new_name]', '検証室')
    submit(a)
    visit(a, '/staff/new')
    a.fill('[name=name]', '試験 職員')
    a.select_option('[name=department_id]', label='検証室')
    a.fill('[name=username]', 'localtester')
    a.fill('[name=password]', 'local-test1')
    submit(a)
    assert '試験 職員' in a.inner_text('body')
    visit(j, '/staff/import')
    j.set_input_files('[name=file]', dict(name='sample.csv', mimeType='text/csv',
                                           buffer='氏名,部署\n名簿試験,検証室'.encode('cp932')))
    submit(j)
    visit(j, '/staff?q=名簿試験')
    assert '名簿試験' in j.inner_text('body')
    print('administration and staff')
    visit(j, '/committees/new')
    j.fill('[name=name]', '限定委員会')
    j.check('[name=is_confidential]')
    submit(j)
    committee = urlsplit(j.url).path.rsplit('/', 1)[0]
    j.click('[data-open=dlg-add]')
    select_person(j, 'staff_id', '森本')
    j.select_option('#dlg-add [name=role]', '委員長')
    submit(j, '#dlg-add')
    visit(n, committee, 403)
    visit(c, committee + '/members')
    assert not c.locator('[data-open=dlg-add]').count()
    visit(c, committee + '/plan')
    c.select_option('[name=interval]', '3')
    c.select_option('[name=pattern]', 'day')
    c.fill('[name=day]', '20')
    submit(c, 'form.card[method=get]')
    assert c.locator('[name=pick]').count() == 4
    submit(c)
    assert '4 件登録' in c.inner_text('body'), c.inner_text('body')[:250]
    print('private committee and plan')
    visit(n, meeting)
    with n.expect_download() as download:
        n.click('a[title="ダウンロード"]')
    assert download.value.path().read_bytes() == b'attachment'
    visit(n, '/profile')
    n.fill('[name=email]', 'local@example.invalid')
    submit(n, 'form[action="/profile"]')
    n.click('form[action="/profile/ical"] button')
    assert n.input_value('#feed-url').endswith('.ics')
    n.click('form[action$="/revoke"] button')
    assert not n.locator('#feed-url').count()
    visit(j, meeting)
    j.click('[data-open=dlg-copy]')
    j.fill('#dlg-copy [name=date]', (datetime.date.today() + datetime.timedelta(days=28)).isoformat())
    submit(j, '#dlg-copy')
    assert j.input_value('[name=agenda]') == 'テスト議題'
    submit(j)
    j.click('[data-open=dlg-cancel]')
    j.click('#dlg-cancel button[type=submit]')
    assert '予定に戻す' in j.inner_text('body')
    for path in ('/calendar', '/reports', '/reports/attendance', '/search?q=操作試験', '/approvals'):
        visit(n, path)
    n.set_viewport_size({'width':390, 'height':844})
    visit(n, '/')
    n.locator('[data-nav-toggle]:visible').first.click()
    n.click('.sidebar a[href="/tasks"]')
    assert '/tasks' in n.url
    print('download, profile, calendar, copy, cancel, reports, mobile')
    cookie = '; '.join(x['name'] + '=' + x['value'] for x in a.context.cookies())

    def read(i):
        path = ('/', '/meetings', '/tasks', '/reports')[i % 4]
        with urlopen(Request(origin + path, headers={'Cookie': cookie}), timeout=30) as res:
            assert res.status == 200 and res.url.endswith(path)
            assert '試験病院' in res.read().decode()

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(read, range(40)))
    print('40 concurrent reads')
    token = a.locator('form[action="/logout"] [name=_csrf]').input_value()

    def write(i):
        from urllib.parse import urlencode
        body = urlencode(dict(_csrf=token, title=f'並列タスク{i}', committee_id=committee.split('/')[-1])).encode()
        with urlopen(Request(origin + '/tasks/new', data=body, headers={'Cookie': cookie}), timeout=30) as res:
            assert f'並列タスク{i}' in res.read().decode()
            return res.url

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert len(set(pool.map(write, range(16)))) == 16
    print('16 parallel writes')
    n.click('[data-nav-toggle]')
    for page in pages:
        page.click('form[action="/logout"] button')
        assert '/login' in page.url
    assert not errors, errors


def main():
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Path(tmp) / 'browser.ini'
        cfg.write_text(f'[app]\ndemo_mode=true\ndata_dir={tmp}\n', encoding='utf8')
        os.environ['MCM_CONFIG'] = str(cfg)
        subprocess.run([sys.executable, 'manage.py', 'seed-demo'], cwd=ROOT, check=True)
        subprocess.run([sys.executable, __file__, 'serve-test'], cwd=ROOT, check=True)
        verify_backup(Path(tmp))
        production_check(Path(tmp))


def production_check(tmp):
    cfg = tmp / 'production.ini'
    cfg.write_text(f'[app]\ndata_dir={tmp / "production"}\n', encoding='utf8')
    env = dict(os.environ, MCM_CONFIG=str(cfg))
    subprocess.run([sys.executable, 'manage.py', 'init', '--username', 'localadmin',
                    '--name', 'Test', '--password', 'only-for-test1'], cwd=ROOT, env=env, check=True)
    subprocess.run([sys.executable, __file__, 'serve-production'], cwd=ROOT, env=env, check=True)


def check_admin(browser, origin):
    import sqlite3
    from contextlib import closing
    p = browser.new_page(base_url=origin)
    p.set_default_timeout(4000)
    visit(p, '/login')
    assert p.locator('[data-demo-user]').count() == 0
    p.fill('#username', 'localadmin')
    p.fill('#password', 'only-for-test1')
    p.click('form[action="/login"] button[type=submit]')
    visit(p, '/profile')
    p.fill('[name=current_password]', 'only-for-test1')
    p.fill('[name=new_password]', 'changed-for-test2')
    p.fill('[name=new_password2]', 'changed-for-test2')
    submit(p, 'form[action$="/password"]')
    assert 'パスワードを変更しました' in p.inner_text('body')
    visit(p, '/admin/settings')
    with p.expect_download() as download:
        p.click('a[href="/admin/backup"]')
    with closing(sqlite3.connect(download.value.path())) as db:
        assert db.execute('pragma integrity_check').fetchone() == ('ok',)
        assert db.execute('select username from staff').fetchall() == [('localadmin',)]
    print('production-mode login, password and DB download')
    p.close()


def verify_backup(tmp):
    import shutil
    import sqlite3
    from contextlib import closing
    restored = tmp / 'restore'
    subprocess.run([sys.executable, 'manage.py', 'backup', str(restored)], cwd=ROOT, check=True)
    backup = next(restored.glob('medcommittee_*.db'))
    backup.rename(restored / 'medcommittee.db')
    shutil.copytree(tmp / 'uploads', restored / 'uploads')
    shutil.copy2(tmp / '.secret_key', restored / '.secret_key')
    with closing(sqlite3.connect(restored / 'medcommittee.db')) as db:
        assert db.execute('pragma integrity_check').fetchone() == ('ok',)
        assert not db.execute('pragma foreign_key_check').fetchall()
        filename, = db.execute('select stored_name from document where original_name=?', ('議題.txt',)).fetchone()
        assert (restored / 'uploads' / filename).read_bytes() == b'attachment'
        assert db.execute('select count(*) from task where title like ?', ('並列タスク%',)).fetchone() == (16,)
    print('restored DB and attachment')


def serve_test():
    sys.path.insert(0, str(ROOT))
    from medcommittee.config import config
    if sys.argv[1] == 'serve-test' and not config.demo_mode:
        raise RuntimeError('Browser test requires an isolated demo fixture.')
    from medcommittee.app import app
    server = create_server(app, host='127.0.0.1', port=0, threads=8)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel=os.getenv('BROWSER_CHANNEL', 'chrome'))
            try:
                scenario = check_admin if sys.argv[1] == 'serve-production' else check
                scenario(browser, f'http://127.0.0.1:{server.effective_port}')
            finally:
                browser.close()
    finally:
        server.close()
        thread.join(3)


if __name__ == '__main__':
    if sys.argv[1:] in (['serve-test'], ['serve-production']) and 'MCM_CONFIG' in os.environ:
        serve_test()
    else:
        main()
