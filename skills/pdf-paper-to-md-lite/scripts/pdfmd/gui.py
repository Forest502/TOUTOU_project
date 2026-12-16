"""tkinter 桌面界面：选择文件/文件夹 -> 选项 -> 后台转换 -> 日志与汇总。"""
from __future__ import annotations

import os
import queue
import threading
from pathlib import Path

from . import APP_NAME, __version__
from .models import ConversionResult
from .pipeline import ConvertOptions, allocate_output_dir, collect_pdfs, convert_pdf


def _make_root():
    """若安装了 tkinterdnd2 则启用拖拽，否则用普通 Tk。"""
    try:
        from tkinterdnd2 import DND_FILES, TkinterDnD  # type: ignore

        root = TkinterDnD.Tk()
        return root, DND_FILES
    except Exception:
        import tkinter as tk

        return tk.Tk(), None


def launch_gui() -> None:
    import tkinter as tk
    from tkinter import filedialog, messagebox, scrolledtext, ttk

    root, dnd_files = _make_root()
    root.title(f"{APP_NAME} v{__version__}")
    root.geometry("860x640")
    root.minsize(760, 560)

    input_var = tk.StringVar()
    output_var = tk.StringVar(value=str((Path.cwd() / "output").resolve()))
    mode_var = tk.StringVar(value="auto")
    engine_var = tk.StringVar(value="auto")
    tables_var = tk.BooleanVar(value=True)
    fm_var = tk.BooleanVar(value=True)
    overwrite_var = tk.BooleanVar(value=False)
    status_var = tk.StringVar(value="请选择 PDF 文件或文件夹")

    state = {"running": False, "cancel": False, "queue": queue.Queue()}

    # ---------------- 布局 ----------------
    main = ttk.Frame(root, padding=14)
    main.pack(fill="both", expand=True)

    title_lbl = ttk.Label(main, text="PDF 论文 → Markdown", font=("Microsoft YaHei UI", 15, "bold"))
    title_lbl.pack(anchor="w")
    sub_lbl = ttk.Label(
        main,
        text="轻量本地转换：自动去页眉页脚、还原双栏顺序、导出图片/表格；扫描页使用轻量 OCR。",
        foreground="#555555",
    )
    sub_lbl.pack(anchor="w", pady=(2, 10))

    # 输入
    in_frame = ttk.LabelFrame(main, text="1. 选择输入", padding=10)
    in_frame.pack(fill="x")
    row1 = ttk.Frame(in_frame)
    row1.pack(fill="x")
    in_entry = ttk.Entry(row1, textvariable=input_var)
    in_entry.pack(side="left", fill="x", expand=True)
    btn_file = ttk.Button(row1, text="选择 PDF 文件…", width=15)
    btn_file.pack(side="left", padx=(8, 0))
    btn_dir = ttk.Button(row1, text="选择文件夹…", width=13)
    btn_dir.pack(side="left", padx=(6, 0))
    hint = "也可以把 PDF 文件或文件夹拖到这里" if dnd_files else "选择单个 PDF 文件，或选择包含多篇 PDF 的文件夹进行批量转换"
    ttk.Label(in_frame, text=hint, foreground="#777777").pack(anchor="w", pady=(6, 0))

    # 选项
    opt_frame = ttk.LabelFrame(main, text="2. 转换选项", padding=10)
    opt_frame.pack(fill="x", pady=(10, 0))
    r1 = ttk.Frame(opt_frame)
    r1.pack(fill="x")
    ttk.Label(r1, text="扫描页处理：").pack(side="left")
    mode_auto = ttk.Radiobutton(r1, text="自动（使用 OCR）", variable=mode_var, value="auto")
    mode_auto.pack(side="left")
    mode_text = ttk.Radiobutton(r1, text="仅文本层（跳过扫描页）", variable=mode_var, value="text")
    mode_text.pack(side="left", padx=(8, 0))
    ttk.Label(r1, text="OCR 引擎：").pack(side="left", padx=(18, 0))
    engine_box = ttk.Combobox(
        r1, textvariable=engine_var, values=["auto", "rapidocr", "tesseract"], state="readonly", width=10
    )
    engine_box.pack(side="left")

    r2 = ttk.Frame(opt_frame)
    r2.pack(fill="x", pady=(8, 0))
    ttk.Checkbutton(r2, text="检测并还原表格", variable=tables_var).pack(side="left")
    ttk.Checkbutton(r2, text="Markdown 顶部加 YAML 元信息", variable=fm_var).pack(side="left", padx=(12, 0))
    ttk.Checkbutton(r2, text="覆盖已有结果", variable=overwrite_var).pack(side="left", padx=(12, 0))

    r3 = ttk.Frame(opt_frame)
    r3.pack(fill="x", pady=(8, 0))
    ttk.Label(r3, text="输出目录：").pack(side="left")
    ttk.Entry(r3, textvariable=output_var).pack(side="left", fill="x", expand=True)
    btn_out = ttk.Button(r3, text="浏览…", width=8)
    btn_out.pack(side="left", padx=(8, 0))

    # 操作
    act = ttk.Frame(main)
    act.pack(fill="x", pady=(12, 0))
    btn_start = ttk.Button(act, text="开始转换", width=16)
    btn_start.pack(side="left")
    btn_open = ttk.Button(act, text="打开输出目录", width=14)
    btn_open.pack(side="left", padx=(8, 0))
    btn_cancel = ttk.Button(act, text="取消", width=8, state="disabled")
    btn_cancel.pack(side="left", padx=(8, 0))
    progress = ttk.Progressbar(act, mode="indeterminate", length=180)
    progress.pack(side="right")

    ttk.Label(main, textvariable=status_var, foreground="#1a5fb4").pack(anchor="w", pady=(8, 4))
    log_box = scrolledtext.ScrolledText(main, height=14, state="disabled", wrap="word", font=("Consolas", 10))
    log_box.pack(fill="both", expand=True)

    # ---------------- 行为 ----------------
    def append_log(msg: str) -> None:
        log_box.configure(state="normal")
        log_box.insert("end", msg + "\n")
        log_box.see("end")
        log_box.configure(state="disabled")

    def set_running(running: bool) -> None:
        state["running"] = running
        btn_start.configure(state="disabled" if running else "normal")
        btn_file.configure(state="disabled" if running else "normal")
        btn_dir.configure(state="disabled" if running else "normal")
        btn_cancel.configure(state="normal" if running else "disabled")
        mode_auto.configure(state="disabled" if running else "normal")
        mode_text.configure(state="disabled" if running else "normal")
        engine_box.configure(state="disabled" if running else "readonly")
        if running:
            progress.start(12)
        else:
            progress.stop()

    def choose_file() -> None:
        path = filedialog.askopenfilename(
            title="选择 PDF 文件", filetypes=[("PDF 文件", "*.pdf"), ("所有文件", "*.*")]
        )
        if path:
            input_var.set(path)
            status_var.set("已选择文件，点击“开始转换”")

    def choose_dir() -> None:
        path = filedialog.askdirectory(title="选择包含 PDF 的文件夹")
        if path:
            input_var.set(path)
            status_var.set("已选择文件夹，点击“开始转换”")

    def choose_output() -> None:
        path = filedialog.askdirectory(title="选择输出目录", initialdir=output_var.get() or str(Path.cwd()))
        if path:
            output_var.set(path)

    def open_output() -> None:
        out = Path(output_var.get())
        if not out.exists():
            messagebox.showinfo("提示", "输出目录还不存在，请先转换。")
            return
        try:
            os.startfile(str(out))  # type: ignore[attr-defined]
        except Exception:
            import subprocess

            subprocess.Popen(["explorer", str(out)])

    def on_drop(event) -> None:  # noqa: ANN001
        try:
            items = root.tk.splitlist(event.data)
            if items:
                input_var.set(items[0])
                status_var.set("已接收拖入的路径，点击“开始转换”")
        except Exception:
            pass

    def start() -> None:
        if state["running"]:
            return
        raw = input_var.get().strip().strip('"')
        if not raw:
            messagebox.showwarning("缺少输入", "请先选择一个 PDF 文件或文件夹。")
            return
        input_path = Path(raw)
        if not input_path.exists():
            messagebox.showerror("路径不存在", f"找不到：{input_path}")
            return
        output_root = Path(output_var.get().strip() or "output")
        try:
            pdfs = collect_pdfs(input_path, recursive=False)
        except Exception as exc:
            messagebox.showerror("读取失败", str(exc))
            return
        if not pdfs:
            messagebox.showinfo("没有 PDF", f"在所选位置没有找到 PDF 文件：\n{input_path}")
            return

        opts = ConvertOptions(
            output_root=str(output_root),
            ocr_enabled=(mode_var.get() == "auto"),
            ocr_engine="none" if mode_var.get() == "text" else engine_var.get(),
            detect_tables=tables_var.get(),
            frontmatter=fm_var.get(),
            overwrite=overwrite_var.get(),
        )
        state["cancel"] = False
        set_running(True)
        append_log(f"共 {len(pdfs)} 个 PDF，输出到：{output_root}")
        append_log("-" * 60)
        status_var.set(f"正在转换 0/{len(pdfs)} …")

        def worker() -> None:
            used: set[str] = set()
            done = 0
            ok = skipped = failed = 0
            try:
                for pdf in pdfs:
                    if state["cancel"]:
                        state["queue"].put(("log", "已取消剩余任务。"))
                        break
                    stem, out_dir = allocate_output_dir(output_root, pdf, used)
                    md_path = out_dir / f"{pdf.stem}.md"
                    if md_path.exists() and not opts.overwrite:
                        r = ConversionResult(source=str(pdf), skipped=True, title=pdf.stem, md_path=str(md_path))
                    else:
                        state["queue"].put(("status", f"正在转换 {done + 1}/{len(pdfs)}：{pdf.name}"))
                        try:
                            r = convert_pdf(pdf, out_dir, opts, log=lambda m: state["queue"].put(("log", m)))
                        except Exception as exc:  # 理论上 convert_pdf 已捕获，这里再兜底
                            r = ConversionResult(source=str(pdf), ok=False, error=f"{type(exc).__name__}: {exc}")
                    done += 1
                    if r.skipped:
                        skipped += 1
                    elif r.ok:
                        ok += 1
                    else:
                        failed += 1
                    state["queue"].put(("result", r, done, len(pdfs)))
            finally:
                state["queue"].put(("done", ok, skipped, failed, done, len(pdfs)))

        threading.Thread(target=worker, daemon=True).start()

    def cancel() -> None:
        state["cancel"] = True
        status_var.set("正在取消（当前论文完成后停止）…")

    def handle_event(item) -> None:
        kind = item[0]
        if kind == "log":
            append_log(item[1])
        elif kind == "status":
            status_var.set(item[1])
        elif kind == "result":
            _, r, done, total = item
            name = Path(r.source).name
            if r.skipped:
                append_log(f"[跳过] {name} 已转换过（勾选“覆盖已有结果”可重转）")
            elif not r.ok:
                append_log(f"[失败] {name}: {r.error}")
            else:
                append_log(f"[完成] {name} → {r.md_path}  ({r.elapsed:.1f}s)")
                for w in r.warnings:
                    append_log(f"    ! {w}")
                s = r.stats or {}
                append_log(
                    f"    页数 {r.pages}（OCR {r.ocr_pages}）| 段落 {s.get('paragraphs', 0)} | 标题 {s.get('headings', 0)}"
                    f" | 表格 {s.get('tables', 0)} | 图片 {s.get('images', 0)} | 疑似公式 {s.get('suspected_formulas', 0)}"
                )
            status_var.set(f"进度 {done}/{total}")
        elif kind == "done":
            _, ok, skipped, failed, done, total = item
            set_running(False)
            msg = f"全部完成：处理 {done}/{total} 篇，成功 {ok}，跳过 {skipped}，失败 {failed}"
            status_var.set(msg)
            append_log("-" * 60)
            append_log(msg + f"；输出目录：{output_var.get()}")

    def poll_queue() -> None:
        q = state["queue"]
        try:
            while True:
                handle_event(q.get_nowait())
        except queue.Empty:
            pass
        root.after(120, poll_queue)

    # 绑定事件
    btn_file.configure(command=choose_file)
    btn_dir.configure(command=choose_dir)
    btn_out.configure(command=choose_output)
    btn_open.configure(command=open_output)
    btn_start.configure(command=start)
    btn_cancel.configure(command=cancel)
    if dnd_files:
        try:
            for widget in (in_entry, in_frame, main):
                widget.drop_target_register(dnd_files)  # type: ignore[attr-defined]
                widget.dnd_bind("<<Drop>>", on_drop)  # type: ignore[attr-defined]
        except Exception:
            pass

    def on_close() -> None:
        if state["running"]:
            if not messagebox.askyesno("正在转换", "转换还在进行中，确定要退出吗？"):
                return
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    append_log("欢迎使用！选择 PDF 文件或文件夹后点击“开始转换”。")
    append_log("提示：带文本层的 PDF 转换很快；无文本层的扫描页会自动 OCR，速度较慢（约 3~8 秒/页，视电脑性能而定）。")
    root.after(120, poll_queue)
    # 自动化冒烟测试用：设置环境变量后窗口在指定毫秒后自动关闭；可预填输入并自动开始
    autostart = os.environ.get("PDFMD_GUI_AUTOSTART")
    if autostart:
        input_var.set(autostart)
        root.after(300, start)
    autoclose = os.environ.get("PDFMD_GUI_AUTOCLOSE_MS")
    if autoclose:
        try:
            root.after(int(autoclose), root.destroy)
        except Exception:
            pass
    root.mainloop()


if __name__ == "__main__":  # pragma: no cover
    launch_gui()
