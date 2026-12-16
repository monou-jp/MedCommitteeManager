# -*- coding: utf-8 -*-
"""議事録用の軽量マークアップ（Markdown のごく一部）

対応記法:
  # 見出し / ## 見出し / ### 見出し
  - 箇条書き（・ も可）  1. 番号付き
  **太字**
  空行で段落区切り
すべて HTML エスケープしてから変換するので安全です。
"""
import re
from markupsafe import escape

_bold = re.compile(r'\*\*(.+?)\*\*')
_ol = re.compile(r'^(\d+)[.．)]\s*(.*)$')


def _inline(text):
    s = str(escape(text))
    return _bold.sub(r'<strong>\1</strong>', s)


def render_markup(src):
    lines = (src or '').replace('\r\n', '\n').replace('\r', '\n').split('\n')
    out = []
    para = []
    list_type = None

    def flush_para():
        if para:
            out.append('<p>' + '<br>'.join(_inline(l) for l in para) + '</p>')
            del para[:]

    def close_list():
        nonlocal list_type
        if list_type:
            out.append('</%s>' % list_type)
            list_type = None

    for raw in lines:
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped:
            flush_para()
            close_list()
            continue
        if stripped.startswith('#'):
            flush_para()
            close_list()
            level = len(stripped) - len(stripped.lstrip('#'))
            level = min(max(level, 1), 3) + 1  # h2〜h4
            out.append('<h%d>%s</h%d>' % (level, _inline(stripped.lstrip('#').strip()), level))
            continue
        if stripped.startswith(('- ', '・', '* ')) or stripped in ('-', '*'):
            flush_para()
            if list_type != 'ul':
                close_list()
                out.append('<ul>')
                list_type = 'ul'
            item = stripped[1:].strip() if stripped[0] in '-*・' else stripped
            out.append('<li>%s</li>' % _inline(item))
            continue
        m = _ol.match(stripped)
        if m:
            flush_para()
            if list_type != 'ol':
                close_list()
                out.append('<ol>')
                list_type = 'ol'
            out.append('<li>%s</li>' % _inline(m.group(2)))
            continue
        if list_type and raw.startswith(('  ', '\t', '　')):
            # 箇条書きの続き行
            if out and out[-1].endswith('</li>'):
                out[-1] = out[-1][:-5] + '<br>' + _inline(stripped) + '</li>'
                continue
        close_list()
        para.append(stripped)
    flush_para()
    close_list()
    return '\n'.join(out)
