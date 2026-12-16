/* MedCommittee Manager — 依存ライブラリなしの小さなスクリプト（CSP: script-src 'self'） */
(function () {
  'use strict';
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };

  // モバイルのナビ開閉
  $$('[data-nav-toggle]').forEach(function (b) {
    b.addEventListener('click', function () { document.body.classList.toggle('nav-open'); });
  });
  document.addEventListener('click', function (e) {
    if (document.body.classList.contains('nav-open') && !e.target.closest('.sidebar') && !e.target.closest('[data-nav-toggle]')) {
      document.body.classList.remove('nav-open');
    }
  });

  // ダイアログ
  $$('[data-open]').forEach(function (b) {
    b.addEventListener('click', function (e) {
      e.preventDefault();
      var d = document.getElementById(b.getAttribute('data-open'));
      if (!d) return;
      // data-fill-* 属性でフォームに値を流し込む（編集ダイアログ用）
      Array.prototype.forEach.call(b.attributes, function (a) {
        if (a.name.indexOf('data-fill-') === 0) {
          var f = d.querySelector('[name="' + a.name.slice(10) + '"]');
          if (f) { if (f.type === 'checkbox') { f.checked = a.value === '1'; } else { f.value = a.value; } }
        }
      });
      var act = b.getAttribute('data-action');
      if (act) {
        var fm = d.querySelector('form'); if (fm) fm.setAttribute('action', act);
        $$('[data-delete-member],[data-delete-action]', d).forEach(function (del) {
          del.setAttribute('formaction', act.replace(/\/edit$/, '/delete'));
        });
      }
      if (d.showModal) d.showModal(); else d.setAttribute('open', '');
      var first = d.querySelector('input:not([type=hidden]),select,textarea');
      if (first) first.focus();
    });
  });
  $$('[data-close]').forEach(function (b) {
    b.addEventListener('click', function () { var d = b.closest('dialog'); if (d) d.close(); });
  });
  $$('dialog').forEach(function (d) {
    d.addEventListener('click', function (e) { if (e.target === d) d.close(); });
  });

  // 確認付きフォーム
  $$('form[data-confirm]').forEach(function (f) {
    f.addEventListener('submit', function (e) {
      if (!window.confirm(f.getAttribute('data-confirm'))) e.preventDefault();
    });
  });
  // 削除ボタン（ダイアログ内）の確認
  $$('[data-delete-member],[data-delete-action]').forEach(function (b) {
    b.addEventListener('click', function (e) {
      if (!window.confirm('削除します。よろしいですか？')) e.preventDefault();
    });
  });
  $$('[data-confirm-submit]').forEach(function (b) {
    b.addEventListener('click', function (e) {
      if (!window.confirm('保存して承認者に承認を依頼します。承認待ちの間は編集できません。よろしいですか？')) e.preventDefault();
    });
  });
  // 自動送信（ステータス変更など）
  $$('[data-autosubmit]').forEach(function (el) {
    el.addEventListener('change', function () { el.form.submit(); });
  });

  // 出席：一括設定
  $$('[data-att-all]').forEach(function (b) {
    b.addEventListener('click', function () {
      var v = b.getAttribute('data-att-all');
      $$('.att-opts input[value="' + v + '"]').forEach(function (r) { r.checked = true; });
      updateAttCount();
    });
  });
  function updateAttCount() {
    var box = $('#att-count');
    if (!box) return;
    var rows = $$('.att-row');
    var on = 0, total = 0;
    rows.forEach(function (row) {
      var c = row.querySelector('input[type=radio]:checked');
      if (row.getAttribute('data-member') === '1') {
        total++;
        if (c && c.value !== '欠席') on++;
      }
    });
    box.textContent = on + ' / ' + total + ' 名（' + (total ? Math.round(on * 100 / total) : 0) + '%）';
  }
  $$('.att-opts input').forEach(function (r) { r.addEventListener('change', updateAttCount); });
  updateAttCount();

  // 議事録エディタ：テンプレート差し込み・未保存警告
  var editor = $('textarea.editor');
  if (editor) {
    var dirty = false;
    editor.addEventListener('input', function () { dirty = true; });
    $$('[data-insert]').forEach(function (b) {
      b.addEventListener('click', function () {
        var src = document.getElementById(b.getAttribute('data-insert'));
        if (!src) return;
        var text = src.value || src.textContent;
        if (editor.value.trim() && !window.confirm('現在の本文の末尾に追加します。よろしいですか？')) return;
        editor.value = (editor.value.trim() ? editor.value.replace(/\s+$/, '') + '\n\n' : '') + text;
        dirty = true;
        editor.focus();
      });
    });
    var ef = editor.form;
    if (ef) ef.addEventListener('submit', function () { dirty = false; });
    window.addEventListener('beforeunload', function (e) {
      if (dirty) { e.preventDefault(); e.returnValue = ''; }
    });
    // Ctrl/Cmd+S で下書き保存
    editor.addEventListener('keydown', function (e) {
      if ((e.ctrlKey || e.metaKey) && e.key === 's') {
        e.preventDefault();
        var btn = ef && ef.querySelector('[data-save]');
        if (btn) btn.click();
      }
    });
  }

  // コピー
  $$('[data-copy]').forEach(function (b) {
    b.addEventListener('click', function () {
      var t = document.getElementById(b.getAttribute('data-copy'));
      if (!t) return;
      t.select();
      try { document.execCommand('copy'); b.textContent = 'コピーしました'; } catch (e) { /* noop */ }
    });
  });

  // 印刷
  $$('[data-print]').forEach(function (b) {
    b.addEventListener('click', function () { window.print(); });
  });

  // 年間計画：パターンに応じて入力欄を切替
  var pat = $('#plan-pattern');
  if (pat) {
    var sync = function () {
      $$('[data-pattern]').forEach(function (el) {
        el.classList.toggle('hidden', el.getAttribute('data-pattern') !== pat.value);
      });
    };
    pat.addEventListener('change', sync);
    sync();
  }
  // チェックボックス全選択
  $$('[data-check-all]').forEach(function (c) {
    c.addEventListener('change', function () {
      $$('input[name="' + c.getAttribute('data-check-all') + '"]').forEach(function (x) { x.checked = c.checked; });
    });
  });

  // デモアカウントのワンクリック入力
  $$('[data-demo-user]').forEach(function (b) {
    b.addEventListener('click', function () {
      $('#username').value = b.getAttribute('data-demo-user');
      $('#password').value = b.getAttribute('data-demo-pass');
      $('#username').form.submit();
    });
  });

  // フラッシュメッセージを数秒後に薄く
  $$('.alert[data-auto]').forEach(function (a) {
    setTimeout(function () { a.style.transition = 'opacity .6s'; a.style.opacity = '0'; setTimeout(function () { a.remove(); }, 700); }, 5000);
  });
})();
