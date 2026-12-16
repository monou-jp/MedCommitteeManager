#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""管理コマンド

  python3 manage.py init                 データベース作成＋最初の管理者を作成（対話式）
  python3 manage.py create-admin USER    管理者アカウントを追加
  python3 manage.py set-password USER    パスワード再設定
  python3 manage.py remind               開催前リマインド・タスク期限通知を送信（cron で毎朝実行）
  python3 manage.py backup [DIR]         データベースをバックアップ（世代管理つき）
  python3 manage.py seed-demo            デモデータを投入（空のデータベースに対して）
  python3 manage.py reset-demo           デモ環境を初期化（データ・添付をすべて削除して再投入）
"""
import argparse
import datetime
import getpass
import glob
import os
import shutil
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(HERE, 'lib')
if os.path.isdir(LIB):
    sys.path.insert(0, LIB)
sys.path.insert(0, HERE)

from medcommittee.config import config  # noqa: E402
from medcommittee import models, auth  # noqa: E402


def _ask_password():
    while True:
        pw = getpass.getpass('パスワード（8文字以上・英字と数字を含む）: ')
        err = auth.validate_password_strength(pw)
        if err:
            print(err)
            continue
        if pw != getpass.getpass('確認のためもう一度: '):
            print('一致しません。')
            continue
        return pw


def cmd_init(a):
    first = models.init_db()
    print('データベース: %s' % config.db_path)
    if models.Staff.select().where(models.Staff.role == 'admin').exists():
        print('管理者は既に登録されています。')
        return
    username = a.username or input('管理者のユーザーID [admin]: ').strip() or 'admin'
    name = a.name or input('管理者の氏名 [システム管理者]: ').strip() or 'システム管理者'
    pw = a.password or _ask_password()
    models.Staff.create(name=name, username=username, password_hash=auth.hash_password(pw), role='admin')
    print('管理者「%s」を作成しました。ブラウザからログインしてください。' % username)


def cmd_create_admin(a):
    models.init_db()
    if models.Staff.select().where(models.Staff.username == a.username).exists():
        print('そのユーザーIDは既に存在します。')
        return 1
    pw = a.password or _ask_password()
    models.Staff.create(name=a.name or a.username, username=a.username,
                        password_hash=auth.hash_password(pw), role='admin')
    print('管理者「%s」を作成しました。' % a.username)


def cmd_set_password(a):
    models.init_db()
    s = models.Staff.get_or_none(models.Staff.username == a.username)
    if not s:
        print('ユーザーが見つかりません。')
        return 1
    s.password_hash = auth.hash_password(a.password or _ask_password())
    s.failed_logins = 0
    s.locked_until = None
    with models.db.atomic():
        s.ical_token = None
        s.save()
        models.Session.delete().where(models.Session.staff == s).execute()
    print('パスワードを変更し、ロックを解除しました。')


def cmd_remind(a):
    models.init_db()
    from medcommittee import mailer
    mailer.run_reminders(verbose=True)


def cmd_backup(a):
    models.init_db()
    dest = a.dir or os.path.join(config.data_dir, 'backup')
    os.makedirs(dest, exist_ok=True)
    path = os.path.join(dest, 'medcommittee_%s.db' % datetime.datetime.now().strftime('%Y%m%d_%H%M%S'))
    src = sqlite3.connect(config.db_path)
    dst = sqlite3.connect(path)
    with dst:
        src.backup(dst)
    src.close()
    dst.close()
    files = sorted(glob.glob(os.path.join(dest, 'medcommittee_*.db')))
    for old in files[:-a.keep]:
        os.remove(old)
    print('バックアップ: %s（%d 世代保持）' % (path, a.keep))


def cmd_seed_demo(a):
    if not config.demo_mode:
        print('デモ専用の設定で demo_mode = true にしてください。')
        return 1
    models.init_db()
    if models.Staff.select().exists():
        print('データが既にあります。デモ環境を作り直す場合は reset-demo を使ってください。')
        return 1
    from medcommittee import seed
    seed.seed()
    print('デモデータを投入しました。')


def cmd_reset_demo(a):
    if not config.demo_mode:
        print('デモ専用設定が必要です。')
        return 1
    models.init_db()
    if models.Setting.get_value('demo_dataset') != '1':
        print('デモ用に作成されたDBではないため中止しました。')
        return 1
    models.db.close()
    tmp = config.db_path + '.new'
    for p in (tmp, tmp + '-journal'):
        if os.path.exists(p):
            os.remove(p)
    models.init_db(tmp)
    from medcommittee import seed
    seed.seed()
    models.db.close()
    os.replace(tmp, config.db_path)   # 差し替えは一瞬で行う
    if os.path.isdir(config.upload_dir):
        shutil.rmtree(config.upload_dir, ignore_errors=True)
    print('デモ環境を初期化しました: %s' % datetime.datetime.now().strftime('%Y-%m-%d %H:%M'))


def main():
    p = argparse.ArgumentParser(description='MedCommittee Manager 管理コマンド')
    sub = p.add_subparsers(dest='cmd')
    s = sub.add_parser('init', help='初期化と管理者作成')
    s.add_argument('--username')
    s.add_argument('--name')
    s.add_argument('--password')
    s.set_defaults(func=cmd_init)
    s = sub.add_parser('create-admin')
    s.add_argument('username')
    s.add_argument('--name')
    s.add_argument('--password')
    s.set_defaults(func=cmd_create_admin)
    s = sub.add_parser('set-password')
    s.add_argument('username')
    s.add_argument('--password')
    s.set_defaults(func=cmd_set_password)
    s = sub.add_parser('remind')
    s.set_defaults(func=cmd_remind)
    s = sub.add_parser('backup')
    s.add_argument('dir', nargs='?')
    s.add_argument('--keep', type=int, default=14)
    s.set_defaults(func=cmd_backup)
    s = sub.add_parser('seed-demo')
    s.set_defaults(func=cmd_seed_demo)
    s = sub.add_parser('reset-demo')
    s.set_defaults(func=cmd_reset_demo)
    a = p.parse_args()
    if not a.cmd:
        p.print_help()
        return 0
    if getattr(a, 'password', None) is not None:
        err = auth.validate_password_strength(a.password)
        if err:
            p.error(err)
    if getattr(a, 'keep', 1) < 1:
        p.error('--keep は1以上で指定してください。')
    return a.func(a) or 0


if __name__ == '__main__':
    sys.exit(main())
