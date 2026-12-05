# -*- coding: utf-8 -*-
"""
首页元信息归集：把第 1 页散落的作者单位、作者贡献、收稿/出版日期、资助、许可、
通信作者等元信息块剪切出来，统一移动到"关键词之后、正文之前"的一个带标记容器内。
仅处理第 1 页；找不到关键词/正文锚点时跳过，不改动文档。
"""
import re, os, json, argparse

FOOTNOTE_MARK = 'docvortex-page-footnote'
# 作者单位行：以单字母/上标符号开头，后接大写机构名
AFFIL_MARK_RE = re.compile(r'^[a-zªº*†‡§¶#¤] ?[A-Z]')
AFFIL_KW_RE = re.compile(
    r'\b(Department|University|Institute|School|College|Laborator\w*|Cent(?:er|re)|Academy|'
    r'Hospital|Faculty|Division|Observatory|Organization|Corporation|Campus|Station)\b', re.I)
# 纯文本元信息前缀
META_KW_RE = re.compile(
    r'^(Edited by|Editor|Received|Accepted|Communicated|Manuscript|Published|Funding|'
    r'Supported by|Acknowledg|Conflict|Data availability|Correspondence|Author contribution|'
    r'Competing|License|This article|This open|To whom|Email|Funded)', re.I)
# 关键词：带标签，或纯管道符短列表
KEYWORDS_LABEL_RE = re.compile(r'^(Keywords?|Key words|Index terms|关键词)', re.I)
# 正文起点：编号章节或常见正文章节名
BODY_HEAD_RE = re.compile(
    r'^#{1,6}\s*(?:\d+(?:\.\d+)*[ .)]?\s*)?'
    r'(Introduction|Background|Materials?|Methods?|Results?|Discussion|Conclusion|'
    r'引言|绪论|前言|研究背景|材料|方法|结果|讨论|结论)', re.I)
BODY_NUM_RE = re.compile(r'^#{1,6}\s*\d+(?:\.\d+)*[ .]')
ZIP_RE = re.compile(r'\b\d{4,6}[-\s]')


def is_footnote(b):
    return FOOTNOTE_MARK in b


def is_affiliation(b):
    if AFFIL_MARK_RE.match(b) and (AFFIL_KW_RE.search(b) or ZIP_RE.search(b)):
        return True
    # 单块内含多个单位标记（ª ... b ...）
    if AFFIL_KW_RE.search(b) and re.search(r'[ªº*†‡§¶]|[a-z](?=[A-Z])', b):
        return True
    return False


def is_meta_plain(b):
    return bool(META_KW_RE.match(b))


def is_keywords(b):
    if KEYWORDS_LABEL_RE.match(b):
        return True
    if len(b) < 140 and b.count(' | ') >= 2 and not b.startswith(('#', '![')):
        return True
    return False


def is_protected_other(b):
    return b.startswith(('#', '![', '|', '<table'))


def find_anchor(blocks):
    kw = None
    for i, b in enumerate(blocks):
        if is_keywords(b):
            kw = i
            break
    body = None
    start = (kw + 1) if kw is not None else 0
    for i in range(start, len(blocks)):
        if BODY_HEAD_RE.match(blocks[i]) or BODY_NUM_RE.match(blocks[i]):
            body = i
            break
    if body is not None:
        return body, 'body'
    if kw is not None:
        return kw + 1, 'keywords'
    return None, None


def collect(blocks):
    meta_idx = []
    for i, b in enumerate(blocks):
        if is_footnote(b) or is_affiliation(b) or is_meta_plain(b):
            meta_idx.append(i)
    return meta_idx


def build_container(meta_blocks):
    L = ['<!-- 首页元信息归集开始：作者单位/作者贡献/收稿出版日期/资助许可等，非正文 -->',
         '**【元信息】作者单位、作者贡献、出版与资助（归集自首页）**',
         '']
    L.extend(meta_blocks)
    L.append('<!-- 首页元信息归集结束 -->')
    return L


def process(text):
    pages = re.split(r'(<!-- page \d+ of \d+ -->)', text)
    # pages: [前导, marker1, content1, marker2, content2 ...]
    if len(pages) < 3:
        return None, None
    marker1 = pages[1]
    content1 = pages[2]
    raw_blocks = [b.strip() for b in content1.split('\n\n') if b.strip()]
    anchor, atype = find_anchor(raw_blocks)
    if anchor is None:
        return None, None
    meta_idx = collect(raw_blocks)
    if not meta_idx:
        return None, None
    meta_set = set(meta_idx)
    meta_blocks = [raw_blocks[i] for i in meta_idx]
    keep_blocks = [b for i, b in enumerate(raw_blocks) if i not in meta_set]
    # 锚点在删除后需要重算：基于保留块重新定位
    keep_anchor, keep_type = find_anchor(keep_blocks)
    if keep_anchor is None:
        keep_anchor = min(anchor, len(keep_blocks))
    container = build_container(meta_blocks)
    new_p1 = keep_blocks[:keep_anchor] + container + keep_blocks[keep_anchor:]
    pages[2] = '\n\n' + '\n\n'.join(new_p1) + '\n\n'
    new_text = ''.join(pages)
    new_text = re.sub(r'\n{3,}', '\n\n', new_text).strip() + '\n'
    report = {
        'anchor': atype,
        'moved_count': len(meta_blocks),
        'moved': [b[:120].replace('\n', ' ') for b in meta_blocks],
    }
    return new_text, report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('src')
    ap.add_argument('-o', '--out')
    ap.add_argument('-r', '--report')
    args = ap.parse_args()
    text = open(args.src, encoding='utf-8').read()
    new_text, rep = process(text)
    if new_text is None:
        print('{}: 未发现可归集的首页元信息/锚点，跳过。'.format(os.path.basename(args.src)))
        if args.out:
            open(args.out, 'w', encoding='utf-8').write(text)
        return
    out = args.out or os.path.splitext(args.src)[0] + '.relocated.md'
    open(out, 'w', encoding='utf-8').write(new_text)
    if args.report:
        json.dump(rep, open(args.report, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
    print('{}: 锚点={}，归集移动 {} 个块'.format(os.path.basename(args.src), rep['anchor'], rep['moved_count']))
    for m in rep['moved']:
        print('   -', m)


if __name__ == '__main__':
    main()
