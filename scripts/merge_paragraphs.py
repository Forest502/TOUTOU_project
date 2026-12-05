# -*- coding: utf-8 -*-
"""
段落合并后处理：修复 MinerU 输出中"同页内"和"跨页接缝处"被多余断开的句子。
保守策略：只合并两个连续的纯散文块；标题/图片/表格/公式/脚注/HTML/作者单位/关键词行全部保护。
英文：上一块无句末标点、下一块小写开头 → 合并（空格连接；连字符断词自动还原）。
中文：上一块以逗号/顿号/括号或连词助词等强承接结尾、下一块为正常中文 → 合并（无空格）。
跨页合并时，页码标记以内联 HTML 注释保留在接缝处，页码引用不丢。
"""
import re, os, json, argparse

PAGE_RE = re.compile(r'^<!-- page (\d+) of (\d+) -->$')
EN_TERM = set('.?!:;')
ZH_TERM = set('。！？：；…')
FIGLABEL_RE = re.compile(r'^\([a-z0-9]\)$')
AFFIL_RE = re.compile(r'^[a-z] [A-Z]')
ZH_LIST_RE = re.compile(r'^([（(]?\d|[一二三四五六七八九十]+、|[（(]?[a-zA-Z][.、)])')
ZH_CONT_END = ('，', '、', '（', '(', '和', '与', '及', '或', '在', '而', '且', '并',
               '从', '对', '将', '把', '被', '使', '为', '以', '由', '向', '的', '了',
               '是', '中', '等', '其', '之', '可', '也', '就', '都', '还', '又', '再',
               '能', '会', '要', '应', '需', '该', '此', '更', '最', '越', '因', '前',
               '后', '内', '间', '上', '下', '者', '所', '一')


def is_protected(text):
    t = text.strip()
    if not t:
        return True
    if t.startswith('#') or t.startswith('!['):
        return True
    if t.startswith('<'):            # 表格、脚注 span 及一切 HTML
        return True
    if t.startswith('|'):           # Markdown 表格
        return True
    if t.startswith('$$') or t.endswith('$$') or '\n$$' in t:
        return True
    if FIGLABEL_RE.fullmatch(t):
        return True
    if AFFIL_RE.match(t):
        return True
    if ' | ' in t:                  # 关键词行
        return True
    if t.startswith('式中'):
        return True
    if '——' in t:                   # 变量定义列表
        return True
    if re.fullmatch(r'[IVXLCDM]{1,6}', t):   # 罗马数字运行标记
        return True
    if re.search(r'\bVol\.?\s*\d+.*\bNo\.?\s*\d+|\be\d{6,}', t):  # 期刊刊头引文行
        return True
    return False


def lang_of(text):
    return 'zh' if re.search(r'[一-鿿]', text) else 'en'


def can_merge(a, b):
    """返回 (是否合并, 连接符)。"""
    if is_protected(a) or is_protected(b):
        return False, None
    la, lb = lang_of(a), lang_of(b)
    lang = 'zh' if 'zh' in (la, lb) else 'en'
    if lang == 'en':
        if a.rstrip()[-1:] in EN_TERM:
            return False, None
        if not re.match(r'^[a-z(]', b.lstrip()):
            return False, None
        if b.lstrip().startswith('where'):
            return False, None
        # 连字符断词：word-  + ord
        if a.rstrip().endswith('-'):
            return True, ''
        return True, ' '
    else:
        aa = a.rstrip()
        if aa[-1:] in ZH_TERM:
            return False, None
        if not aa.endswith(ZH_CONT_END):
            return False, None
        bb = b.lstrip()
        if ZH_LIST_RE.match(bb):
            return False, None
        if bb.startswith(('表', '图', '注', '式')):
            return False, None
        return True, ''


def parse_pages(text):
    """返回 [(marker_or_None, [block,...]), ...]，块为已 strip 的字符串。"""
    pages = []
    marker = None
    buf = []
    for ln in text.split('\n'):
        if PAGE_RE.match(ln.strip()):
            if marker is not None or buf:
                pages.append((marker, flush_blocks(buf)))
            marker = ln.strip()
            buf = []
            continue
        buf.append(ln)
    if marker is not None or buf:
        pages.append((marker, flush_blocks(buf)))
    return pages


def flush_blocks(lines):
    blocks, cur = [], []
    for ln in lines:
        if ln.strip() == '':
            if cur:
                blocks.append('\n'.join(cur).strip())
                cur = []
        else:
            cur.append(ln.rstrip())
    if cur:
        blocks.append('\n'.join(cur).strip())
    return [b for b in blocks if b]


def merge_all(pages):
    """把所有页的块展平成带页标记的序列，扫描合并。返回渲染行与审计。"""
    # 元素：('block', page_idx, block_idx, text) 或 ('marker', page_idx, marker)
    seq = []
    for pi, (marker, blocks) in enumerate(pages):
        if marker:
            seq.append(('marker', pi, marker))
        for bi, b in enumerate(blocks):
            seq.append(('block', pi, bi, b))

    # 从左到右合并连续 block；页码标记独立缓存，随下一个块流动
    merged = []
    pending_markers = []
    audits = []
    for item in seq:
        if item[0] == 'marker':
            pending_markers.append(item[2])
            continue
        btext = item[3]
        if not merged:
            merged.append({'text': btext, 'leading': list(pending_markers)})
            pending_markers = []
            continue
        cur = merged[-1]
        ok, sep = can_merge(cur['text'], btext)
        if ok:
            if pending_markers:
                seam = ' ' + ' '.join(pending_markers) + ' '
                if sep == '':
                    seam = seam.strip()
            else:
                seam = sep
            audits.append({
                'page': item[1] + 1,
                'left': cur['text'][-50:],
                'right': btext[:50],
                'cross': bool(pending_markers),
            })
            cur['text'] = cur['text'] + seam + btext
            pending_markers = []
        else:
            merged.append({'text': btext, 'leading': list(pending_markers)})
            pending_markers = []
    return merged, audits


def render(merged):
    out = []
    for m in merged:
        for mk in m.get('leading', []):
            out.append(mk)
            out.append('')
        if m['text']:
            out.append(m['text'].strip())
            out.append('')
    txt = '\n'.join(out)
    return re.sub(r'\n{3,}', '\n\n', txt).strip() + '\n'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('src')
    ap.add_argument('-o', '--out')
    ap.add_argument('-r', '--report')
    args = ap.parse_args()

    with open(args.src, 'r', encoding='utf-8') as f:
        text = f.read()
    pages = parse_pages(text)
    before = sum(len(p[1]) for p in pages)
    merged, audits = merge_all(pages)
    out_text = render(merged)

    out = args.out or os.path.splitext(args.src)[0] + '.merged.md'
    with open(out, 'w', encoding='utf-8') as f:
        f.write(out_text)

    rep = {
        'file': os.path.basename(args.src),
        'pages': len(pages),
        'blocks_before': before,
        'blocks_after': len([m for m in merged if m['text']]),
        'merge_count': len(audits),
        'cross_page_count': sum(1 for a in audits if a['cross']),
        'merges': audits,
    }
    if args.report:
        with open(args.report, 'w', encoding='utf-8') as f:
            json.dump(rep, f, ensure_ascii=False, indent=2)
    print('{}: {}页 {}块→{}块，合并{}处（跨页{}处）'.format(
        rep['file'], rep['pages'], rep['blocks_before'], rep['blocks_after'],
        rep['merge_count'], rep['cross_page_count']))
    for a in audits:
        tag = '跨页' if a['cross'] else '同页'
        print('  [p{} {}] ...{} || {}...'.format(a['page'], tag, a['left'][-30:], a['right'][:30]))


if __name__ == '__main__':
    main()
