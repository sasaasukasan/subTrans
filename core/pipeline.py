"""The capture -> OCR -> settle -> translate loop, with no UI imports.

Everything interesting happens in one thread (`_run`); Qt only listens to the
events pushed through `emit`. Translation runs on its own small worker pool so a
slow API call can never stall the capture loop.

Event shapes (dicts, always with "type"):
  {"type": "log",     "level": "ocr|mt|watch|info|error", "msg": str}
  {"type": "frame",   "bgr": ndarray, "text": str, "speaker": str, "ocr_ms": int}
  {"type": "caption", "text": str, "provisional": bool, "ms": int}
  {"type": "state",   "value": "starting|running|paused|waiting|idle|error", "msg": str}
  {"type": "window",  "hwnd": int, "title": str, "client": [x, y, w, h], "box": tuple}
  {"type": "stats",   "ocr_ms": float, "mt_ms": float, "frames": int, "partials": int}
"""
from __future__ import annotations

import json
import os
import re
import threading
import time

import cv2
import numpy as np

from .logutil import note
from . import config as cfgmod
from . import capture as capture_mod
from . import lang as langmod
from . import ocr_engine, preprocess, win_utils
from .settle import Settler

ROOT = cfgmod.ROOT


# ---------------------------------------------------------------- text parsing
def normalize_text(lines):
    """Split OCR lines into (speaker, body).

    Two layouts are supported: the speaker on its own line above the dialogue,
    or inline at the left of the first dialogue line separated by a wide gap.
    """
    clean = []
    for ln in lines or []:
        t = " ".join(str(ln).split())
        if t:
            clean.append(t)
    if not clean:
        return None, ""
    if len(clean) >= 2:
        first = clean[0]
        # 日语：名字单独一行，短且不带标点
        if (len(first) <= 12 and not re.search(r"[。、，．！？…「」『』]", first)
                and clean[1][:1] in "「『\"'"):
            return first, " ".join(clean[1:]).strip()
        core = first.rstrip(".,!?:;…\"'").strip()
        if (0 < len(core) <= 18 and core[:1].isupper()
                and first[-1:] not in ".!?…"):
            return core, " ".join(clean[1:]).strip()
    body = " ".join(clean).strip()
    m = __import__("re").match(r"^([A-Z][A-Za-z'’\-]{1,15})\s{2,}(.+)$", body)
    if m:
        return m.group(1), m.group(2).strip()
    return None, body


# ------------------------------------------------------------- translation pool
class _MtWorker(threading.Thread):
    """Small pool with two priority queues: the settled line wins over partials."""

    def __init__(self, translator, slots: int = 2):
        super().__init__(daemon=True)
        self.tr = translator
        self.slots = max(1, int(slots))
        self._q = []                 # list of (kind, seq, text, speaker)
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._out = []
        self.seq = 0
        self.active = 0
        self._stop = False
        self._gen = 0
        self.on_delta = None          # 由 Pipeline 注入：fn(seq, text, speaker, acc)
        self._threads = []

    def start(self):
        for i in range(self.slots):
            t = threading.Thread(target=self._loop, daemon=True, name=f"mt{i}")
            t.start()
            self._threads.append(t)

    def submit(self, text, speaker, kind="final"):
        with self._cond:
            self.seq += 1
            seq = self.seq
            # same kind: only the newest matters, drop the stale one
            self._q = [it for it in self._q if not (it[0] == kind)]
            self._q.append((kind, seq, text, speaker))
            self._q.sort(key=lambda it: 0 if it[0] == "final" else 1)
            self._cond.notify()
            return seq

    def cancel(self):
        """让正在跑的流式请求作废（换句/停止时调用）。"""
        with self._lock:
            self._gen += 1

    def _emit_delta(self, seq, en, speaker, acc):
        cb = self.on_delta
        if cb is None:
            return
        try:
            cb(seq, en, speaker, acc)
        except Exception:
            pass

    def busy(self):
        with self._lock:
            return self.active > 0

    def _loop(self):
        while True:
            with self._cond:
                while not self._q and not self._stop:
                    self._cond.wait(0.5)
                if self._stop and not self._q:
                    return
                kind, seq, text, speaker = self._q.pop(0)
                self.active += 1
            t0 = time.perf_counter()
            gen = self._gen
            last_emit = [0.0]

            def _on_delta(acc):
                # 换句/停止后旧流仍在跑：直接丢弃
                if self._gen != gen:
                    return
                now = time.perf_counter()
                if (now - last_emit[0]) < 0.12:      # 约 8 次/秒，够顺滑且不闪烁
                    return
                last_emit[0] = now
                self._emit_delta(seq, text, speaker, acc)

            try:
                zh = self.tr.translate(text, on_delta=_on_delta)
            except TypeError:
                zh = self.tr.translate(text)
            except Exception as e:  # keep the loop alive
                zh = ""
                self._emit_error(e)
            ms = (time.perf_counter() - t0) * 1000
            with self._cond:
                self.active -= 1
                self._out.append((seq, text, speaker, zh, ms, kind))
            time.sleep(0)

    @staticmethod
    def _emit_error(e):
        note(f"[mt] error: {e}")

    def take(self):
        with self._lock:
            if not self._out:
                return None
            return self._out.pop(0)

    def stop(self):
        with self._cond:
            self._stop = True
            self._cond.notify_all()


# ------------------------------------------------------------------- pipeline
class Pipeline:
    def __init__(self, cfg, emit=None):
        self.cfg = cfg
        self._emit_fn = emit or (lambda ev: None)
        self.window = None            # (hwnd, title, (x, y, w, h))
        self.box = None
        self.source = None
        self.ocr = None
        self._src = "en"
        self._src_locked = False
        self.translator = None
        self.mt = None
        self.settler = None
        self.thread = None
        self.running = False
        self.stopping = threading.Event()
        self.last_error = ""
        self.exit_reason = ""
        self.pid = 0
        # per-line state
        self.prev_sig = None
        self.last_text = ""
        self.speaker = None
        self.committed = ""
        self.last_ocr_t = 0.0
        self.last_partial_en = ""
        self.last_partial_zh = ""
        self.partial_text = ""
        self.partial_seq = 0
        self.partial_count = 0
        self.partial_t = 0.0
        self.shown_seq = 0
        self.promote = None
        self.mt_seq = 0
        self.pending_settle = 0.0
        self.last_relocate = 0.0
        self._frames = 0
        self._ocr_ms = 0.0
        self._mt_ms = 0.0
        self._last_hist = None
        self._partials = 0
        self._paused = False
        self._pc = cfg.get("partial") or {}

    # ------------------------------------------------------------- event out
    def emit(self, kind, **kw):
        ev = {"type": kind}
        ev.update(kw)
        try:
            self._emit_fn(ev)
        except Exception:
            pass

    def log(self, level, msg):
        self.emit("log", level=level, msg=msg)

    # ------------------------------------------------------------- geometry
    def set_window(self, hwnd, title=""):
        hwnd = int(hwnd)
        rect = win_utils.client_rect(hwnd)
        if not rect:
            return False
        self.window = (hwnd, title or win_utils._title(hwnd), rect)
        try:
            self.pid = win_utils.window_pid(hwnd)
        except Exception:
            self.pid = 0
        self.recompute_box()
        return True

    def locate(self, quiet=True):
        """Find the game: explicit hwnd first, then title/process matching.

        An empty title never matches anything - picking "the biggest window"
        would happily lock onto the desktop or a browser."""
        w = self.cfg["window"]
        hwnd = w.get("hwnd")
        if hwnd and win_utils.is_window(int(hwnd)):
            if self.set_window(int(hwnd)):
                self.emit("window", hwnd=int(hwnd), title=self.window[1],
                          client=list(self.window[2]), box=self.box,
                          process=win_utils.process_name(win_utils.window_pid(int(hwnd))))
                return True
        title = (w.get("title_contains") or "").strip()
        proc = (w.get("process") or "").strip()
        if not title and not proc:
            if not quiet:
                self.log("info", "还没有选择游戏窗口（去“游戏”页选一个）")
            return False
        win = win_utils.pick_window(title, process=proc or None,
                                    min_w=int(w.get("min_width", 640)),
                                    min_h=int(w.get("min_height", 480)))
        if not win:
            if not quiet:
                self.log("info", "没找到游戏窗口，请手动在“游戏”页选择")
            return False
        hwnd, title, rect = win
        self.window = (int(hwnd), title, rect)
        self.recompute_box()
        self.emit("window", hwnd=int(hwnd), title=title, client=list(rect),
                  box=self.box, process=win_utils.process_name(win_utils.window_pid(hwnd)))
        return True

    def recompute_box(self):
        if not self.window:
            self.box = None
            return
        x, y, w, h = self.window[2]
        r = self.cfg["region"]
        self.box = (int(x + w * r["x0"]), int(y + h * r["y0"]),
                    int(x + w * r["x1"]), int(y + h * r["y1"]))

    def region_pixels(self):
        """Current capture box in screen pixels (or None)."""
        self.recompute_box()
        return self.box

    # ------------------------------------------------------------- lifecycle
    def start(self, once=False):
        """Start the loop; False when it cannot run (see self.last_error)."""
        t = self.thread
        if t is not None and t.is_alive():
            if self.running:
                return False
            self.stopping.set()          # leftover run: ask it to leave, then wait
            t.join(0.8)
            if t.is_alive():
                self.last_error = "上一次识别还在收尾，请等一秒再点开始"
                self.log("error", f"[run] {self.last_error}")
                return False
        self.thread = None
        if self.window and not win_utils.is_window(self.window[0]):
            self.window = None
        if self.window is None and not self.locate(quiet=False):
            self.last_error = "没找到游戏窗口：先在首页选一个，并让游戏保持在前台"
            self.emit("state", value="waiting",
                      msg="等待 %s…" % (self.cfg["window"].get("title_contains") or "游戏窗口"))
            return False
        self.last_error = ""
        self.exit_reason = ""
        self.stopping.clear()
        self._reset_session()            # a second run must start from zero
        self.running = True
        self.thread = threading.Thread(target=self._run, args=(once,), daemon=True,
                                       name="pipeline")
        self.thread.start()
        return True

    def stop(self, timeout=1.5):
        """Ask the loop to exit and leave the object restartable.

        Never call this on the Qt main thread: one WinOCR call can hold the loop
        for a few hundred ms, so `ui.state.stop()` runs it on a worker thread.
        """
        self.stopping.set()
        t = self.thread
        joined = True
        if t is not None and t.is_alive():
            t.join(timeout)
            joined = not t.is_alive()
        if joined:
            self._release()
            self.thread = None
            self.running = False
        else:
            self.log("error", "[run] 停止超时：识别线程仍在收尾")
        return joined

    def _release(self):
        """Drop capture/OCR/translation objects; safe to call repeatedly."""
        src, self.source = self.source, None
        if src is not None:
            try:
                src.close()
            except Exception:
                pass
        mt, self.mt = self.mt, None
        if mt is not None:
            try:
                mt.cancel()
            except Exception:
                pass
            try:
                mt.stop()
            except Exception:
                pass
        self.ocr = None
        self.translator = None
        self._reset_session()

    def _reset_session(self):
        """Wipe every per-session buffer so a restart behaves like a first run."""
        self.prev_sig = None
        self.last_text = ""
        self.speaker = None
        self.committed = ""
        self.last_ocr_t = 0.0
        self.last_partial_en = ""
        self.last_partial_zh = ""
        self.partial_text = ""
        self.partial_seq = 0
        self.partial_count = 0
        self.partial_t = 0.0
        self.shown_seq = 0
        self.promote = None
        self.mt_seq = 0
        self.pending_settle = 0.0
        self.last_relocate = 0.0
        self._frames = 0
        self._ocr_ms = 0.0
        self._mt_ms = 0.0
        self._partials = 0
        self._paused = False
        if self.settler:
            self.settler.reset()
        if self.translator is not None:
            try:
                self.translator.reset_context()
            except Exception:
                pass

    def _auto_stop(self, reason):
        """Stop the loop because the game went away (called from the loop)."""
        if self.exit_reason:
            return
        self.exit_reason = reason
        self.log("watch", f"[watch] {reason}，自动停止识别")
        self.stopping.set()
        # 让界面把已消失的窗口从下拉框里清掉，避免下次选到僵尸项
        try:
            self.emit("window_gone", hwnd=int(self.window[0]) if self.window else 0)
        except Exception:
            pass

    # ------------------------------------------------------------- ocr helpers
    @staticmethod
    def make_ocr(cfg):
        name = (cfg["ocr"].get("engine") or "paddle").lower()
        src = langmod.norm_lang(cfg["ocr"].get("language"))
        try:
            from . import features
            if not features.JA_OCR_ENABLED:
                return ocr_engine.WinOcr("en-US")      # 只做英文识别
        except Exception:
            pass
        # 日语用内置 PP-OCR（模型随包分发、准确率高）；英语用 WinOCR
        # ——同样的截图 WinOCR 对 "I/l/rn/m" 这类字形更准，PP-OCR 会读成 "|"。
        if src in ("auto", "ja") and name in ("auto", "paddle"):
            try:
                return ocr_engine.PaddleOcr("ja")
            except Exception as e:                      # noqa: BLE001
                note(f"[ocr] paddleocr unavailable ({e}); trying tesseract")
            try:
                return ocr_engine.TesseractOcr("jpn")
            except Exception as e:                      # noqa: BLE001
                note(f"[ocr] tesseract unavailable ({e}); falling back to winocr")
        try:
            return ocr_engine.WinOcr(langmod.winocr_lang("ja" if src == "ja" else "en"))
        except Exception:
            return ocr_engine.make_engine("rapidocr")

    def _decide_lang(self, lines):
        """Lock the source language for this run (auto: probe once)."""
        try:
            from . import features
            if not features.JA_OCR_ENABLED:
                self._src, self._src_locked = "en", True
                return True
        except Exception:
            pass
        conf = langmod.norm_lang(self.cfg["ocr"].get("language"))
        if conf != "auto":
            self._src = conf
        else:
            probe = " ".join(lines or [])
            self._src = "ja" if langmod.looks_japanese(langmod.clean_ja(probe)) else "en"
            if self._src == "en" and isinstance(
                    self.ocr, (ocr_engine.TesseractOcr, ocr_engine.PaddleOcr)):
                try:
                    self.ocr = ocr_engine.WinOcr(lang="en-US")
                    self.log("info", "[ocr] 识别到英语 -> 换用 Windows OCR")
                    return False           # 让上层用新引擎重跑一帧
                except Exception:
                    self.ocr.set_language("eng")
        self._src_locked = True
        if self.translator is not None:
            self.translator.src_lang = self._src
        self.log("info", f"[ocr] 源语言={self._src}（{'手动' if conf != 'auto' else '自动探测'}）")
        return True

    def ocr_lines(self, bgr):
        """Try the cheap grayscale pass first, escalate only if it looks empty."""
        best = []
        for _name, variant in preprocess.variants(
                bgr, self.cfg["ocr"]["scale"], self.cfg["ocr"]["contrast"],
                self.cfg["ocr"].get("invert", False)):
            lines = self.ocr.recognize(variant)
            if not self._src_locked:
                if self._decide_lang(lines) is False:
                    lines = self.ocr.recognize(variant)       # 换了引擎，重跑一帧
            if lines and sum(len(x) for x in lines) > sum(len(x) for x in best):
                best = lines
            if lines and sum(len(x) for x in lines) >= 6:
                break
        return [langmod.clean(x, self._src) for x in best] if best else best

    def frame_signature(self, bgr):
        g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        return cv2.resize(g, (64, 16), interpolation=cv2.INTER_AREA).astype(np.int16)

    # ------------------------------------------------------------- main loop
    def _run(self, once=False):
        try:
            self._setup()
            self.emit("state", value="running")
            self.log("info", f"[run] box={self.box} interval={self.cfg['capture']['min_interval_ms']}ms")
            self._loop(once)
        except Exception as e:
            self.last_error = str(e)
            self.log("error", f"管线异常：{e}")
            self.emit("state", value="error", msg=str(e))
        finally:
            self.running = False
            self._release()

    # ------------------------------------------------------------ live config
    def apply_src_language(self, value):
        """Resolve the new source language now; next OCR frame re-detects."""
        self.cfg.setdefault("ocr", {})["language"] = str(value or "auto")
        self._src_locked = False
        self._src = "en" if langmod.norm_lang(value) != "ja" else "ja"
        if isinstance(self.ocr, ocr_engine.TesseractOcr):
            self.ocr.set_language(langmod.tess_lang("ja" if self._src == "ja" else "en"))

    def apply_glossary(self, glossary):
        """Hot-reload the name table; the model itself does not need reloading."""
        g = {str(k): str(v) for k, v in (glossary or {}).items() if str(k).strip()}
        self.cfg["glossary"] = dict(g)
        tr = self.translator
        if tr is not None:
            tr.glossary = dict(g)
            impl = getattr(tr, "impl", None)
            if impl is not None and hasattr(impl, "glossary"):
                impl.glossary = dict(g)
            try:
                tr.cache.d.clear()
            except Exception:
                pass
        self.log("info", f"术语表已更新：{len(g)} 条")

    def reload_translator(self):
        """Rebuild the translation backend from cfg (called after the user edits
        backend / API / glossary on the translation page)."""
        try:
            if self.mt is not None:
                self.mt.stop()
        except Exception:
            pass
        self.mt = None
        self.translator = None
        tr = self.cfg.get("translate") or {}
        try:
            from .translate import Translator
            self.translator = Translator(
                tr.get("model_dir") or "", tr.get("max_decoding_length", 128),
                tr.get("beam_size", 1), tr.get("cache_size", 2000),
                self.cfg.get("glossary"), backend=tr.get("backend", "auto"),
                threads=tr.get("threads", 6), max_new_tokens=tr.get("max_new_tokens", 96),
                quantize=tr.get("quantize", True), api=tr.get("api"),
                engine=tr.get("engine", "llm"), youdao={})
            self.mt = _MtWorker(self.translator)
            self.mt.on_delta = self._on_mt_delta
            self.mt.start()
            self.partial_seq = 0
            self.mt_seq = 0
            self.log("info", f"[mt] backend={self.translator.backend}（已应用新设置）")
            return True
        except Exception as e:
            self.log("error", f"翻译后端初始化失败：{e}")
            return False

    def _setup(self):
        self.ocr = self.make_ocr(self.cfg)
        self.log("info", f"[ocr] engine={self.ocr.name} lang={self.cfg['ocr'].get('language')}")
        tr = self.cfg["translate"]
        try:
            from .translate import Translator
            self.translator = Translator(
                tr.get("model_dir") or "", tr.get("max_decoding_length", 128),
                tr.get("beam_size", 1), tr.get("cache_size", 2000),
                self.cfg.get("glossary"), backend=tr.get("backend", "auto"),
                threads=tr.get("threads", 6), max_new_tokens=tr.get("max_new_tokens", 96),
                quantize=tr.get("quantize", True), api=tr.get("api"),
                engine=tr.get("engine", "llm"), youdao={})
            self.mt = _MtWorker(self.translator)
            self.mt.on_delta = self._on_mt_delta
            self.mt.start()
            self.log("info", f"[mt] backend={self.translator.backend}")
        except Exception as e:
            self.translator = None
            self.log("error", f"翻译后端初始化失败：{e}")
        self.source = capture_mod.Capture("auto")
        if self.window:
            self.source.target_hwnd = self.window[0]
        d = self.cfg["dedup"]
        self.settler = Settler(float(d.get("hold_ms", 50)), float(d.get("hold_no_end_ms", 1000)),
                               int(d.get("min_chars", 2)))

    def _loop(self, once=False):
        d = self.cfg["dedup"]
        sig_threshold = float(d.get("sig_threshold", 0.05))
        force_busy = float(d.get("force_ms", 350)) / 1000.0
        force_idle = float(d.get("force_idle_ms", 1500)) / 1000.0
        interval = self.cfg["capture"]["min_interval_ms"] / 1000.0
        while not self.stopping.is_set():
            t0 = time.perf_counter()
            self._tick(once=once, sig_threshold=sig_threshold,
                       force_busy=force_busy, force_idle=force_idle)
            self._frames += 1
            self.emit("stats", frames=self._frames, ocr_ms=self._ocr_ms,
                      mt_ms=self._mt_ms, partials=self._partials)
            if once:
                break
            dt = time.perf_counter() - t0
            if dt < interval:
                time.sleep(interval - dt)
        # a user stop must not sit here for 20 s waiting on the last API call
        if self.mt and not self.stopping.is_set() and not self.exit_reason:
            r = self._wait_final(20)
            if r:
                self._caption(r[1], r[2], r[3], r[4])
        self.emit("state", value="idle", msg=self.exit_reason)

    def _tick(self, once, sig_threshold, force_busy, force_idle):
        if self.source is None or self.stopping.is_set():
            return
        # 1. follow the game window (start late / move / resize / restart)
        self._watch()

        # 2. paused when the game is not the foreground window
        live = self._is_live()
        if not live:
            if not self._paused:
                self._paused = True
                self.log("info", "[run] 游戏窗口不在前台，已暂停")
                self.emit("state", value="paused", msg="游戏窗口不在前台")
            if self.settler:
                self.settler.reset()
            self._reset_partial()
            time.sleep(0.4)
            return
        if self._paused:
            self._paused = False
            self.emit("state", value="running")
            self.prev_sig = None

        # 3. translations that landed meanwhile
        if self.mt:
            res = self.mt.take()
            if res:
                self._handle_result(res)
            if self.promote and time.time() > self.promote[1]:
                self.promote = None
                self.mt_seq = self.mt.submit(self.last_text or "", self.speaker, "final")

        if not self.box:
            self.recompute_box()
        frame = self.source.grab(self.box)
        if frame is None:
            time.sleep(0.05)
            return

        sig = self.frame_signature(frame)
        changed = True
        if self.prev_sig is not None and self.prev_sig.shape == sig.shape:
            changed = float(np.abs(sig - self.prev_sig).mean()) > sig_threshold
        now = time.time()
        busy = bool(self.settler and self.settler.text != self.committed)
        force = force_busy if busy else force_idle
        if not (changed or (now - self.last_ocr_t) >= force):
            return

        self.prev_sig = sig
        t_ocr = time.perf_counter()
        lines = self.ocr_lines(frame)
        self._ocr_ms = (time.perf_counter() - t_ocr) * 1000
        speaker, body = normalize_text(lines)
        self.last_text, self.speaker = body, speaker
        self.last_ocr_t = time.time()
        self.emit("frame", bgr=frame, text=body, speaker=speaker or "",
                  ocr_ms=int(self._ocr_ms))
        if self.cfg.get("log", {}).get("verbose_ocr", True):
            self.log("ocr", f"[ocr] {self._ocr_ms:4.0f}ms {body}")

        ready = self.settler.feed(body, self.last_ocr_t)
        if not ready:
            self._maybe_partial(body)
            return
        self._commit(once)

    # ------------------------------------------------------------- pieces
    def _watch(self):
        if not self.cfg["window"].get("follow", True):
            return
        now = time.time()
        if now - self.last_relocate < 1.0:
            return
        self.last_relocate = now
        hwnd = self.window[0] if self.window else 0
        gone = bool(hwnd) and not win_utils.is_window(hwnd)
        if gone and self.pid and not win_utils.pid_alive(self.pid):
            self._auto_stop("游戏已退出")
            return
        if not hwnd or gone or win_utils.is_minimized(hwnd):
            had = self.window
            if self.locate(quiet=True) and self.window:
                if self.source:
                    self.source.target_hwnd = self.window[0]
                self.emit("window", hwnd=self.window[0], title=self.window[1],
                          client=list(self.window[2]), box=self.box)
                self.log("watch", f"[watch] 已重新锁定 {self.window[1]!r}" if had
                         else f"[watch] 发现游戏窗口 {self.window[1]!r}")
            return
        r = win_utils.client_rect(hwnd)
        if not r or self.window[2] == r:
            return
        self.window = (hwnd, self.window[1], r)
        self.recompute_box()
        self.emit("window", hwnd=hwnd, title=self.window[1], client=list(r), box=self.box)
        self.log("watch", f"[watch] 窗口移动/缩放 -> client={r}")

    def _is_live(self):
        if not self.source:
            return False
        if not self.source.is_active():
            return False
        if self.box:
            cx = (self.box[0] + self.box[2]) // 2
            cy = (self.box[1] + self.box[3]) // 2
            if self.window:
                return win_utils.covers_point(self.window[0], cx, cy)
        return True

    def _commit(self, once):
        settled = self.last_text
        settle_ms = (time.time() - self.settler.since) * 1000
        self.pending_settle = settle_ms
        self.committed = settled
        self.settler.mark_committed(settled)
        self.log("mt", f"[settle] {settle_ms:4.0f}ms -> {settled!r}")
        if self.mt:
            if (self.last_partial_en and settled.startswith(self.last_partial_en)
                    and self.last_partial_zh and len(self.last_partial_en) >= 0.6 * len(settled)):
                self._caption(self.last_partial_en, self.speaker, self.last_partial_zh,
                              0.0, provisional=True)
            if self.last_partial_en == settled and self.last_partial_zh:
                self._caption(settled, self.speaker, self.last_partial_zh, 0.0)
                self.mt_seq = self.partial_seq
            elif self.partial_text == settled and self.partial_seq > 0:
                self.promote = (self.partial_seq, time.time() + 1.5)
                self.mt_seq = self.partial_seq
            else:
                self.mt_seq = self.mt.submit(settled, self.speaker, "final")
        else:
            self._caption(settled, self.speaker, self.last_text, 0.0)
        self.last_partial_en = ""
        self.last_partial_zh = ""
        self._reset_partial()
        if once:
            r = self._wait_final(30)
            if r:
                self._caption(r[1], r[2], r[3], r[4])

    def _on_mt_delta(self, seq, en, speaker, acc):
        """流式增量：把累积译文实时推给界面（灰字），定稿后由 caption 覆盖。"""
        if seq <= 0 or seq < self.mt_seq:
            return
        acc = (acc or "").strip()
        if not acc:
            return
        disp = f"{speaker}：{acc}" if speaker else acc
        if disp == getattr(self, "_last_delta", None):
            return
        self._last_delta = disp
        self.shown_seq = max(self.shown_seq, seq)
        self.emit("caption_delta", seq=seq, text=disp)

    def _caption(self, en, speaker, zh, mt_ms, provisional=False):
        if zh and speaker:
            disp = f"{speaker}：{zh}"
        else:
            disp = zh or en or ""
        if not disp:
            return
        self._mt_ms = mt_ms
        self._last_delta = None
        self.emit("caption", text=disp, provisional=bool(provisional), ms=int(mt_ms))
        # 定稿且已有译文时才进「识别历史」：半句和空译文都不记
        if not provisional and zh:
            key = (en or "", zh)
            if key != getattr(self, "_last_hist", None):
                self._last_hist = key
                self.emit("history", ts=time.time(), speaker=speaker or "",
                          en=en or "", zh=zh, ms=int(mt_ms))

    def _handle_result(self, res):
        seq, en, speaker, zh, ms, kind = res
        if seq < self.shown_seq:
            return
        self.shown_seq = seq
        settled = self.committed or ""
        cur = settled or (self.settler.text if self.settler else "")
        if kind == "partial" and cur and not (cur.startswith(en) or en.startswith(cur)):
            return
        if kind == "partial":
            self.last_partial_en, self.last_partial_zh = en, zh
            if self.promote and self.promote[0] == seq:
                self.promote = None
                self._caption(en, speaker, zh, ms)
                return
        self._caption(en, speaker, zh, ms,
                      provisional=(kind == "partial" and en != settled))

    def _maybe_partial(self, body):
        pc = self._pc
        if not pc.get("enabled", True) or self.mt is None or not self.translator:
            return
        if not body or body == self.committed or len(body) < int(pc.get("min_chars", 6)):
            return
        if self.partial_count >= int(pc.get("max_per_line", 4)):
            return
        if self.mt.busy():
            return
        now = self.last_ocr_t
        if now - self.partial_t < int(pc.get("min_interval_ms", 350)) / 1000.0:
            return
        grew = len(body) - len(self.partial_text)
        if self.partial_text and grew < int(pc.get("min_chars", 6)) and body[-1:] not in ".,!?;:":
            return
        self.partial_t = now
        self.partial_count += 1
        self._partials += 1
        self.partial_text = body
        self.partial_seq = self.mt.submit(body, self.speaker, "partial")

    def _reset_partial(self):
        self.partial_text = ""
        self.partial_seq = 0
        self.partial_count = 0
        self.partial_t = 0.0

    def _wait_final(self, timeout=20):
        deadline = time.time() + timeout
        while time.time() < deadline and not self.stopping.is_set():
            r = self.mt.take() if self.mt else None
            if r and r[0] >= self.mt_seq:
                return r
            time.sleep(0.05)
        return None

    # ------------------------------------------------------------- one-shot
    def test_ocr(self):
        """Grab the current box once and OCR it - used by the region page."""
        box = self.region_pixels()
        if not box:
            return None, 0, "还没有可识别的区域"
        ocr = self.make_ocr(self.cfg)
        src = capture_mod.Capture("auto")
        t0 = time.perf_counter()
        frame = src.grab(box)
        ms = (time.perf_counter() - t0) * 1000
        src.close()
        if frame is None:
            return None, 0, "截图失败"
        t1 = time.perf_counter()
        lines = []
        for _n, variant in preprocess.variants(frame, self.cfg["ocr"]["scale"],
                                               self.cfg["ocr"]["contrast"],
                                               self.cfg["ocr"].get("invert", False)):
            lines = ocr.recognize(variant)
            if lines:
                break
        ms = (time.perf_counter() - t1) * 1000
        speaker, body = normalize_text(lines)
        return {"frame": frame, "lines": lines, "speaker": speaker, "body": body,
                "ms": int(ms)}, ms, ""
