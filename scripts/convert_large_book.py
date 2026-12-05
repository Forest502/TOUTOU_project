# -*- coding: utf-8 -*-
"""
大书分块转换：针对页数多、整书一次解析会 OOM 的电子书。
- 按固定页长（默认 40）把 PDF 切成多个区间；每个分块前重启一个全新的 parse-server
  （MINERU_PROCESSING_WINDOW_SIZE=16），解析完即关闭，保证内存逐块隔离。
- 分块 md 的页码标记用真实 PDF 页码且区间不重叠，按顺序拼接即得到完整原始 md。
- 拼接后依次执行 clean_headers → merge_paragraphs → relocate_frontmatter，写出最终 md。
前置：doclib（mineru server）保持运行；本脚本自行管理 16580 端口的 parse-server。
"""
import os, sys, time, json, glob, shutil, subprocess, argparse, tempfile, urllib.request, threading

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_HOME = os.environ.get('MINERU_HOME') or os.path.expanduser('~/.mineru')
DEFAULT_MS_CACHE = os.environ.get('MODELSCOPE_CACHE') or os.path.expanduser('~/.modelscope')
TMP_ROOT = os.environ.get('PDF2MD_TMP') or os.path.join(tempfile.gettempdir(), 'pdf2md')
PORT = 16580
WINDOW = 16

# 等待期心跳与内存红线（见 SKILL「内存与负载约束」第 4、5 条）
HEARTBEAT_SEC = 30        # 每块解析等待期间每 30 秒一行心跳
MEM_FLOOR_MB = 350        # 可用物理内存红线（MB）
MEM_FLOOR_HOLD = 60       # 连续低于红线多少秒才判定危险并中断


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


def server_healthy():
    try:
        with urllib.request.urlopen('http://127.0.0.1:{}/v1/health'.format(PORT), timeout=3) as r:
            import json as _json
            return _json.loads(r.read().decode('utf-8')).get('status') == 'ok'
    except Exception:
        return False


def kill_any_server():
    ps = r""" (Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
      Where-Object { $_.CommandLine -match 'api_server' }).ProcessId """
    r = subprocess.run(['powershell', '-NoProfile', '-Command', ps],
                       capture_output=True, text=True)
    for pid in r.stdout.split():
        subprocess.run(['taskkill', '/PID', pid, '/T', '/F'], capture_output=True)


def start_server(env):
    # 始终先清理可能残留的旧服务器，再启动全新进程，保证逐块内存隔离
    kill_any_server()
    time.sleep(2)
    p = subprocess.Popen([sys.executable, '-m', 'mineru.parser.api_server',
                          '--host', '127.0.0.1', '--port', str(PORT),
                          '--tier', 'basic', '--concurrency', '1'],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
    deadline = time.time() + 120
    while time.time() < deadline:
        if server_healthy():
            return p
        if p.poll() is not None:
            raise RuntimeError('parse-server 启动后退出')
        time.sleep(2)
    raise RuntimeError('parse-server 等待就绪超时')


def stop_server(p):
    if p is None:
        return
    subprocess.run(['taskkill', '/PID', str(p.pid), '/T', '/F'],
                   capture_output=True)
    deadline = time.time() + 30
    while time.time() < deadline:
        if not server_healthy():
            return
        time.sleep(2)


def run(cmd, env):
    """执行子进程；每块解析等待期间输出心跳并按内存红线自检。

    单块可能静默数分钟，不能靠“静默 5 分钟”判死；只有可用物理内存连续
    MEM_FLOOR_HOLD 秒低于 MEM_FLOOR_MB 时才终止子进程并抛错。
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


def mineru_cli_path():
    cand = os.path.join(os.path.dirname(sys.executable), 'mineru.exe')
    return cand if os.path.exists(cand) else shutil.which('mineru')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('pdf')
    ap.add_argument('--final', required=True, help='最终 md 输出路径')
    ap.add_argument('--report-base', required=True, help='审计文件前缀（不含扩展名）')
    ap.add_argument('--chunk', type=int, default=40)
    ap.add_argument('--parse-wait', type=int, default=3600)
    args = ap.parse_args()

    import pymupdf
    total = pymupdf.open(args.pdf).page_count
    ranges = [(a, min(a + args.chunk - 1, total)) for a in range(1, total + 1, args.chunk)]

    env = dict(os.environ)
    env.setdefault('MINERU_HOME', DEFAULT_HOME)
    env.setdefault('MODELSCOPE_CACHE', DEFAULT_MS_CACHE)
    env['MINERU_PROCESSING_WINDOW_SIZE'] = str(WINDOW)
    cli = mineru_cli_path()
    if not cli:
        raise SystemExit('未找到 mineru CLI')

    os.makedirs(os.path.dirname(args.final), exist_ok=True)
    os.makedirs(os.path.dirname(args.report_base), exist_ok=True)
    os.makedirs(TMP_ROOT, exist_ok=True)
    work = tempfile.mkdtemp(prefix='largebook_', dir=TMP_ROOT)
    chunk_files = []
    t0 = time.time()
    try:
        for i, (a, b) in enumerate(ranges, 1):
            srv = start_server(env)
            cf = os.path.join(work, 'chunk_{:03d}.md'.format(i))
            ts = time.time()
            cmd = [cli, 'parse', args.pdf, '--tier', 'basic', '--pages', '{}-{}'.format(a, b),
                   '-f', 'markdown', '-o', cf, '--wait', str(args.parse_wait)]
            # doclib 健康状态缓存最长 30s，新服务器可能被暂判未就绪，重试以等待其刷新
            last_err = None
            for attempt in range(8):
                try:
                    run(cmd, env)
                    last_err = None
                    break
                except RuntimeError as e:
                    last_err = e
                    if 'not ready' in str(e) and attempt < 7:
                        time.sleep(5)
                        continue
                    raise
            if last_err is not None:
                raise last_err
            if not (os.path.exists(cf) and os.path.getsize(cf) > 0):
                raise RuntimeError('分块 {}-{} 产物为空'.format(a, b))
            chunk_files.append(cf)
            stop_server(srv)
            print('分块 {}/{} 页 {}-{} 完成（{:.0f}s）'.format(
                i, len(ranges), a, b, time.time() - ts), flush=True)

        parts = [open(f, encoding='utf-8').read().strip() for f in chunk_files]
        raw = os.path.join(work, '00_raw.md')
        open(raw, 'w', encoding='utf-8').write('\n\n'.join(parts) + '\n')

        clean = os.path.join(work, '01_clean.md')
        run([sys.executable, os.path.join(HERE, 'clean_headers.py'), raw,
             '-o', clean, '-r', args.report_base + '.header.json'], env)
        merged = os.path.join(work, '02_merged.md')
        run([sys.executable, os.path.join(HERE, 'merge_paragraphs.py'), clean,
             '-o', merged, '-r', args.report_base + '.merge.json'], env)
        run([sys.executable, os.path.join(HERE, 'relocate_frontmatter.py'), merged,
             '-o', args.final, '-r', args.report_base + '.frontmatter.json'], env)
        if os.path.getsize(args.final) <= 50:
            raise RuntimeError('最终 md 为空')
        print('大书完成：{}（共 {} 页，用时 {:.0f}s）'.format(
            args.final, total, time.time() - t0), flush=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()
