# -*- coding: utf-8 -*-
"""
取图小工具：从 PDF 导出整页或指定图块为 PNG，供多模态模型阅读。
三种模式：
  1) 整页：   --page 4
  2) 按块裁剪：--block "page:4/block:2"  （对应 md 占位符，自动读取 MinerU 解析 JSON 的 bbox）
  3) 按图号：  --figure "Fig. 3" --md 文献.md  （定位图注所在页，导出整页）
"""
import re, os, glob, json, argparse
import pymupdf

PAGE_MARK_RE = re.compile(r'<!-- page (\d+) of \d+ -->')
BLOCK_RE = re.compile(r'page:(\d+)/block:(\d+)')
DOCID_RE = re.compile(r'doc:([0-9a-f]+)')


def find_mineru_json(docid, mineru_home):
    prefix = os.path.join(mineru_home, 'doclib', 'parsed', docid[:2], docid)
    hits = glob.glob(os.path.join(prefix + '*', 'basic', '*.json'))
    if hits:
        return hits[0]
    allj = glob.glob(os.path.join(mineru_home, 'doclib', 'parsed', '**', 'basic', '*.json'), recursive=True)
    for j in allj:
        if docid in j:
            return j
    return None


def render_full_page(doc, page_no, dpi, outdir, tag=''):
    page = doc[page_no - 1]
    pix = page.get_pixmap(dpi=dpi)
    name = '{}_p{}{}.png'.format(_stem(doc), page_no, ('_' + tag) if tag else '')
    path = os.path.join(outdir, name)
    pix.save(path)
    return path


def render_block(doc, page_no, block_index, mineru_json, md_text, dpi, outdir, pad=0.012):
    data = json.load(open(mineru_json, encoding='utf-8'))
    # 该页在 md 中的图片占位符顺序，确定目标是第几个图
    placeholders = re.findall(r'page:(\d+)/block:(\d+)', md_text)
    ordinal = None
    k = 0
    for pg, bk in placeholders:
        if int(pg) == page_no:
            k += 1
            if int(bk) == block_index:
                ordinal = k
    images = sorted((b for b in data['pages'][page_no - 1]['blocks'] if b.get('type') == 'image'),
                    key=lambda b: (b['bbox'][1], b['bbox'][0]))
    if not images:
        raise RuntimeError('JSON 第 {} 页无 image 块'.format(page_no))
    if ordinal is None or ordinal > len(images):
        ordinal = min(ordinal or 1, len(images))
    target = images[ordinal - 1]
    x0, y0, x1, y1 = target['bbox']
    page = doc[page_no - 1]
    r = page.rect
    x0 = max(0.0, x0 - pad); y0 = max(0.0, y0 - pad)
    x1 = min(1.0, x1 + pad); y1 = min(1.0, y1 + pad)
    clip = pymupdf.Rect(x0 * r.width, y0 * r.height, x1 * r.width, y1 * r.height)
    pix = page.get_pixmap(dpi=dpi, clip=clip)
    name = '{}_p{}_b{}.png'.format(_stem(doc), page_no, block_index)
    path = os.path.join(outdir, name)
    pix.save(path)
    return path


def locate_figure(md_text, figure):
    """返回图注所在页码（1-based）；优先匹配行首图注，其次正文引用。"""
    num = figure.strip().lstrip('Fifg.图 ')
    caption_re = re.compile(r'^\**\s*(?:Fig(?:ure)?\.?\s*|图\s*)' + re.escape(num) + r'\b', re.I)
    mention_re = re.compile(r'(?:Fig(?:ure)?\.?\s*|图\s*)' + re.escape(num) + r'\b', re.I)
    cur_page = 1
    first_mention = None
    for line in md_text.split('\n'):
        m = PAGE_MARK_RE.search(line)
        if m:
            cur_page = int(m.group(1))
            continue
        if caption_re.match(line.strip()):
            return cur_page
        if first_mention is None and mention_re.search(line):
            first_mention = cur_page
    return first_mention


def _stem(doc):
    return os.path.splitext(os.path.basename(doc.name))[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('pdf')
    ap.add_argument('--md', help='该 PDF 对应的 Markdown（按图号模式或自动定位 JSON 时使用）')
    ap.add_argument('--page', type=int)
    ap.add_argument('--block', help='形如 page:4/block:2')
    ap.add_argument('--figure', help='形如 Fig.3')
    ap.add_argument('--outdir', default='.')
    ap.add_argument('--dpi', type=int, default=200)
    ap.add_argument('--mineru-home', default=os.environ.get('MINERU_HOME') or os.path.expanduser('~/.mineru'))
    args = ap.parse_args()

    os.makedirs(args.outdir, exist_ok=True)
    doc = pymupdf.open(args.pdf)
    outputs = []

    md_text = open(args.md, encoding='utf-8').read() if args.md else None
    if args.block:
        m = BLOCK_RE.search(args.block)
        page_no, block_index = int(m.group(1)), int(m.group(2))
        dm = DOCID_RE.search(md_text or '')
        if not dm:
            raise SystemExit('需要 --md 以读取占位符中的 doc id')
        jpath = find_mineru_json(dm.group(1), args.mineru_home)
        if not jpath:
            raise SystemExit('未找到 MinerU 解析 JSON')
        outputs.append(render_block(doc, page_no, block_index, jpath, md_text, args.dpi, args.outdir))
    elif args.figure:
        if not md_text:
            raise SystemExit('按图号定位需要 --md')
        page_no = locate_figure(md_text, args.figure)
        if not page_no:
            raise SystemExit('未在 md 中找到图号 ' + args.figure)
        outputs.append(render_full_page(doc, page_no, args.dpi, args.outdir, tag='fig'))
    elif args.page:
        outputs.append(render_full_page(doc, args.page, args.dpi, args.outdir))
    else:
        raise SystemExit('请指定 --page / --block / --figure 之一')

    for o in outputs:
        print(o)


if __name__ == '__main__':
    main()
