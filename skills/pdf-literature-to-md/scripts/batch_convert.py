# -*- coding: utf-8 -*-
"""
批量管线：MinerU basic 解析 → 页眉清理 → 段落合并 → 首页元信息归集。
- 递归枚举源目录全部 PDF，按相同相对路径镜像输出 .md 到目标目录。
- 串行执行（解析服务器并发=1，避免内存争用）；已完成的目标文件自动跳过，可断点续跑。
- 每个文件的阶段审计写入目标目录下的 _reports/，不污染镜像树。
- 结束后（或 --check-only）做齐全性核对，输出清单与汇总。
"""
import os, sys, json, time, argparse, subprocess, tempfile, shutil, urllib.request, threading

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SRC = os.environ.get('PDF2MD_SRC', '')
DEFAULT_DST = os.environ.get('PDF2MD_DST', '')
DEFAULT_HOME = os.environ.get('MINERU_HOME') or os.path.expanduser('~/.mineru')
DEFAULT_MS_CACHE = os.environ.get('MODELSCOPE_CACHE') or os.path.expanduser('~/.modelscope')
TMP_ROOT = os.environ.get('PDF2MD_TMP') or os.path.join(tempfile.gettempdir(), 'pdf2md')
PARSE_PORT = 16580

# 等待期心跳与内存红线（见 SKILL「内存与负载约束」第 4、5 条）
HEARTBEAT_SEC = 30        # 等待期间每 30 秒输出一行心跳，便于区分“安静”与“卡死”
MEM_FLOOR_MB = 350        # 可用物理内存红线（MB）
MEM_FLOOR_HOLD = 60       # 连续低于红线多少秒才判定危险并中断


def server_healthy():
    try:
        with urllib.request.urlopen(
                'http://127.0.0.1:{}/v1/health'.format(PARSE_PORT), timeout=3) as r:
            return json.loads(r.read().decode('utf-8')).get('status') == 'ok'
    except Exception:
        return False


def kill_any_server():
    ps = r""" (Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
      Where-Object { $_.CommandLine -match 'api_server' }).ProcessId """
    r = subprocess.run(['powershell', '-NoProfile', '-Command', ps],
                       capture_output=True, text=True)
    for p in r.stdout.split():
        subprocess.run(['taskkill', '/PID', p, '/T', '/F'], capture_output=True)


def available_phys_mb():
    """返回 (可用物理内存MB, 总物理内存MB)；非 Windows 或失败返回 (None, None)。"""
    try:
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [('dwLength', ctypes.c_ulong), ('dwMemoryLoad', ctypes.c_ulong),
                        ('ullTotalPhys', ctypes.c_ulonglong), ('ullAvailPhys', ctypes.c_ulonglong),
                        ('ullTotalPageFile', ctypes.c_ulonglong), ('ullAvailPageFile', ctypes.c_ulonglong),
                        ('ullTotalVirtual', ctypes.c_ulonglong), ('ullAvailVirtual', ctypes.c_ulonglong),
                        ('ullAvailExtendedVirtual', ctypes.c_ulonglong)]
        st = MEMORYSTATUSEX()
        st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            return int(st.ullAvailPhys // (1024 * 1024)), int(st.ullTotalPhys // (1024 * 1024))
    except Exception:
        pass
    return None, None


def wait_for_memory(min_free_mb, timeout=600, interval=15):
    """可用物理内存低于阈值时等待回落；超时返回 False。0/None 表示不检查。"""
    if not min_free_mb:
        return True
    deadline = time.time() + timeout
    while True:
        avail, total = available_phys_mb()
        if avail is None:
            return True
        if avail >= min_free_mb:
            return True
        if time.time() > deadline:
            return False
        print('   内存偏低：可用 {} MB / 阈值 {} MB，等待释放…'.format(avail, min_free_mb), flush=True)
        time.sleep(interval)


def start_server(env, settle=25, min_free_mb=1200):
    # 先清理残留再启动全新进程，释放上一阶段累积的私有提交内存
    kill_any_server()
    time.sleep(2)
    if not wait_for_memory(min_free_mb):
        raise RuntimeError('可用内存持续低于 {} MB，已中止以免把机器压到极限'.format(min_free_mb))
    p = subprocess.Popen([sys.executable, '-m', 'mineru.parser.api_server',
                          '--host', '127.0.0.1', '--port', str(PARSE_PORT),
                          '--tier', 'basic', '--concurrency', '1'],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
    deadline = time.time() + 120
    while time.time() < deadline:
        if server_healthy():
            # api_server 自身已就绪，但 doclib 需经探测（健康状态缓存最长约 30s）
            # 才会把该本地目标标记为健康；此处沉降等待，避免立即提交触发 not ready
            time.sleep(settle)
            return p
        if p.poll() is not None:
            raise RuntimeError('parse-server 启动后退出')
        time.sleep(2)
    raise RuntimeError('parse-server 等待就绪超时')


def stop_server(p):
    if p is None:
        return
    subprocess.run(['taskkill', '/PID', str(p.pid), '/T', '/F'], capture_output=True)


def list_pdfs(src):
    out = []
    for root, _, files in os.walk(src):
        for fn in files:
            if fn.lower().endswith('.pdf'):
                full = os.path.join(root, fn)
                out.append(os.path.relpath(full, src))
    return sorted(out)


def mineru_cli_path():
    cand = os.path.join(os.path.dirname(sys.executable), 'mineru.exe')
    return cand if os.path.exists(cand) else shutil.which('mineru')


def run(cmd, env):
    """执行子进程；等待期间每 HEARTBEAT_SEC 秒输出心跳，并按内存红线自检。

    心跳让外部（人或上层 agent）能区分“安静地在算”和“真卡死”，因此判死不应
    依赖“命令静默 5 分钟”。只有可用物理内存连续 MEM_FLOOR_HOLD 秒低于
    MEM_FLOOR_MB 时才主动终止子进程并抛错，交由上层停服务、汇报、保留产物。
    """
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, env=env, encoding='utf-8', errors='replace',
                         bufsize=1)
    chunks = []

    def _reader():
        try:
            for line in p.stdout:
                chunks.append(line)
        except Exception:
            pass

    th = threading.Thread(target=_reader, daemon=True)
    th.start()
    t0 = last_beat = time.time()
    low_since = None
    name = os.path.basename(cmd[0]) if cmd else 'task'
    while p.poll() is None:
        time.sleep(1)
        now = time.time()
        free, _ = available_phys_mb()
        if free is not None and free < MEM_FLOOR_MB:
            low_since = low_since or now
            if now - low_since >= MEM_FLOOR_HOLD:
                try:
                    p.terminate()
                    p.wait(timeout=20)
                except Exception:
                    try:
                        p.kill()
                    except Exception:
                        pass
                raise RuntimeError(
                    '可用物理内存连续 {}s 低于 {}MB（当前 {}MB），已中断解析'.format(
                        MEM_FLOOR_HOLD, MEM_FLOOR_MB, free))
        else:
            low_since = None
        if now - last_beat >= HEARTBEAT_SEC:
            last_beat = now
            print('   [heartbeat] {} | 已运行 {}s | 可用内存 {}MB'.format(
                name, int(now - t0), free if free is not None else '-'), flush=True)
    th.join(timeout=5)
    out = ''.join(chunks)
    if p.returncode != 0:
        raise RuntimeError(out)
    return out


def convert_one(rel, src, dst, args, env):
    src_pdf = os.path.join(src, rel)
    rel_md = os.path.splitext(rel)[0] + '.md'
    final_md = os.path.join(dst, rel_md)
    if os.path.exists(final_md) and os.path.getsize(final_md) > 50:
        return 'skip', 0.0, ''

    rep_base = os.path.join(dst, '_reports', os.path.splitext(rel)[0])
    os.makedirs(os.path.dirname(final_md), exist_ok=True)
    os.makedirs(os.path.dirname(rep_base), exist_ok=True)
    os.makedirs(TMP_ROOT, exist_ok=True)
    work = tempfile.mkdtemp(prefix='batch_', dir=TMP_ROOT)
    t0 = time.time()
    try:
        raw = os.path.join(work, '00_raw.md')
        run([args.mineru_cli, 'parse', src_pdf, '--tier', 'basic', '--pages', 'all',
             '-f', 'markdown', '-o', raw, '--wait', str(args.parse_wait)], env)
        if not (os.path.exists(raw) and os.path.getsize(raw) > 50):
            raise RuntimeError('MinerU 解析产物缺失或为空')

        clean = os.path.join(work, '01_clean.md')
        run([sys.executable, os.path.join(HERE, 'clean_headers.py'), raw,
             '-o', clean, '-r', rep_base + '.header.json'], env)

        merged = os.path.join(work, '02_merged.md')
        run([sys.executable, os.path.join(HERE, 'merge_paragraphs.py'), clean,
             '-o', merged, '-r', rep_base + '.merge.json'], env)

        os.makedirs(os.path.dirname(final_md), exist_ok=True)
        run([sys.executable, os.path.join(HERE, 'relocate_frontmatter.py'), merged,
             '-o', final_md, '-r', rep_base + '.frontmatter.json'], env)

        if not (os.path.exists(final_md) and os.path.getsize(final_md) > 50):
            raise RuntimeError('最终 Markdown 缺失或为空')
        return 'ok', time.time() - t0, ''
    except Exception as e:
        return 'fail', time.time() - t0, str(e)[:300]
    finally:
        shutil.rmtree(work, ignore_errors=True)


def completeness(src, dst):
    pdfs = list_pdfs(src)
    missing, empty, present = [], [], []
    for rel in pdfs:
        md = os.path.join(dst, os.path.splitext(rel)[0] + '.md')
        if not os.path.exists(md):
            missing.append(rel)
        elif os.path.getsize(md) <= 50:
            empty.append(rel)
        else:
            present.append(rel)
    # 孤儿 md（无对应源 PDF）
    all_md = []
    for root, _, files in os.walk(dst):
        if '_reports' in root:
            continue
        for fn in files:
            if fn.lower().endswith('.md'):
                all_md.append(os.path.relpath(os.path.join(root, fn), dst))
    expected = {os.path.splitext(r)[0] + '.md' for r in pdfs}
    orphans = sorted(m for m in all_md if m not in expected)
    return {'pdf_total': len(pdfs), 'present': len(present), 'missing': missing,
            'empty': empty, 'orphan_md': orphans}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--src', default=DEFAULT_SRC)
    ap.add_argument('--dst', default=DEFAULT_DST)
    ap.add_argument('--mineru-cli', default=mineru_cli_path())
    ap.add_argument('--parse-wait', type=int, default=7200)
    ap.add_argument('--limit', type=int, default=0, help='仅处理前 N 个（测试用）')
    ap.add_argument('--only', default='', help='仅处理指定相对路径')
    ap.add_argument('--prefix', default='', help='仅处理相对路径以该前缀开头的文件')
    ap.add_argument('--exclude', action='append', default=[],
                    help='排除相对路径以该前缀开头的文件，可重复传入（仅编排过滤，不影响解析规则）')
    ap.add_argument('--manage-server', action='store_true',
                    help='由本脚本管理 parse-server，周期性重启以释放私有提交内存，防止 OOM')
    ap.add_argument('--restart-every', type=int, default=6,
                    help='--manage-server 时，每处理 N 个文件重启一次服务器（默认 6）')
    ap.add_argument('--window', type=int, default=16,
                    help='--manage-server 时设置 MINERU_PROCESSING_WINDOW_SIZE（默认 16）')
    ap.add_argument('--settle', type=int, default=25,
                    help='parse-server 自身就绪后额外沉降等待秒数，让 doclib 探测标记健康（默认 25）')
    ap.add_argument('--min-free-mb', type=int, default=1200,
                    help='启动解析服务器前要求的最小可用物理内存(MB)，低于则等待回落；0 表示不检查')
    ap.add_argument('--check-only', action='store_true')
    args = ap.parse_args()

    if not args.src or not args.dst:
        ap.error('必须提供 --src 与 --dst（或设置环境变量 PDF2MD_SRC / PDF2MD_DST）')

    if args.check_only:
        rep = completeness(args.src, args.dst)
        rp = os.path.join(args.dst, '_reports', 'completeness.json')
        os.makedirs(os.path.dirname(rp), exist_ok=True)
        json.dump(rep, open(rp, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
        print('PDF 总数 {pdf_total}，已生成 {present}，缺失 {m}，空文件 {e}，孤儿 md {o}'.format(
            m=len(rep['missing']), e=len(rep['empty']), o=len(rep['orphan_md']), **rep))
        for r in rep['missing']:
            print('  缺失', r)
        for r in rep['empty']:
            print('  空文件', r)
        for r in rep['orphan_md']:
            print('  孤儿', r)
        return

    if not args.mineru_cli:
        raise SystemExit('未找到 mineru CLI，用 --mineru-cli 指定')

    env = dict(os.environ)
    env.setdefault('MINERU_HOME', DEFAULT_HOME)
    env.setdefault('MODELSCOPE_CACHE', DEFAULT_MS_CACHE)
    if args.manage_server:
        env['MINERU_PROCESSING_WINDOW_SIZE'] = str(args.window)

    rels = list_pdfs(args.src)
    if args.prefix:
        rels = [r for r in rels if r.startswith(args.prefix)]
    if args.exclude:
        rels = [r for r in rels if not any(r.startswith(x) for x in args.exclude)]
    if args.only:
        rels = [r for r in rels if r == args.only]
    if args.limit:
        rels = rels[:args.limit]

    os.makedirs(args.dst, exist_ok=True)
    manifest, counts = [], {'ok': 0, 'skip': 0, 'fail': 0}
    log_path = os.path.join(args.dst, '_reports', 'batch_manifest.jsonl')
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    logf = open(log_path, 'a', encoding='utf-8')
    t_start = time.time()
    srv = None
    since_restart = 0
    for i, rel in enumerate(rels, 1):
        if args.manage_server:
            if srv is None or since_restart >= args.restart_every:
                if srv is not None:
                    stop_server(srv)
                srv = start_server(env, args.settle, args.min_free_mb)
                since_restart = 0
                print('   --- parse-server 已重启（内存隔离）---', flush=True)
        status, dt, err = ('skip', 0.0, '')
        for attempt in range(8):
            status, dt, err = convert_one(rel, args.src, args.dst, args, env)
            if (status == 'fail' and 'not ready' in err and args.manage_server
                    and attempt < 7):
                if srv is not None and srv.poll() is None:
                    # 进程存活：仅等待 doclib 完成探测标记健康，不重启以免重置注册
                    time.sleep(10)
                else:
                    srv = start_server(env, args.settle, args.min_free_mb)
                    since_restart = 0
                continue
            break
        if status != 'skip':
            since_restart += 1
        counts[status] += 1
        rec = {'rel': rel, 'status': status, 'seconds': round(dt, 1), 'error': err}
        logf.write(json.dumps(rec, ensure_ascii=False) + '\n'); logf.flush()
        manifest.append(rec)
        tag = {'ok': 'OK', 'skip': 'SKIP', 'fail': 'FAIL'}[status]
        line = '[{}/{}] {} {} ({:.0f}s)'.format(i, len(rels), tag, rel, dt)
        print(line, flush=True)
        if status == 'fail':
            print('     ' + err, flush=True)
    if args.manage_server and srv is not None:
        stop_server(srv)
    logf.close()

    summary = completeness(args.src, args.dst)
    summary['run_seconds'] = round(time.time() - t_start, 1)
    summary['this_run'] = counts
    rp = os.path.join(args.dst, '_reports', 'completeness.json')
    json.dump(summary, open(rp, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
    print('=' * 60)
    print('本次：成功 {ok} 跳过 {skip} 失败 {fail}，用时 {run_seconds}s'.format(
        ok=counts['ok'], skip=counts['skip'], fail=counts['fail'], **summary))
    print('齐全性：PDF {pdf_total}，已生成 {present}，缺失 {}，空文件 {}，孤儿 md {}'.format(
        len(summary['missing']), len(summary['empty']), len(summary['orphan_md']), **summary))


if __name__ == '__main__':
    main()
