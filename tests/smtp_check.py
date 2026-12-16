"""Verify outbound notifications with a temporary loopback SMTP sink."""
import datetime
import os
import socket
import sys
import tempfile
from email import policy
from email.parser import BytesParser
from pathlib import Path

from aiosmtpd.controller import Controller


class Inbox:
    def __init__(self):
        self.messages = []
        self.reject = True

    async def handle_DATA(self, server, session, envelope):
        if self.reject:
            return '451 Temporary failure'
        self.messages.append(BytesParser(policy=policy.default).parsebytes(envelope.content))
        return '250 OK'


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    inbox = Inbox()
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    server = Controller(inbox, hostname='127.0.0.1', port=port)
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Path(tmp) / 'smtp.ini'
        cfg.write_text(f'[app]\ndata_dir={tmp}\n[mail]\nenabled=true\nhost=127.0.0.1\n'
                       f'port={port}\napp_url=https://test.invalid\n', encoding='utf8')
        os.environ['MCM_CONFIG'] = str(cfg)
        from medcommittee import mailer, models
        server.start()
        try:
            models.init_db()
            today = datetime.date.today()
            user = models.Staff.create(name='確認用', email='test@example.invalid')
            committee = models.Committee.create(name='通知試験')
            models.CommitteeMember.create(committee=committee, staff=user, role='委員長')
            meeting = models.Meeting.create(committee=committee, date=today + datetime.timedelta(days=1))
            task = models.Task.create(committee=committee, title='期限試験', due_date=today, assignee=user)
            assert mailer.run_reminders() == {'meetings': 0, 'tasks': 0}
            assert models.MailLog.select().where(models.MailLog.status == 'failed').count() == 2
            inbox.reject = False
            assert mailer.run_reminders() == {'meetings': 1, 'tasks': 1}
            assert mailer.run_reminders() == {'meetings': 0, 'tasks': 0}
            minutes = models.Minutes.create(meeting=meeting, author=user, submitted_by=user)
            assert mailer.minutes_submitted(minutes) == (1, 'sent')
            assert mailer.minutes_decided(minutes, True) == (1, 'sent')
            assert mailer.minutes_decided(minutes, False) == (1, 'sent')
            assert mailer.task_assigned(task) == (1, 'sent')
            assert mailer.meeting_notice(meeting, 'cancel') == (1, 'sent')
            assert len(inbox.messages) == 7
            for msg in inbox.messages:
                assert 'https://test.invalid/' in msg.get_content()
                assert user.email not in str(msg['To'])
                print(msg['Subject'])
        finally:
            models.db.close()
            server.stop()


if __name__ == '__main__':
    main()
