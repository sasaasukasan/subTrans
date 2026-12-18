"""OCR backends.

* ``TesseractOcr`` - bundled (tesserocr wheel ships the engine + DLLs), works
  offline on any Windows without language packs.  Default backend.
* ``WinOcr`` - Windows.Media.Ocr, kept as an alternative (needs a system
  language pack for Japanese).
* ``RapidOcr`` - last-resort fallback.
"""
from .logutil import note
import asyncio
import os
import sys
import threading

import cv2
import numpy as np


class WinOcr:
    def __init__(self, lang: str = "en-US"):
        from winsdk.windows.globalization import Language
        from winsdk.windows.media.ocr import OcrEngine

        self.engine = OcrEngine.try_create_from_language(Language(lang))
        if self.engine is None:
            avail = [l.language_tag for l in OcrEngine.get_available_recognizer_languages()]
            raise RuntimeError(f"Windows OCR has no engine for {lang}; available={avail}")
        from winsdk.windows.graphics.imaging import (BitmapAlphaMode, BitmapPixelFormat,
                                                     SoftwareBitmap)
        from winsdk.windows.security.cryptography import CryptographicBuffer
        self._SoftwareBitmap = SoftwareBitmap
        self._fmt = BitmapPixelFormat
        self._alpha = BitmapAlphaMode
        self._Crypto = CryptographicBuffer
        self._loop = asyncio.new_event_loop()
        self.name = "winocr"

    def recognize(self, bgr: np.ndarray):
        h, w = bgr.shape[:2]
        bgra = np.empty((h, w, 4), dtype=np.uint8)
        bgra[:, :, 0] = bgr[:, :, 0]
        bgra[:, :, 1] = bgr[:, :, 1]
        bgra[:, :, 2] = bgr[:, :, 2]
        bgra[:, :, 3] = 255
        buf = self._Crypto.create_from_byte_array(bgra.tobytes())
        bmp = self._SoftwareBitmap.create_copy_from_buffer(
            buf, self._fmt.BGRA8, w, h, self._alpha.PREMULTIPLIED)
        res = self._loop.run_until_complete(self.engine.recognize_async(bmp))

        items = []  # (xmin, ymin, ymax, txt)
        for ln in res.lines:
            txt = ln.text.strip()
            if not txt:
                continue
            words = list(ln.words)
            if not words:
                continue
            heights = [wd.bounding_rect.height for wd in words]
            if max(heights) < max(7.0, h * 0.02):
                continue
            if not any(c.isalnum() for c in txt):
                continue
            items.append((
                min(wd.bounding_rect.x for wd in words),
                min(wd.bounding_rect.y for wd in words),
                max(wd.bounding_rect.y + wd.bounding_rect.height for wd in words),
                txt,
            ))
        return _merge_rows(items)


def _merge_rows(items):
    """Group OCR fragments that share the same visual row (e.g. a character
    name printed left of the dialogue on the same baseline)."""
    if not items:
        return []
    items.sort(key=lambda it: (it[1] + it[2]) / 2.0)
    rows = []  # dict(yc, h, items)
    for x0, y0, y1, txt in items:
        yc, h = (y0 + y1) / 2.0, max(1.0, y1 - y0)
        for row in rows:
            if abs(yc - row["yc"]) <= 0.5 * max(h, row["h"]):
                row["items"].append((x0, txt))
                row["yc"] = (row["yc"] + yc) / 2.0
                row["h"] = max(row["h"], h)
                break
        else:
            rows.append({"yc": yc, "h": h, "items": [(x0, txt)]})
    rows.sort(key=lambda r: r["yc"])
    out = []
    for row in rows:
        parts = [t for _, t in sorted(row["items"], key=lambda p: p[0])]
        out.append("   ".join(parts))
    return out


class PaddleOcr:
    """PP-OCR 模型（PaddleOCR 官方模型），用 onnxruntime 推理。

    不发 paddlepaddle 运行时（600 MB），模型随包分发（third_party/ppocr）。
    日语用 japan_rec_crnn（PaddleOCR 官方日语识别模型），其余用 ch_PP-OCRv4_rec。
    """

    def __init__(self, lang: str = "ja"):
        from rapidocr_onnxruntime import RapidOCR
        self.lang = lang
        self._lock = threading.Lock()
        self._ocr = RapidOCR(config_path=self._write_cfg(lang))
        self.name = f"paddleocr:{lang}"

    # ---- 配置：把模型路径换成运行时的绝对路径 ----
    @staticmethod
    def _write_cfg(lang: str) -> str:
        import tempfile
        import yaml
        root = ppocr_dir()
        if not root:
            raise RuntimeError("找不到 ppocr 模型目录（third_party/ppocr）")
        ja = lang == "ja"
        cfg = {
            "Global": {
                "text_score": 0.5, "use_det": True, "use_cls": False, "use_rec": True,
                "print_verbose": False, "min_height": 30, "width_height_ratio": 8,
                # 关键：区域是长条（例如 1500x140），必须按“最长边”下采样。
                # 默认 limit_type=min 会把短边放大到 736，浪费 10 倍算力。
                "max_side_len": 640, "min_side_len": 30, "return_word_box": False,
                "intra_op_num_threads": -1, "inter_op_num_threads": -1,
            },
            "Det": {
                "intra_op_num_threads": -1, "inter_op_num_threads": -1,
                "use_cuda": False, "use_dml": False,
                "model_path": os.path.join(root, "ch_PP-OCRv4_det_infer.onnx"),
                "limit_side_len": 640, "limit_type": "max",
                "std": [0.5, 0.5, 0.5], "mean": [0.5, 0.5, 0.5],
                "thresh": 0.3, "box_thresh": 0.5, "max_candidates": 1000,
                "unclip_ratio": 1.6, "use_dilation": True, "score_mode": "fast",
            },
            "Cls": {
                "intra_op_num_threads": -1, "inter_op_num_threads": -1,
                "use_cuda": False, "use_dml": False,
                "model_path": os.path.join(root, "ch_ppocr_mobile_v2.0_cls_infer.onnx"),
                "cls_image_shape": [3, 48, 192], "cls_batch_num": 6,
                "cls_thresh": 0.9, "label_list": ["0", "180"],
            },
            "Rec": {
                "intra_op_num_threads": -1, "inter_op_num_threads": -1,
                "use_cuda": False, "use_dml": False,
                "model_path": os.path.join(root, "japan_rec_crnn.onnx" if ja
                                           else "ch_PP-OCRv4_rec_infer.onnx"),
                "rec_img_shape": [3, 32, 320] if ja else [3, 48, 320],
                "rec_batch_num": 6,
            },
        }
        if ja:
            cfg["Rec"]["rec_keys_path"] = os.path.join(root, "japan_dict.txt")
        path = os.path.join(tempfile.gettempdir(), f"subtrans_ppocr_{os.getpid()}_{lang}.yaml")
        with open(path, "w", encoding="utf-8") as f:
            yaml.safe_dump(cfg, f, allow_unicode=True)
        return path

    def set_language(self, lang: str):
        if lang == self.lang:
            return
        from rapidocr_onnxruntime import RapidOCR
        with self._lock:
            self._ocr = RapidOCR(config_path=self._write_cfg(lang))
            self.lang = lang
            self.name = f"paddleocr:{lang}"

    def recognize(self, bgr: np.ndarray):
        with self._lock:
            out = self._ocr(bgr)
        rows = _rapid_rows(out)
        rows.sort(key=lambda r: r[0])
        return [t for _, t, s in rows if s > 0.3]


def _rapid_rows(out):
    """兼容 rapidocr 1.x（list）与 2.x（RapidOCROutput）。"""
    if out is None:
        return []
    if isinstance(out, tuple) and len(out) == 2:
        out = out[0]
    # 2.x: 结果对象带 boxes/txts/scores
    boxes = getattr(out, "boxes", None)
    txts = getattr(out, "txts", None)
    scores = getattr(out, "scores", None)
    if boxes is not None and txts is not None:
        rows = []
        for i, txt in enumerate(txts):
            box = boxes[i]
            ys = [p[1] for p in box]
            sc = float(scores[i]) if scores is not None else 1.0
            rows.append((min(ys), (txt or "").strip(), sc))
        return rows
    rows = []
    for item in (out or []):
        try:
            box, txt, score = item[0], item[1], item[2]
        except Exception:
            continue
        ys = [p[1] for p in box]
        rows.append((min(ys), (txt or "").strip(), float(score)))
    return rows


class RapidOcr(PaddleOcr):
    """旧名字，保留兼容。"""


def ppocr_dir():
    """Locate the bundled PP-OCR models (frozen exe or source tree)."""
    cands = []
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", None) or os.path.join(
            os.path.dirname(sys.executable), "_internal")
        cands += [os.path.join(base, "ppocr")]
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cands += [os.path.join(here, "third_party", "ppocr")]
    for c in cands:
        if os.path.isfile(os.path.join(c, "ch_PP-OCRv4_det_infer.onnx")):
            return c
    return None


def tessdata_dir():
    """Locate the bundled tessdata folder (frozen exe or source tree)."""
    cands = []
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", None) or os.path.join(
            os.path.dirname(sys.executable), "_internal")
        cands += [os.path.join(base, "tessdata")]
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cands += [os.path.join(here, "third_party", "tessdata"),
              os.path.join(here, "tessdata")]
    for c in cands:
        if os.path.isdir(c):
            return c
    return None


class TesseractOcr:
    """In-process Tesseract (tesserocr).  ~20-60 ms per frame on a CPU."""

    def __init__(self, lang: str = "eng"):
        import tesserocr
        self._tesserocr = tesserocr
        self._data = tessdata_dir()
        if not self._data:
            raise RuntimeError("找不到 tessdata 目录（third_party/tessdata）")
        self._tmp = os.path.join(os.environ.get("TEMP", "."), f"subtrans_ocr_{os.getpid()}.png")
        self._lock = threading.Lock()
        self._api = tesserocr.PyTessBaseAPI(path=self._data, lang=lang, psm=6, oem=1)
        self.lang = lang
        self.name = f"tesseract:{lang}"

    def set_language(self, lang: str):
        if lang == self.lang:
            return
        with self._lock:
            try:
                self._api.Reinitialize(lang=lang)
            except Exception:
                self._api = self._tesserocr.PyTessBaseAPI(path=self._data, lang=lang, psm=6, oem=1)
            self.lang = lang
            self.name = f"tesseract:{lang}"

    def recognize(self, bgr: np.ndarray):
        """Return recognised lines, top to bottom.

        ``GetIterator`` is unreliable in tesserocr 2.x on Windows (returns None),
        so we use the plain text output; Tesseract already emits lines in reading
        order, which is all the pipeline needs.
        """
        ok, buf = cv2.imencode(".png", bgr)
        if not ok:
            return []
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        h, w = rgb.shape[:2]
        raw = np.ascontiguousarray(rgb).tobytes()
        with self._lock:
            api = self._api
            try:
                # 走内存，不落盘：SetImageFile 会在 Windows 上持有文件句柄，
                # 同一帧里第二次识别（自动检测要重跑一帧）就会 PermissionError。
                api.SetImageBytes(raw, w, h, 3, w * 3)
                text = api.GetUTF8Text() or ""
            except TypeError:
                # 老版本 tesserocr 没有 SetImageBytes(raw, w, h, bpp, stride)
                buf.tofile(self._tmp)
                api.SetImageFile(self._tmp)
                text = api.GetUTF8Text() or ""
            except Exception as e:                      # noqa: BLE001
                note(f"[ocr] tesseract failed: {e}")
                raise
        lines = [ln.strip() for ln in text.splitlines()]
        return [ln for ln in lines if ln and any(ch.isalnum() or ch in "「」" for ch in ln)]


def make_engine(preferred: str = "auto"):
    if preferred == "tesseract":
        return TesseractOcr("eng")
    if preferred in ("auto", "winocr"):
        try:
            return WinOcr("en-US")
        except Exception as e:  # noqa: BLE001
            if preferred == "winocr":
                raise
            note(f"[ocr] winocr unavailable ({e}); trying rapidocr")
    return RapidOcr()
