"""Headless mode: same pipeline, events printed to stdout.

Useful when the GUI is in the way or when reporting a bug:

    python app.py --cli
    python app.py --cli --once        单帧测试（打印 OCR 结果后退出）
    python app.py --cli --no-translate  只做 OCR
"""
from __future__ import annotations

import argparse
import sys
import time

from . import config as cfgmod
from .pipeline import Pipeline


def main(argv=None):
    ap = argparse.ArgumentParser(prog="subTrans --cli")
    ap.add_argument("--once", action="store_true", help="only one OCR pass, then exit")
    ap.add_argument("--no-translate", action="store_true")
    ap.add_argument("--hwnd", type=int, default=None, help="use this window handle")
    args = ap.parse_args(argv)

    cfg = cfgmod.ensure()
    if args.no_translate:
        cfg["translate"]["backend"] = "none"

    def emit(ev):
        t = ev.get("type")
        if t == "log":
            print(ev.get("msg"))
        elif t == "caption":
            tag = "[temp]" if ev.get("provisional") else "[final]"
            print(f"{tag} {ev.get('text')}  ({ev.get('ms')}ms)")
        elif t == "state":
            print(f"[state] {ev.get('value')} {ev.get('msg') or ''}".rstrip())
        elif t == "window":
            print(f"[window] {ev.get('title')} client={ev.get('client')} box={ev.get('box')}")

    pipe = Pipeline(cfg, emit=emit)
    if args.hwnd:
        pipe.set_window(args.hwnd)
    else:
        pipe.locate(quiet=False)
    if not pipe.start(once=args.once):
        print("无法启动：请先打开游戏，或在 config.json 里填 window.title_contains")
        return 2
    try:
        while pipe.running:
            time.sleep(0.2)
    except KeyboardInterrupt:
        print("\n[cli] interrupted")
    pipe.stop()
    return 0
