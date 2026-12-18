"""Headless self-check, mainly to prove a frozen build is complete.

    subTrans.exe --check        (prints a report, exit code 0 = healthy)

Checks things that only break *after* packaging: resource paths, the WinRT OCR
stack, the Qt platform plugin, and whether an API key can be resolved.
"""
from __future__ import annotations

import io
import os
import sys
import traceback


def _ok(flag):
    return "OK  " if flag else "FAIL"


def run():
    from core import config as cfgmod

    lines = []
    problems = []

    def add(name, flag, detail=""):
        lines.append(f"[{_ok(flag)}] {name}{(' - ' + detail) if detail else ''}")
        if not flag:
            problems.append(name)

    add("python", True, f"{sys.version.split()[0]} ({sys.executable})")
    add("frozen", True, "yes (PyInstaller)" if cfgmod.FROZEN else "no (running from source)")
    add("bundle dir", os.path.isdir(cfgmod.bundle_dir()), cfgmod.bundle_dir())
    add("data dir", os.path.isdir(cfgmod.data_dir()), cfgmod.data_dir())

    # ---- defaults / config
    try:
        d = cfgmod.defaults()
        add("defaults.json", isinstance(d, dict) and "overlay" in d,
            f"{len(d)} 个顶层配置组")
    except Exception as e:
        add("defaults.json", False, repr(e))

    cfg = cfgmod.ensure()
    add("config.json", os.path.isfile(cfgmod.CONFIG_PATH), cfgmod.CONFIG_PATH)

    # ---- Qt
    try:
        import PySide6
        from PySide6.QtWidgets import QApplication
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        app = QApplication.instance() or QApplication([])
        add("PySide6", True, PySide6.__version__)
        add("Qt 平台插件", True, os.environ.get("QT_QPA_PLATFORM", "windows"))
        del app
    except Exception as e:
        add("PySide6", False, repr(e))

    # ---- OCR (WinRT)
    try:
        import cv2
        import numpy as np
        from core import ocr_engine

        img = np.full((140, 900, 3), 26, dtype=np.uint8)
        cv2.putText(img, "Rikka, are you alright?", (20, 90),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.6, (240, 240, 240), 3, cv2.LINE_AA)
        arr = img  # BGR

        engine = ocr_engine.make_engine("auto")
        raw = engine.recognize(arr)
        text = " ".join(raw) if isinstance(raw, (list, tuple)) else str(raw or "")
        text = " ".join(text.split())
        add("OCR 引擎", bool(text), f"{type(engine).__name__} -> {text[:60]!r}")
        add("OCR 结果正确", "rikka" in text.lower(), text[:80])

        # 内置 PP-OCR（日语模块用，模型随包分发）
        from core import lang as langmod
        pad = ocr_engine.PaddleOcr("ja")
        raw_p = pad.recognize(arr)
        txt_p = " ".join(raw_p)
        add("PaddleOCR(ja)", bool(txt_p.strip()), f"{pad.name} -> {txt_p[:40]!r}")

        # 内置 Tesseract（可选备选）
        tess = ocr_engine.TesseractOcr("jpn")
        raw_t = tess.recognize(arr)
        txt_t = " ".join(raw_t if isinstance(raw_t, (list, tuple)) else [str(raw_t or "")])
        add("Tesseract(ja)", bool(txt_t.strip()),
            f"tessdata={ocr_engine.tessdata_dir()}")
        add("源语言检测", langmod.looks_japanese("リッカ、大丈夫？") and not langmod.looks_japanese("Rikka, alright?"),
            "假名->ja / 拉丁->en")
    except Exception:
        add("OCR 引擎", False, traceback.format_exc(limit=3).splitlines()[-1])

    # ---- translate backend
    try:
        from core import translate as trmod
        key, src = trmod.resolve_api_key(cfg.get("translate", {}).get("api", {}))
        add("API key", bool(key), f"来源 {src}" + ("" if not key else f"（{key[:6]}…）"))
        add("后端设置", True, f"backend={cfg.get('translate', {}).get('backend')} "
                             f"model={cfg.get('translate', {}).get('api', {}).get('model')}")
    except Exception as e:
        add("翻译模块", False, repr(e))

    try:
        from core import win_utils
        win_utils.set_dpi_aware()
        add("DPI 感知", True)
    except Exception as e:
        add("DPI 感知", False, repr(e))

    report = "\n".join(lines)
    print(report)
    try:  # the windowed exe has no console: always leave a file behind
        from core import config as _c
        with io.open(os.path.join(_c.data_dir(), "selfcheck.log"), "w", encoding="utf-8") as f:
            f.write(report + "\n")
    except Exception:
        pass
    print()
    if problems:
        print("FAILED:", ", ".join(problems))
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
