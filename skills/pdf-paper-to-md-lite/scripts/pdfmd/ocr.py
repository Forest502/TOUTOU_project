"""轻量 OCR 后端：优先 RapidOCR（ONNX，内置中英文模型），回退到系统 Tesseract。"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass

from .models import Line
from .textutil import clean_text, is_cjk

_TESSERACT_CANDIDATES = [
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe"),
    "/usr/bin/tesseract",
    "/usr/local/bin/tesseract",
]


class OCRError(RuntimeError):
    pass


def find_tesseract() -> str | None:
    exe = shutil.which("tesseract")
    if exe:
        return exe
    for cand in _TESSERACT_CANDIDATES:
        if cand and os.path.isfile(cand):
            return cand
    return None


def tesseract_langs(exe: str) -> list[str]:
    try:
        out = subprocess.run(
            [exe, "--list-langs"], capture_output=True, text=True, errors="replace", timeout=20
        )
    except Exception:
        return ["eng"]
    langs = []
    for line in (out.stdout or "").splitlines()[1:]:
        line = line.strip()
        if line and " " not in line:
            langs.append(line)
    return langs or ["eng"]


@dataclass
class OCRPageResult:
    lines: list[Line]
    avg_conf: float = 1.0
    engine: str = ""


class BaseOCR:
    name = "base"
    supports_chinese = False

    def recognize(self, png_bytes: bytes, sx: float, sy: float) -> list[Line]:  # pragma: no cover
        raise NotImplementedError


class RapidOCRAdapter(BaseOCR):
    name = "rapidocr"
    supports_chinese = True

    def __init__(self) -> None:
        try:
            from rapidocr import RapidOCR  # type: ignore
        except Exception as exc:  # pragma: no cover - 依赖缺失时的回退
            raise OCRError(f"RapidOCR 不可用：{exc}") from exc
        self._cls = RapidOCR
        self._engine = None

    def _ensure(self):
        if self._engine is None:
            try:
                self._engine = self._cls(params={"Global.log_level": "error"})
            except Exception:
                self._engine = self._cls()
        return self._engine

    def recognize(self, png_bytes: bytes, sx: float, sy: float) -> list[Line]:
        engine = self._ensure()
        try:
            res = engine(png_bytes)
        except Exception as exc:
            raise OCRError(f"RapidOCR 识别失败：{exc}") from exc
        lines: list[Line] = []
        if res is None:
            return lines
        boxes = getattr(res, "boxes", None)
        txts = getattr(res, "txts", None)
        scores = getattr(res, "scores", None)
        if boxes is None or txts is None:
            # 兼容旧版 rapidocr_onnxruntime: 返回 (result_list, elapse)
            raw = res[0] if isinstance(res, tuple) else res
            if not raw:
                return lines
            boxes = [r[0] for r in raw]
            txts = [r[1] for r in raw]
            scores = [r[2] for r in raw]
        for box, raw_text, score in zip(boxes, txts, scores):
            text = clean_text(str(raw_text))
            if not text:
                continue
            xs = [float(p[0]) for p in box]
            ys = [float(p[1]) for p in box]
            bbox = (min(xs) / sx, min(ys) / sy, max(xs) / sx, max(ys) / sy)
            h = bbox[3] - bbox[1]
            if h <= 0.5:
                continue
            lines.append(
                Line(
                    text=text,
                    bbox=bbox,
                    size=h,
                    bold=False,
                    conf=float(score) if score is not None else 1.0,
                    source="ocr",
                )
            )
        return lines


class TesseractAdapter(BaseOCR):
    name = "tesseract"

    def __init__(self) -> None:
        exe = find_tesseract()
        if not exe:
            raise OCRError("未找到 Tesseract 可执行文件")
        self.exe = exe
        langs = tesseract_langs(exe)
        if "chi_sim" in langs and "eng" in langs:
            self.lang = "chi_sim+eng"
            self.supports_chinese = True
        elif "chi_sim" in langs:
            self.lang = "chi_sim"
            self.supports_chinese = True
        else:
            self.lang = "eng"
            self.supports_chinese = False
        self.available_langs = langs

    def recognize(self, png_bytes: bytes, sx: float, sy: float) -> list[Line]:
        tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
        tmp_path = tmp.name
        tmp.write(png_bytes)
        tmp.close()
        try:
            proc = subprocess.run(
                [self.exe, tmp_path, "stdout", "-l", self.lang, "--psm", "3", "tsv"],
                capture_output=True,
                timeout=180,
            )
        except Exception as exc:
            raise OCRError(f"Tesseract 执行失败：{exc}") from exc
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raw = proc.stdout.decode("utf-8", errors="replace")
        groups: dict[tuple[int, int, int], dict] = {}
        order: list[tuple[int, int, int]] = []
        for row in raw.splitlines()[1:]:
            parts = row.split("\t")
            if len(parts) < 12:
                continue
            try:
                conf = float(parts[10])
            except ValueError:
                continue
            text = parts[11].strip()
            if not text or conf < 0:
                continue
            key = (int(parts[2]), int(parts[3]), int(parts[4]))
            left, top, w, h = (float(parts[6]), float(parts[7]), float(parts[8]), float(parts[9]))
            if key not in groups:
                groups[key] = {"words": [], "x0": left, "y0": top, "x1": left + w, "y1": top + h, "confs": []}
                order.append(key)
            g = groups[key]
            g["words"].append(text)
            g["x0"] = min(g["x0"], left)
            g["y0"] = min(g["y0"], top)
            g["x1"] = max(g["x1"], left + w)
            g["y1"] = max(g["y1"], top + h)
            g["confs"].append(conf)
        lines: list[Line] = []
        for key in order:
            g = groups[key]
            text = ""
            for w in g["words"]:
                w = clean_text(w)
                if not w:
                    continue
                if not text:
                    text = w
                elif is_cjk(text[-1]) and is_cjk(w[0]):
                    text += w
                else:
                    text += " " + w
            text = clean_text(text)
            if not text:
                continue
            bbox = (g["x0"] / sx, g["y0"] / sy, g["x1"] / sx, g["y1"] / sy)
            h = bbox[3] - bbox[1]
            if h <= 0.5:
                continue
            lines.append(
                Line(
                    text=text,
                    bbox=bbox,
                    size=h,
                    bold=False,
                    conf=sum(g["confs"]) / (100.0 * len(g["confs"])),
                    source="ocr",
                )
            )
        return lines


_ENGINE_CACHE: dict[str, BaseOCR] = {}


def create_ocr_engine(prefer: str = "auto") -> BaseOCR | None:
    """按优先级创建 OCR 引擎（进程内缓存，批量时只加载一次模型）。"""
    prefer = (prefer or "auto").lower()
    if prefer in ("none", "off", "no"):
        return None
    if prefer in _ENGINE_CACHE:
        return _ENGINE_CACHE[prefer]
    engine: BaseOCR | None = None
    if prefer in ("auto", "rapidocr"):
        try:
            engine = RapidOCRAdapter()
        except OCRError:
            if prefer == "rapidocr":
                raise
    if engine is None and prefer in ("auto", "tesseract"):
        try:
            engine = TesseractAdapter()
        except OCRError:
            if prefer == "tesseract":
                raise
    if engine is not None:
        _ENGINE_CACHE[prefer] = engine
    return engine


def ocr_engine_hint(engine: BaseOCR | None) -> str:
    if engine is None:
        return "未检测到 OCR 引擎（可安装 rapidocr + onnxruntime，或系统 Tesseract）"
    if engine.name == "rapidocr":
        return "RapidOCR（ONNX，本地，中英文）"
    langs = ",".join(getattr(engine, "available_langs", []))
    extra = "" if engine.supports_chinese else "；未安装 chi_sim，中文识别效果有限"
    return f"Tesseract（语言：{langs}{extra}）"


def recognize_page(page, engine: BaseOCR, dpi: int = 200) -> OCRPageResult:
    """把整页渲染成图片后交给 OCR，返回坐标换算回 pt 的文本行。"""
    pix = page.get_pixmap(dpi=dpi, alpha=False)
    png = pix.tobytes("png")
    # 用实际像素与页面 pt 尺寸的比值换算坐标（兼容旋转/裁剪页）
    sx = pix.width / page.rect.width
    sy = pix.height / page.rect.height
    lines = engine.recognize(png, sx, sy)
    avg_conf = sum(l.conf for l in lines) / len(lines) if lines else 1.0
    return OCRPageResult(lines=lines, avg_conf=avg_conf, engine=engine.name)


def cleanup_ocr_text(text: str) -> str:
    """OCR 结果的额外清理（占位函数，便于以后加规则）。"""
    text = clean_text(text)
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    return text
