# -*- coding: utf-8 -*-
"""デモデータ投入（日付は実行日を基準に自動生成）"""
import datetime
import random

from . import auth, planner
from .models import (db, Setting, Department, Staff, Committee, CommitteeMember, Meeting, Attendance, Minutes,
                     MinutesHistory, Decision, Task, ActivityLog, fiscal_year_of, fiscal_range, now)

DEPTS = ['診療部', '看護部', '薬剤部', '臨床検査科', '放射線科', 'リハビリテーション科', '栄養科',
         '医療安全管理室', '感染制御室', '事務部']

STAFF = [
    # name, kana, dept, job, position
    ('高田 誠一', 'たかだ せいいち', '診療部', '医師', '院長'),
    ('森本 和彦', 'もりもと かずひこ', '診療部', '医師', '副院長'),
    ('西川 美穂', 'にしかわ みほ', '診療部', '医師', '内科部長'),
    ('加納 拓也', 'かのう たくや', '診療部', '医師', '外科部長'),
    ('岡田 亮', 'おかだ りょう', '診療部', '医師', '医長'),
    ('藤井 由美子', 'ふじい ゆみこ', '看護部', '看護師', '看護部長'),
    ('中村 早苗', 'なかむら さなえ', '看護部', '看護師', '副看護部長'),
    ('小林 恵', 'こばやし めぐみ', '看護部', '看護師', '師長'),
    ('石田 真理', 'いしだ まり', '看護部', '看護師', '師長'),
    ('上野 彩花', 'うえの あやか', '看護部', '看護師', '主任'),
    ('松尾 千尋', 'まつお ちひろ', '看護部', '看護師', '主任'),
    ('吉岡 茜', 'よしおか あかね', '看護部', '看護師', ''),
    ('山口 健太', 'やまぐち けんた', '薬剤部', '薬剤師', '薬剤部長'),
    ('井上 舞', 'いのうえ まい', '薬剤部', '薬剤師', '主任'),
    ('木村 大輔', 'きむら だいすけ', '臨床検査科', '臨床検査技師', '技師長'),
    ('清水 香織', 'しみず かおり', '臨床検査科', '臨床検査技師', ''),
    ('林 翔太', 'はやし しょうた', '放射線科', '診療放射線技師', '技師長'),
    ('杉本 直樹', 'すぎもと なおき', 'リハビリテーション科', '理学療法士', '科長'),
    ('村上 さやか', 'むらかみ さやか', '栄養科', '管理栄養士', '科長'),
    ('今井 慎吾', 'いまい しんご', '医療安全管理室', '看護師', '医療安全管理者'),
    ('原田 明美', 'はらだ あけみ', '感染制御室', '看護師', '感染管理認定看護師'),
    ('前田 浩二', 'まえだ こうじ', '事務部', '事務', '事務長'),
    ('宮本 葵', 'みやもと あおい', '事務部', '事務', '総務課長'),
    ('坂本 悠', 'さかもと ゆう', '事務部', '事務', '医事課'),
    ('川口 智子', 'かわぐち ともこ', '事務部', '診療情報管理士', ''),
]

ACCOUNTS = {
    # name: (username, password, role)
    '宮本 葵': ('admin', 'demo-admin1', 'admin'),
    '今井 慎吾': ('jimu', 'demo-jimu1', 'manager'),
    '森本 和彦': ('chair', 'demo-chair1', 'user'),
    '吉岡 茜': ('nurse', 'demo-nurse1', 'user'),
}

COMMITTEES = [
    # name, category, required, color, desc, basis, members[(name, role)], confidential, time, loc
    ('医療安全管理委員会', '法令・施設基準', 12, '#b4483c',
     'インシデント・アクシデント報告の分析、再発防止策の策定、医療安全研修の企画を行う。',
     '医療法施行規則に基づく医療安全管理体制（月1回程度の開催が目安）／医療安全対策加算',
     [('森本 和彦', '委員長'), ('今井 慎吾', '事務局'), ('藤井 由美子', '副委員長'), ('西川 美穂', '委員'),
      ('山口 健太', '委員'), ('木村 大輔', '委員'), ('林 翔太', '委員'), ('前田 浩二', '委員'),
      ('小林 恵', '委員'), ('吉岡 茜', '委員')], False, '17:30', '第1会議室'),
    ('院内感染対策委員会', '法令・施設基準', 12, '#2b5f9e',
     '院内感染の発生状況の把握、感染対策マニュアルの改訂、職員研修・抗菌薬適正使用の推進。',
     '医療法施行規則に基づく院内感染対策（月1回程度の開催が目安）／感染対策向上加算',
     [('西川 美穂', '委員長'), ('原田 明美', '事務局'), ('中村 早苗', '副委員長'), ('山口 健太', '委員'),
      ('清水 香織', '委員'), ('石田 真理', '委員'), ('宮本 葵', '委員'), ('吉岡 茜', '委員')],
     False, '17:30', '第1会議室'),
    ('医薬品安全管理委員会', '法令・施設基準', 4, '#3c7a3e',
     '医薬品の安全使用のための業務手順書の整備、ハイリスク薬の管理、副作用情報の共有。',
     '医療法施行規則（医薬品安全管理責任者の配置）',
     [('山口 健太', '委員長'), ('井上 舞', '事務局'), ('岡田 亮', '委員'), ('上野 彩花', '委員'),
      ('今井 慎吾', '委員')], False, '16:00', '薬剤部カンファレンス室'),
    ('医療機器安全管理委員会', '法令・施設基準', 2, '#5b6770',
     '医療機器の保守点検計画、使用者研修、不具合情報の共有。',
     '医療法施行規則（医療機器安全管理責任者の配置）',
     [('林 翔太', '委員長'), ('坂本 悠', '事務局'), ('杉本 直樹', '委員'), ('小林 恵', '委員')],
     False, '16:00', '第2会議室'),
    ('輸血療法委員会', '法令・施設基準', 6, '#a63d6f',
     '血液製剤の使用状況・廃棄率の確認、輸血副作用の把握、適正使用の推進。',
     '輸血管理料の施設基準（年6回以上の開催）',
     [('加納 拓也', '委員長'), ('木村 大輔', '事務局'), ('山口 健太', '委員'), ('松尾 千尋', '委員')],
     False, '17:00', '第2会議室'),
    ('褥瘡対策委員会', '法令・施設基準', 12, '#c27c0e',
     '褥瘡発生状況の把握、ハイリスク患者の予防計画、体圧分散寝具の管理。',
     '入院基本料の施設基準（褥瘡対策）',
     [('岡田 亮', '委員長'), ('松尾 千尋', '事務局'), ('村上 さやか', '委員'), ('杉本 直樹', '委員'),
      ('上野 彩花', '委員')], False, '15:00', '3階カンファレンス室'),
    ('衛生委員会', '法令・施設基準', 12, '#1d6b74',
     '職員の健康障害防止、長時間労働・メンタルヘルス対策、職場巡視の結果報告。',
     '労働安全衛生法・労働安全衛生規則（毎月1回以上の開催）',
     [('前田 浩二', '委員長'), ('宮本 葵', '事務局'), ('高田 誠一', '委員'), ('藤井 由美子', '委員'),
      ('坂本 悠', '委員')], False, '13:30', '第1会議室'),
    ('診療録管理委員会', '院内規程', 4, '#7a4fa3',
     '診療録の記載状況の点検、量的・質的監査、様式の見直し。', '診療録管理体制加算',
     [('高田 誠一', '委員長'), ('川口 智子', '事務局'), ('西川 美穂', '委員'), ('石田 真理', '委員')],
     False, '17:30', '第2会議室'),
    ('倫理委員会', '院内規程', 0, '#12333a',
     '臨床研究・治療方針に関する倫理的審査（随時開催）。審議内容は非公開。', '院内規程（倫理委員会規程）',
     [('高田 誠一', '委員長'), ('宮本 葵', '事務局'), ('森本 和彦', '委員'), ('藤井 由美子', '委員')],
     True, '18:00', '院長室'),
]

MINUTES_BODY = """## 1. 前回議事録の確認
前回議事録について異議なく承認された。

## 2. 報告事項
- {report1}
- {report2}

## 3. 審議事項
1. {agenda1}
  提案内容について意見交換を行い、原案のとおり承認された。
2. {agenda2}
  **次回までに担当部署で具体案を作成する。**

## 4. その他
次回は{next}に開催予定。
"""

REPORTS = {
    '医療安全管理委員会': [('今月のインシデント報告は 38 件（レベル0：12件、1：18件、2：7件、3a：1件）', '転倒・転落 11件、薬剤関連 9件が上位'),
                    ('医療安全ラウンドの結果報告', '指差し呼称の実施率が改善傾向')],
    '院内感染対策委員会': [('耐性菌検出状況（MRSA 3件、ESBL 2件）、アウトブレイクなし', '手指衛生遵守率 82%（前月比 +4pt）'),
                  ('抗菌薬使用量（AUD）の推移報告', '環境ラウンドの指摘事項 4件')],
}
AGENDAS = {
    '医療安全管理委員会': ['転倒転落防止マニュアルの改訂について', '患者誤認防止（リストバンド運用）の徹底について',
                    '医療安全研修（全職員必須）の企画', 'インスリン投与手順の見直し'],
    '院内感染対策委員会': ['手指衛生キャンペーンの実施について', '感染対策マニュアル（結核）改訂', 'インフルエンザ流行期の面会制限',
                  '針刺し事故後の対応フローの見直し'],
}


def seed(today=None):
    rnd = random.Random(20261006)
    today = today or datetime.date.today()
    fy = fiscal_year_of(today)
    fs, fe = fiscal_range(fy)

    with db.atomic():
        Setting.set_value('demo_dataset', '1')
        Setting.set_value('facility_name', '丹波さくら総合病院（デモ）')
        depts = {}
        for i, d in enumerate(DEPTS):
            depts[d] = Department.create(name=d, sort_order=(i + 1) * 10)
        staff = {}
        for n, (name, kana, dept, job, pos) in enumerate(STAFF, start=1):
            s = Staff(name=name, kana=kana, department=depts[dept], job_type=job, position=pos,
                      email='staff%02d@example.jp' % n)
            acct = ACCOUNTS.get(name)
            if acct:
                s.username, pw, s.role = acct
                s.password_hash = auth.hash_password(pw)
            s.save()
            staff[name] = s
        admin = staff['宮本 葵']
        jimu = staff['今井 慎吾']

        term_start = datetime.date(fy, 4, 1) if fs.month == 4 else fs
        term_end = datetime.date(fy + 2, 3, 31) if fs.month == 4 else fe.replace(year=fe.year + 1)

        for i, (name, cat, req, color, desc, basis, members, conf, t, loc) in enumerate(COMMITTEES):
            c = Committee.create(name=name, category=cat, required_per_year=req, color=color, description=desc,
                                 legal_basis=basis, is_confidential=conf, sort_order=(i + 1) * 10,
                                 default_start_time=datetime.datetime.strptime(t, '%H:%M').time(),
                                 default_location=loc, default_duration=60)
            for mname, role in members:
                ts = term_start
                te = term_end
                if name == '褥瘡対策委員会' and mname == '上野 彩花':
                    te = today + datetime.timedelta(days=40)   # 任期満了間近の例
                CommitteeMember.create(committee=c, staff=staff[mname], role=role, term_start=ts, term_end=te)
            # 前任者（任期満了）の例
            if name == '医療安全管理委員会':
                CommitteeMember.create(committee=c, staff=staff['石田 真理'], role='委員',
                                       term_start=datetime.date(fy - 2, 4, 1), term_end=term_start - datetime.timedelta(days=1))

            _seed_meetings(c, fy, today, rnd, staff, admin, jimu)

        # 衛生委員会は開催遅れの例：直近 2 か月分を削除
        c = Committee.get(Committee.name == '衛生委員会')
        for m in Meeting.select().where((Meeting.committee == c) & (Meeting.date < today)).order_by(Meeting.date.desc()).limit(2):
            m.delete_instance(recursive=True)
        for m in Meeting.select().where((Meeting.committee == c) & (Meeting.date >= today)):
            m.delete_instance(recursive=True)
        planner.renumber(c, fy)

        # 倫理委員会（随時開催）
        c = Committee.get(Committee.name == '倫理委員会')
        Meeting.delete().where(Meeting.committee == c).execute()
        m = Meeting.create(committee=c, date=today - datetime.timedelta(days=45),
                           start_time=datetime.time(18, 0), end_time=datetime.time(19, 0),
                           location='院長室', status='開催済', title='臨時倫理委員会',
                           agenda='- 臨床研究計画（観察研究）の審査', created_by=admin)
        planner.renumber(c, fy)

        ActivityLog.create(staff=admin, staff_name=admin.name, action='デモデータ作成', detail='')


def _seed_meetings(c, fy, today, rnd, staff, admin, jimu):
    req = c.required_per_year or 0
    if req == 0:
        return
    interval = max(1, 12 // req)
    nth = 2 if c.id % 2 else 3
    weekday = (c.id + 1) % 5
    dates = planner.generate_dates(fy, 'weekday', interval, nth, weekday)
    members = list(c.current_members())
    chair = next((m.staff for m in members if m.role == '委員長'), None)
    sec = next((m.staff for m in members if m.role == '事務局'), jimu)
    st = c.default_start_time
    et = (datetime.datetime.combine(today, st) + datetime.timedelta(minutes=60)).time()
    agendas = AGENDAS.get(c.name, ['%sの活動報告' % c.name, '年間活動計画の進捗確認', 'マニュアル改訂について', '研修計画について'])
    reports = REPORTS.get(c.name, [('前月の活動報告', '関連部署からの報告'), ('研修参加状況の報告', '外部情報の共有')])
    past = [d for d in dates if d < today]
    for i, d in enumerate(dates):
        a1 = agendas[i % len(agendas)]
        a2 = agendas[(i + 1) % len(agendas)]
        status = '開催済' if d < today else '予定'
        if d < today and c.name == '褥瘡対策委員会' and i == 2:
            status = '中止'
        m = Meeting.create(committee=c, date=d, start_time=st, end_time=et, location=c.default_location,
                           status=status, agenda='- %s\n- %s' % (a1, a2), facilitator=chair, recorder=sec,
                           created_by=sec, notice_sent_at=now() if d >= today else None)
        if status != '開催済':
            continue
        present, absent = [], []
        for cm in members:
            r = rnd.random()
            stt = '出席' if r < 0.78 else ('欠席' if r < 0.9 else ('遅刻' if r < 0.95 else '代理出席'))
            if cm.staff.name == '吉岡 茜' and r < 0.35:
                stt = '欠席'
            Attendance.create(meeting=m, staff=cm.staff, member_role=cm.role, status=stt,
                              proxy_name=(cm.staff.dept_name + ' 副責任者') if stt == '代理出席' else '')
            (absent if stt == '欠席' else present).append(cm.staff.name)
        rp = reports[i % len(reports)]
        body = MINUTES_BODY.format(title='第%d回 %s' % (i + 1, c.name), date='%d年%d月%d日 %s〜' % (d.year, d.month, d.day, st.strftime('%H:%M')),
                                   loc=c.default_location, present='、'.join(present), absent='、'.join(absent) or 'なし',
                                   report1=rp[0], report2=rp[1], agenda1=a1, agenda2=a2,
                                   next='%d月' % ((d.month % 12) + 1))
        is_last = (d == past[-1])
        is_second_last = len(past) > 1 and d == past[-2]
        if is_last:
            status_mn = 'draft' if c.id % 3 == 0 else 'pending'
            if c.name == '医療安全管理委員会':
                status_mn = 'pending'
        elif is_second_last and c.name == '院内感染対策委員会':
            status_mn = 'returned'
        else:
            status_mn = 'approved'
        mn = Minutes.create(meeting=m, body=body, status=status_mn, author=sec, updated_by=sec, revision=2,
                            updated_at=datetime.datetime.combine(d + datetime.timedelta(days=3), datetime.time(10, 0)))
        MinutesHistory.create(minutes=mn, revision=1, body=body, action='作成', staff=sec,
                              created_at=datetime.datetime.combine(d + datetime.timedelta(days=2), datetime.time(9, 0)))
        if status_mn in ('pending', 'approved', 'returned'):
            mn.submitted_by = sec
            mn.submitted_at = datetime.datetime.combine(d + datetime.timedelta(days=3), datetime.time(11, 0))
            MinutesHistory.create(minutes=mn, revision=2, body=body, action='承認依頼', staff=sec, created_at=mn.submitted_at)
        if status_mn == 'approved':
            mn.approved_by = chair
            mn.approved_at = datetime.datetime.combine(d + datetime.timedelta(days=6), datetime.time(15, 0))
            MinutesHistory.create(minutes=mn, revision=2, body=body, action='承認', staff=chair, created_at=mn.approved_at)
        if status_mn == 'returned':
            mn.return_comment = '審議事項2の担当部署と期限を明記してください。'
            MinutesHistory.create(minutes=mn, revision=2, body=body, action='差戻し', staff=chair,
                                  comment=mn.return_comment,
                                  created_at=datetime.datetime.combine(d + datetime.timedelta(days=5), datetime.time(9, 30)))
        mn.save()
        Decision.create(meeting=m, content='%sについて原案のとおり承認' % a1.replace('について', ''), sort_order=1)
        Decision.create(meeting=m, content='%sについて担当部署で具体案を作成し次回報告' % a2.replace('について', ''), sort_order=2)
        assignee = rnd.choice(members).staff
        due = d + datetime.timedelta(days=rnd.choice([14, 21, 30, 45]))
        tstatus = '完了' if due < today - datetime.timedelta(days=20) and rnd.random() < 0.8 else rnd.choice(['未着手', '対応中', '対応中'])
        t = Task.create(committee=c, meeting=m, title=a2.replace('について', '') + 'の具体案作成', assignee=assignee,
                        detail='第%d回委員会の決定事項。関係部署と調整のうえ、次回委員会で報告する。' % (i + 1),
                        due_date=due, status=tstatus, priority=rnd.choice(['高', '中', '中', '低']),
                        created_by=sec, completed_at=now() if tstatus == '完了' else None)
    # 一般職員デモ用に必ず担当タスクを持たせる
    if c.name == '医療安全管理委員会':
        nurse = staff['吉岡 茜']
        Task.create(committee=c, title='病棟の転倒転落アセスメント実施率の集計', assignee=nurse,
                    detail='3階東病棟の9月分アセスメントシート実施率を集計し、医療安全管理室へ提出。',
                    due_date=today - datetime.timedelta(days=3), status='対応中', priority='高', created_by=jimu,
                    progress_note='[%s 吉岡 茜] 8割まで集計済み' % (today - datetime.timedelta(days=5)).strftime('%Y/%m/%d'))
        Task.create(committee=c, title='医療安全研修の受講案内（病棟内周知）', assignee=nurse,
                    detail='e-ラーニングの受講期限を病棟内に周知する。', due_date=today + datetime.timedelta(days=5),
                    status='未着手', priority='中', created_by=jimu)
    planner.renumber(c, fy)
