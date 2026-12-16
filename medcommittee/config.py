# -*- coding: utf-8 -*-
"""設定の読み込み

config.ini（無ければ config.sample.ini の既定値）を読み込みます。
環境変数 MCM_CONFIG で設定ファイルのパスを変更できます。
"""
import configparser
import os
import secrets

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DEFAULTS = {
    'app': {
        'name': 'MedCommittee Manager',
        'facility_name': 'サンプル総合病院',
        'secret_key': '',
        'demo_mode': 'false',
        'base_url': '',
        'static_url': '',
        'data_dir': 'data',
        'session_hours': '8',
        'cookie_secure': 'auto',
        'max_upload_mb': '20',
        'allowed_extensions': 'pdf,doc,docx,xls,xlsx,ppt,pptx,txt,csv,jpg,jpeg,png,gif,zip',
        'debug': 'false',
    },
    'mail': {
        'enabled': 'false',
        'host': 'localhost',
        'port': '25',
        'username': '',
        'password': '',
        'from_address': 'committee@example.com',
        'from_name': '委員会事務局',
        'use_starttls': 'false',
        'use_ssl': 'false',
        'app_url': '',
    },
}


class Config(object):
    def __init__(self, path=None):
        self.path = path or os.environ.get('MCM_CONFIG') or os.path.join(BASE_DIR, 'config.ini')
        cp = configparser.ConfigParser(interpolation=None)
        cp.read_dict(DEFAULTS)
        if path or os.environ.get('MCM_CONFIG') or os.path.exists(self.path):
            with open(self.path, encoding='utf-8-sig') as f:
                cp.read_file(f)
        self._cp = cp

        a = cp['app']
        self.app_name = a.get('name')
        self.facility_name = a.get('facility_name')
        self.demo_mode = a.getboolean('demo_mode')
        self.debug = a.getboolean('debug')
        self.base_url = a.get('base_url').rstrip('/')
        self.static_url = a.get('static_url').rstrip('/')
        data_dir = a.get('data_dir')
        if not os.path.isabs(data_dir):
            data_dir = os.path.join(BASE_DIR, data_dir)
        self.data_dir = data_dir
        self.db_path = os.path.join(data_dir, 'medcommittee.db')
        self.upload_dir = os.path.join(data_dir, 'uploads')
        self.session_hours = a.getint('session_hours')
        self.cookie_secure = a.get('cookie_secure').lower()
        self.max_upload_bytes = a.getint('max_upload_mb') * 1024 * 1024
        self.allowed_extensions = set(
            e.strip().lower().lstrip('.') for e in a.get('allowed_extensions').split(',') if e.strip())
        if self.session_hours <= 0 or self.max_upload_bytes <= 0:
            raise ValueError('session_hours と max_upload_mb は正の整数で指定してください。')
        self.secret_key = a.get('secret_key') or self._load_or_create_secret()

        m = cp['mail']
        self.mail_enabled = m.getboolean('enabled') and not self.demo_mode
        self.mail_host = m.get('host')
        self.mail_port = m.getint('port')
        self.mail_username = m.get('username')
        self.mail_password = m.get('password')
        self.mail_from = m.get('from_address')
        self.mail_from_name = m.get('from_name')
        self.mail_starttls = m.getboolean('use_starttls')
        self.mail_ssl = m.getboolean('use_ssl')
        self.app_url = m.get('app_url').rstrip('/')
        if self.mail_enabled:
            if not self.app_url.startswith('https://'):
                raise ValueError('メール送信には HTTPS の app_url が必要です。')
            if self.mail_username and not (self.mail_ssl or self.mail_starttls):
                raise ValueError('SMTP認証には SSL または STARTTLS が必要です。')

    def _load_or_create_secret(self):
        """secret_key 未設定時は data/.secret_key を自動生成して使う"""
        path = os.path.join(self.data_dir, '.secret_key')
        try:
            with open(path, 'r') as f:
                key = f.read().strip()
                if key:
                    return key
        except FileNotFoundError:
            pass
        else:
            raise ValueError('秘密鍵ファイルが空です。')
        key = secrets.token_hex(32)
        os.makedirs(self.data_dir, mode=0o700, exist_ok=True)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            with open(path, 'r') as f:
                existing = f.read().strip()
            if not existing:
                raise ValueError('秘密鍵ファイルが空です。')
            return existing
        with os.fdopen(fd, 'w') as f:
            f.write(key)
        return key


config = Config()
