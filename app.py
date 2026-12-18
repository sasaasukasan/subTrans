#!/usr/bin/env python
"""subTrans - 游戏字幕实时翻译（GUI 版）。

    python app.py            图形界面
    python app.py --cli      无界面模式（调试用，把事件打印到控制台）
    python app.py --check    自检（打包后验证资源/OCR/Qt/密钥是否齐全）
"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def _avoid_ime_droppings():
    """把工作目录挪到 %TEMP%：搜狗等输入法会把 debug.log 写到"当前进程的 cwd"，
    落在 exe 目录里会导致下次打包时删不掉（文件被正在运行的程序占着）。"""
    try:
        import tempfile
        if getattr(sys, "frozen", False):
            os.chdir(tempfile.gettempdir())
    except Exception:
        pass


def _ocr_test():
    """--ocr-test：在打包环境里单独验证两种 OCR 引擎，写 ocr_test.log。"""
    import traceback
    from core import config as cfgmod
    from core import ocr_engine as O
    import cv2
    import numpy as np
    log = os.path.join(os.path.dirname(sys.executable if getattr(sys, "frozen", False)
                                       else __file__), "ocr_test.log")
    cfg = cfgmod.ensure()
    lines = [f"frozen={getattr(sys, 'frozen', False)} cwd={os.getcwd()}",
             f"tessdata={O.tessdata_dir()} TEMP={os.environ.get('TEMP')!r}"]
    img = np.full((140, 900, 3), 26, dtype=np.uint8)
    cv2.putText(img, "Rikka, are you alright?", (20, 90),
                cv2.FONT_HERSHEY_SIMPLEX, 1.6, (240, 240, 240), 3, cv2.LINE_AA)
    for name in ("winocr", "tesseract"):
        try:
            eng = (O.WinOcr("en-US") if name == "winocr" else O.TesseractOcr("jpn"))
            out = eng.recognize(img)
            lines.append(f"[OK] {name}: {out}")
        except Exception:
            lines.append(f"[FAIL] {name}:\n" + traceback.format_exc())
    with open(log, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    return 0


def main():
    _avoid_ime_droppings()
    if "--ocr-test" in sys.argv:
        return _ocr_test()
    if "--check" in sys.argv:
        from core.selfcheck import run as check
        return check()
    if "--cli" in sys.argv:
        from core.cli import main as cli_main
        return cli_main([a for a in sys.argv[1:] if a != "--cli"])
    from ui.app import run
    return run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
