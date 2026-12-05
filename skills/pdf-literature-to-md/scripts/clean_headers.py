# -*- coding: utf-8 -*-
"""
MinerU Markdown 后处理：清除每页顶部/底部重复出现的页眉、页脚、页码残留。
策略保守：只处理"页面边界区域"（每页前4块、后3块）中、跨多页重复出现的短文本块。
不会改动标题(#)、图片占位、表格、正文长段落。
"""
import re, sys, os, json, difflib, argparse

PAGE_RE = re.compile(r'^\s*<!--\s*page\s+(\d+)\s+of\s+(\d+)\s*-->', re.I)
FOOTNOTE_RE = re.compile(r'class="docvortex-page-footnote"')

HEAD_ZONE = 4      # 页面顶部候选块数
TAIL_ZONE = 3      # 页面底部候选块数
MIN_STRONG = 2.0   # 长度上限倍数


def strip_md(s):
    s = re.sub(r'<[^>]+>', ' ', s)
    s = re.sub(r'!\[[^\]]*\]\([^)]*\)', ' ', s)
    s = re.sub(r'\[[^\]]*\]\([^)]*\)', ' ', s)
    s = re.sub(r'[*_`#>|]', ' ', s)
    s = re.sub(r'\\[a-zA-Z]+', ' ', s)
    return re.sub(r'\s+', ' ', s).strip()


def sig(s):
    """把文本压成形状签名：数字->0，小写字母->a，中日韩字符保留，其余丢弃。"""
    n = strip_md(s).lower()
    out = []
    for ch in n:
        if ch.isdigit():
            out.append('0')
        elif 'a' <= ch <= 'z':
            out.append('a')
        elif ch.isalpha():
            out.append(ch)
        elif ch == ' ':
            out.append(' ')
    return re.sub(r' +', ' ', ''.join(out)).strip()


def digit_ratio(s):
    n = re.sub(r'\s+', '', strip_md(s))
    if not n:
        return 0.0
    return sum(ch.isdigit() for ch in n) / len(n)


def is_protected(block):
    t = block["text"].lstrip()
    if t.startswith('#') or t.startswith('![') or t.startswith('<table') or t.startswith('|'):
        return True
    if FOOTNOTE_RE.search(t):
        return True
    return False


def parse(text):
    lines = text.split('\n')
    pages = []
    cur = None
    for ln in lines:
        if PAGE_RE.match(ln):
            cur = {"marker": ln.strip(), "lines": []}
            pages.append(cur)
            continue
        if cur is None:
            cur = {"marker": None, "lines": []}
            pages.append(cur)
        cur["lines"].append(ln)
    # 分块
    for p in pages:
        blocks = []
        buf = []
        for ln in p["lines"]:
            if ln.strip() == '':
                if buf:
                    blocks.append(buf)
                    buf = []
                blocks.append(None)  # 空行分隔
            else:
                buf.append(ln.rstrip())
        if buf:
            blocks.append(buf)
        real = [b for b in blocks if b is not None]
        p["blocks"] = real
        p["text"] = '\n'.join(real[0]) if False else None
        p["block_texts"] = [('\n'.join(b)).strip() for b in real]
    return pages


def build_candidates(pages):
    cands = []
    for pi, p in enumerate(pages):
        bt = p["block_texts"]
        n = len(bt)
        if n == 0:
            continue
        head_idx = list(range(min(HEAD_ZONE, n)))
        tail_idx = list(range(max(0, n - TAIL_ZONE), n))
        for zone, idxs in (("head", head_idx), ("tail", tail_idx)):
            for bi in idxs:
                txt = bt[bi]
                if not txt or is_protected_text(txt):
                    continue
                if len(txt) > 160:      # 只考虑短块（页眉/页脚/页码）
                    continue
                s = sig(txt)
                if not s:
                    continue
                cands.append({
                    "page": pi, "block": bi, "zone": zone, "text": txt,
                    "sig": s, "len": len(strip_md(txt)), "digitr": digit_ratio(txt)
                })
    return cands


def is_protected_text(t):
    t = t.lstrip()
    if t.startswith('#') or t.startswith('![') or t.startswith('<table') or t.startswith('|'):
        return True
    if FOOTNOTE_RE.search(t):
        return True
    return False


def similar(a, b):
    # 廉价守卫前置（与原逻辑同为 AND 条件，结果不变，仅避免无谓的 SequenceMatcher）
    if a["zone"] != b["zone"]:
        return False
    if abs(a["len"] - b["len"]) > max(6, 0.5 * max(a["len"], b["len"])):
        return False
    sa, sb = a["sig"], b["sig"]
    ratio = difflib.SequenceMatcher(None, sa, sb).ratio()
    thr = 0.70 if max(a["len"], b["len"]) <= 30 else 0.88
    # 纯数字/符号残片（OCR 页码）放宽
    if a["digitr"] >= 0.6 and b["digitr"] >= 0.6:
        thr = 0.55
    return ratio >= thr


def cluster(cands):
    # 1) 按 (zone, sig) 把完全相同的候选折叠成节点（图等价：同签名节点内部天然连通）
    node_of = {}
    members = []      # members[k] = 该节点包含的候选下标
    reps = []         # 节点代表候选
    node_pages = []   # 节点涉及的页集合
    for idx, c in enumerate(cands):
        key = (c["zone"], c["sig"])
        if key in node_of:
            k = node_of[key]
            members[k].append(idx)
            node_pages[k].add(c["page"])
        else:
            k = len(members)
            node_of[key] = k
            members.append([idx])
            reps.append(c)
            node_pages.append({c["page"]})

    K = len(members)
    parent = list(range(K))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(x, y):
        rx, ry = find(x), find(y)
        if rx != ry:
            parent[ry] = rx

    # 2) 节点之间用代表做模糊比较；同页守卫：仅当两节点都只出现在同一单页时才跳过
    for i in range(K):
        for j in range(i + 1, K):
            pi, pj = node_pages[i], node_pages[j]
            if len(pi) == 1 and len(pj) == 1 and pi == pj:
                continue
            if similar(reps[i], reps[j]):
                union(i, j)

    # 3) 把节点连通分量展开回候选下标
    node_groups = {}
    for k in range(K):
        node_groups.setdefault(find(k), []).extend(members[k])
    return [g for g in node_groups.values() if len(g) >= 2]


def decide(pages, groups):
    npages = len(pages)
    need = max(3, int(round(npages * 0.40)))
    removes = []
    for g in groups:
        members = [cands_ref[i] for i in g]
        pset = set(m["page"] for m in members)
        if len(pset) < min(npages, need):
            continue
        # 纯数字残片规则：digit 占比高且短，出现在多数页，视为页码/扫描噪声
        med_text = members[0]["text"]
        removes.append({
            "zone": members[0]["zone"],
            "pages": sorted(pset),
            "page_count": len(pset),
            "sample": med_text,
            "members": members,
        })
    return removes


def render(pages, removes):
    drop = set()
    for r in removes:
        for m in r["members"]:
            drop.add((m["page"], m["block"]))
    out_lines = []
    for pi, p in enumerate(pages):
        if p["marker"]:
            out_lines.append(p["marker"])
            out_lines.append('')
        for bi, b in enumerate(p["blocks"]):
            if (pi, bi) in drop:
                continue
            out_lines.append('\n'.join(b))
            out_lines.append('')
    txt = '\n'.join(out_lines)
    txt = re.sub(r'\n{3,}', '\n\n', txt).strip() + '\n'
    return txt, drop


def write_audit(path, rep, removes, npages):
    L = []
    L.append('# 页眉/页脚清理审计：' + rep["file"])
    L.append('')
    L.append('- 总页数：{}'.format(npages))
    L.append('- 清理前文本块：{}'.format(rep["blocks_before"]))
    L.append('- 移除文本块：{}'.format(rep["blocks_removed"]))
    L.append('- 判定规则：只处理每页顶部4块/底部3块中、跨≥40%页面重复出现的短块（≤160字符）')
    L.append('')
    for i, r in enumerate(sorted(removes, key=lambda x: -x["page_count"]), 1):
        zone = '页首' if r["zone"] == 'head' else '页尾'
        L.append('## 组{}：{} · 出现于 {} 页'.format(i, zone, r["page_count"]))
        L.append('')
        L.append('样例：`{}`'.format(r["sample"].replace('\n', ' ').strip()[:200]))
        L.append('')
        L.append('覆盖页码：' + ', '.join(str(p + 1) for p in r["pages"]))
        L.append('')
    with open(path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(L) + '\n')


URL_RE = re.compile(r'(https?://[^\s<）)】]+|www\.[^\s<）)】]+|doi\.org/[^\s<）)】]+|\b10\.\d{4,}/[^\s<）)】]+)', re.I)
PAGENO_RE = re.compile(r'(?<![\d.])(\d{1,4})\s*(?:of|/)\s*(\d{1,4})(?![\d.])', re.I)


def url_key(t):
    m = URL_RE.search(t)
    if not m:
        return None
    u = m.group(1).lower().rstrip('.,;')
    u = re.sub(r'^https?://', '', u)
    u = u.split('/')[0]
    return u


def page_marker_key(t, npages):
    for m in PAGENO_RE.finditer(t):
        a, b = int(m.group(1)), int(m.group(2))
        if b == npages or (abs(b - npages) <= 2 and a <= npages):
            return 'pageno'
    return None


def special_rule(pages, already_dropped):
    """补充规则：页脚中的 URL/DOI 模板、'N of M' 页码模板。"""
    npages = len(pages)
    need = max(3, int(round(npages * 0.30)))
    url_hits = {}
    pn_hits = []
    for pi, p in enumerate(pages):
        bt = p["block_texts"]
        n = len(bt)
        if not n:
            continue
        idxs = list(range(min(HEAD_ZONE + 2, n))) + list(range(max(0, n - TAIL_ZONE), n))
        for bi in set(idxs):
            txt = bt[bi]
            if not txt or is_protected_text(txt) or len(txt) > 200:
                continue
            if (pi, bi) in already_dropped:
                continue
            k = url_key(txt)
            if k:
                url_hits.setdefault(k, []).append((pi, bi, txt))
            pm = page_marker_key(txt, npages)
            if pm:
                pn_hits.append((pi, bi, txt))
    extra = []
    for k, items in url_hits.items():
        if len(set(i[0] for i in items)) >= min(npages, need):
            extra.append({"zone": "tail", "pages": sorted(set(i[0] for i in items)),
                          "page_count": len(set(i[0] for i in items)),
                          "sample": items[0][2], "members": [{"page": i[0], "block": i[1], "zone": "tail", "text": i[2]} for i in items]})
    if len(set(i[0] for i in pn_hits)) >= min(npages, need):
        extra.append({"zone": "tail", "pages": sorted(set(i[0] for i in pn_hits)),
                      "page_count": len(set(i[0] for i in pn_hits)),
                      "sample": pn_hits[0][2], "members": [{"page": i[0], "block": i[1], "zone": "tail", "text": i[2]} for i in pn_hits]})
    return extra


ROMAN_RE = re.compile(r'^[IVXLCDM]{1,6}$')
CITE_RE = re.compile(r'\bVol\.?\s*\d+.*\bNo\.?\s*\d+|\bNo\.?\s*\d+.*\bpp\.?\s*\d|\be\d{6,}')


def boundary_noise_rule(pages, already_dropped):
    """页面边界处的独立装饰块：纯罗马数字（I/II/III 运行标记）、期刊刊头引文行。"""
    found = []
    for pi, p in enumerate(pages):
        bt = p["block_texts"]
        n = len(bt)
        if not n:
            continue
        idxs = list(range(min(HEAD_ZONE + 2, n))) + list(range(max(0, n - TAIL_ZONE), n))
        for bi in set(idxs):
            if (pi, bi) in already_dropped:
                continue
            txt = bt[bi]
            if not txt or is_protected_text(txt) or len(txt) > 120:
                continue
            t = txt.strip()
            if ROMAN_RE.fullmatch(t) or CITE_RE.search(t):
                found.append({"zone": "tail", "pages": [pi], "page_count": 1,
                              "sample": txt, "members": [{"page": pi, "block": bi, "zone": "tail", "text": txt}]})
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('src')
    ap.add_argument('-o', '--out')
    ap.add_argument('-r', '--report')
    args = ap.parse_args()

    with open(args.src, 'r', encoding='utf-8') as f:
        raw = f.read()
    pages = parse(raw)
    global cands_ref
    cands_ref = build_candidates(pages)
    groups = cluster(cands_ref)
    removes = decide(pages, groups)
    pre_drop = set()
    for r in removes:
        for m in r["members"]:
            pre_drop.add((m["page"], m["block"]))
    sp = special_rule(pages, pre_drop)
    removes += sp
    for r in sp:
        for m in r["members"]:
            pre_drop.add((m["page"], m["block"]))
    removes += boundary_noise_rule(pages, pre_drop)
    cleaned, drop = render(pages, removes)

    out = args.out or os.path.splitext(args.src)[0] + '.cleaned.md'
    with open(out, 'w', encoding='utf-8') as f:
        f.write(cleaned)

    rep = {
        "file": os.path.basename(args.src),
        "pages": len(pages),
        "blocks_before": sum(len(p["blocks"]) for p in pages),
        "blocks_removed": len(drop),
        "patterns": [{
            "zone": r["zone"],
            "page_count": r["page_count"],
            "sample": r["sample"][:160],
            "pages": r["pages"][:40],
        } for r in sorted(removes, key=lambda x: -x["page_count"])]
    }
    if args.report:
        with open(args.report, 'w', encoding='utf-8') as f:
            json.dump(rep, f, ensure_ascii=False, indent=2)
        write_audit(os.path.splitext(args.report)[0] + '.audit.md', rep, removes, len(pages))
    print(json.dumps({k: rep[k] for k in ("file", "pages", "blocks_before", "blocks_removed")},
                     ensure_ascii=False))
    for r in rep["patterns"]:
        print('  [{}] {}页 → {!r}'.format(r["zone"], r["page_count"], r["sample"]))


if __name__ == '__main__':
    main()
