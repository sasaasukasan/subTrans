"""EN -> ZH translation for the subtitle pipeline.

Two backends:
  * "torch"      – transformers MarianMT (fp32, CPU). Best quality; ~150-350 ms.
  * "ctranslate2"– the same model converted by CTranslate2. Faster (~40-90 ms)
                    but quantised variants showed repetition loops in our tests,
                    so it is only used when explicitly selected.

Public API (kept stable for src/main.py):
    Translator(model_dir, max_decoding_length=128, beam_size=1,
               cache_size=2000, glossary=None, backend="auto")
        .translate(text) -> str
        .translate_batch(list[str]) -> list[str]
"""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import socket
import uuid
import ssl
import re
import threading
import time

from .logutil import note
import urllib.error
import urllib.parse
import urllib.request
from collections import deque

_CJK = re.compile(r"[\u4e00-\u9fff]")

# DSH keeps the provider key here (plain yaml, `refs:` section).
_DSH_CRED = os.path.join(os.path.expanduser("~"), ".dsh", ".credentials.yaml")


def load_dsh_api_key() -> str:
    """DEEPSEEK_API_KEY from the DSH credential store, or ''."""
    try:
        with open(_DSH_CRED, encoding="utf-8", errors="replace") as f:
            txt = f.read()
    except OSError:
        return ""
    m = re.search(r"DEEPSEEK_API_KEY\s*:\s*([^\s#]+)", txt)
    return m.group(1).strip().strip("\"'") if m else ""
_ELLIPSIS = re.compile(r"\s*(?:\.{3,}|…+)\s*")


def resolve_api_key(api_cfg=None) -> tuple:
    """(key, where it came from) — config, then env, then the DSH store."""
    api_cfg = dict(api_cfg or {})
    key = (api_cfg.get("api_key") or "").strip()
    if key:
        return key, "config"
    key = (os.environ.get("DEEPSEEK_API_KEY") or "").strip()
    if key:
        return key, "env"
    key = load_dsh_api_key()
    if key:
        return key, "dsh"
    return "", ""


def api_probe(api_cfg=None, text="Rikka, are you alright?", timeout=None) -> dict:
    """One-shot translation through the chat-completions API.

    Returns {"ok": bool, "ms": float, "zh": str, "error": str, "source": str}.
    Used by the translation settings page's 测试连接 button.
    """
    api_cfg = dict(api_cfg or {})
    key, source = resolve_api_key(api_cfg)
    out = {"ok": False, "ms": 0.0, "zh": "", "error": "", "source": source, "model": ""}
    if not key:
        out["error"] = "没有 API key（config / 环境变量 / DSH 凭据里都没有）"
        return out
    be = _ApiBackend(base_url=api_cfg.get("base_url", "https://api.deepseek.com/v1"),
                     model=api_cfg.get("model", "deepseek-chat"),
                     api_key=key,
                     timeout=float(timeout or api_cfg.get("timeout", 15)),
                     temperature=float(api_cfg.get("temperature", 0.3)),
                     glossary=api_cfg.get("glossary") or {})
    out["model"] = be.model
    t0 = time.perf_counter()
    try:
        zh = be.run_ctx(text, [])
        out["ms"] = (time.perf_counter() - t0) * 1000.0
        out["zh"] = zh
        out["ok"] = bool(zh)
        if not zh:
            out["error"] = "服务器返回了空内容"
    except Exception as exc:
        out["ms"] = (time.perf_counter() - t0) * 1000.0
        out["error"] = f"{type(exc).__name__}: {exc}"
    return out


def normalize_input(text: str) -> str:
    """Make OCR output friendlier for the MT model.

    The model treats '...' as a hard sentence boundary and emits EOS right
    after it ("I... Rikka, ..." -> "我..."), so ellipses become a plain space.
    """
    t = text.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")
    t = _ELLIPSIS.sub(" ", t)
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"\s+([,.!?;:])", r"\1", t)
    return t.strip(" \"'")


def has_cjk(text: str) -> bool:
    return len(_CJK.findall(text)) >= max(2, len(text) // 4)


def _postprocess(zh: str) -> str:
    zh = zh.strip().strip('"').strip()
    zh = re.sub(r"\s+([，。！？；：、）])", r"\1", zh)
    zh = re.sub(r"([（])\s+", r"\1", zh)
    return zh


class _LruCache:
    def __init__(self, capacity: int):
        self.cap = max(16, int(capacity))
        self.d = {}
        self.lock = threading.Lock()

    def get(self, k):
        with self.lock:
            return self.d.get(k)

    def put(self, k, v):
        with self.lock:
            if len(self.d) >= self.cap:
                for old in list(self.d)[: self.cap // 4]:
                    self.d.pop(old, None)
            self.d[k] = v


class _TorchBackend:
    name = "torch"

    def __init__(self, model_dir: str, num_beams: int, no_repeat_ngram: int,
                 max_new_tokens: int, threads: int, quantize: bool = True):
        import torch
        from transformers import MarianMTModel, MarianTokenizer

        torch.set_num_threads(max(1, int(threads)))
        self.torch = torch
        self.tok = MarianTokenizer.from_pretrained(model_dir, local_files_only=True)
        self.model = MarianMTModel.from_pretrained(model_dir, local_files_only=True)
        self.model.eval()
        if quantize:
            # dynamic int8 on the Linear layers: ~20-40% faster on CPU, quality
            # indistinguishable on the sentences we tested.
            try:
                self.model = torch.quantization.quantize_dynamic(
                    self.model, {torch.nn.Linear}, dtype=torch.qint8)
            except Exception as e:  # noqa: BLE001
                note(f"[mt] dynamic quantization skipped ({e})")
        self.beams = max(1, int(num_beams))
        self.no_repeat = int(no_repeat_ngram)
        self.max_new_tokens = int(max_new_tokens)
        self.run(["Hello there."])  # warm up thread pool / kernels

    def _n(self, texts):
        # tokens needed grows with source length; cap keeps a runaway decode cheap
        n = max(24, max(len(t.split()) for t in texts) * 3 + 12)
        return int(min(self.max_new_tokens, n))

    def run(self, texts):
        batch = self.tok(list(texts), return_tensors="pt", padding=True,
                         truncation=True, max_length=256)
        with self.torch.inference_mode():
            out = self.model.generate(
                **batch,
                num_beams=self.beams,
                max_new_tokens=self._n(texts),
                no_repeat_ngram_size=self.no_repeat,
                repetition_penalty=1.05,
            )
        return [self.tok.decode(o, skip_special_tokens=True) for o in out]


class _Ct2Backend:
    name = "ctranslate2"

    def __init__(self, model_dir: str, num_beams: int, max_decoding_length: int, threads: int):
        import ctranslate2
        import sentencepiece as spm

        self.sp_src = spm.SentencePieceProcessor(model_file=os.path.join(model_dir, "source.spm"))
        self.sp_tgt = spm.SentencePieceProcessor(model_file=os.path.join(model_dir, "target.spm"))
        self.tr = ctranslate2.Translator(model_dir, device="cpu", compute_type="float32",
                                         inter_threads=1, intra_threads=max(1, int(threads)))
        self.beams = max(1, int(num_beams))
        self.max_len = int(max_decoding_length)

    def run(self, texts):
        batch = [self.sp_src.encode(t, out_type=str) for t in texts]
        res = self.tr.translate_batch(batch, beam_size=self.beams,
                                      max_decoding_length=self.max_len,
                                      no_repeat_ngram_size=3)
        return [self.sp_tgt.decode(r.hypotheses[0]) for r in res]


def _detect_backend(model_dir: str) -> str:
    if os.path.isfile(os.path.join(model_dir, "model.bin")) and \
       os.path.isfile(os.path.join(model_dir, "shared_vocabulary.json")):
        return "ctranslate2"
    return "torch"


class _ApiBackend:
    """Chat-completions backend (DeepSeek / any OpenAI-compatible endpoint).

    Unlike the Marian backends this one can use the previous lines as context,
    which is where most of the quality gain comes from.
    """
    name = "api"
    uses_context = True

    SYS = ("你是日式视觉小说（Galgame）的资深中文本地化译者，"
           "把玩家看到的英文台词译成自然、口语化的简体中文。")

    def __init__(self, base_url="https://api.deepseek.com/v1", model="deepseek-chat",
                 api_key="", timeout=15.0, temperature=0.3, glossary=None):
        self.base_url = str(base_url).rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = float(timeout)
        self.temperature = float(temperature)
        self.glossary = dict(glossary or {})

    def prompt(self, text, recent):
        ja = getattr(self, "src_lang", "en") == "ja"
        rules = ["规则：",
                 "1. 只输出译文本身：不要解释、不要加引号、不要附带原文。",
                 "2. 保留说话人的语气与停顿，省略号用“……”。",
                 ("3. 人名/专有名词按下表翻译；表中没有的保留日文原文。" if ja
                  else "3. 人名按下表翻译；表中没有的人名保留英文。"),
                 "4. 不扩写、不漏译，不添加原文没有的信息。"]
        if ja:
            rules.append("5. 原文是日语：译成简体中文，口语自然，敬语不要逐字直译。")
        if self.glossary:
            rules.append("人名表：" + "，".join(f"{k}={v}" for k, v in self.glossary.items()))
        parts = ["\n".join(rules)]
        if recent:
            lines = ["上文（仅用于判断指代和语气，不要翻译）："]
            for en, zh in recent:
                lines.append(f"EN: {en}\nZH: {zh}")
            parts.append("\n".join(lines))
        parts.append("待译台词：\n" + text)
        return "\n\n".join(parts)

    def run_ctx(self, text, recent, on_delta=None):
        body = json.dumps({
            "model": self.model,
            "messages": [{"role": "system", "content": self.SYS},
                         {"role": "user", "content": self.prompt(text, recent)}],
            "temperature": self.temperature,
            "max_tokens": 512,
            "stream": bool(on_delta),
        }, ensure_ascii=False).encode("utf-8")
        if on_delta is not None:
            return self._post_stream(body, on_delta)
        last = None
        for attempt in range(2):
            try:
                return self._post(body)
            except Exception as exc:  # one retry: CN links drop the odd TLS handshake
                last = exc
                time.sleep(0.2)
        raise last

    def _post(self, body):
        """POST over a forced-IPv4 TLS socket.

        api.deepseek.com advertises IPv6 first and on this machine the IPv6
        route stalls in the TLS handshake for 10-25 s, so resolve IPv4 only.
        """
        u = urllib.parse.urlsplit(self.base_url)
        host = u.hostname
        port = u.port or (443 if u.scheme == "https" else 80)
        path = (u.path.rstrip("/") or "") + "/chat/completions"
        infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
        _, _, _, _, addr = infos[0]
        raw = socket.create_connection(addr, timeout=self.timeout)
        ctx = ssl.create_default_context()
        sock = ctx.wrap_socket(raw, server_hostname=host)
        sock.settimeout(self.timeout)
        conn = http.client.HTTPSConnection(host, port, timeout=self.timeout)
        conn.sock = sock
        try:
            conn.request("POST", path, body=body,
                         headers={"Content-Type": "application/json",
                                  "Authorization": "Bearer " + self.api_key,
                                  "Connection": "close"})
            resp = conn.getresponse()
            data = resp.read()
            if resp.status != 200:
                raise RuntimeError(f"HTTP {resp.status}: {data[:160]!r}")
            return json.loads(data.decode("utf-8"))["choices"][0]["message"]["content"].strip()
        finally:
            conn.close()


    def _post_stream(self, body, on_delta):
        """SSE 流式：边收边回调（累积文本），返回完整译文。"""
        u = urllib.parse.urlsplit(self.base_url)
        host = u.hostname
        port = u.port or (443 if u.scheme == "https" else 80)
        path = (u.path.rstrip("/") or "") + "/chat/completions"
        infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
        _, _, _, _, addr = infos[0]
        raw = socket.create_connection(addr, timeout=self.timeout)
        ctx = ssl.create_default_context()
        sock = ctx.wrap_socket(raw, server_hostname=host)
        sock.settimeout(self.timeout)
        conn = http.client.HTTPSConnection(host, port, timeout=self.timeout)
        conn.sock = sock
        acc = ""
        try:
            conn.request("POST", path, body=body,
                         headers={"Content-Type": "application/json",
                                  "Authorization": "Bearer " + self.api_key,
                                  "Accept": "text/event-stream",
                                  "Connection": "close"})
            resp = conn.getresponse()
            if resp.status != 200:
                data = resp.read()
                raise RuntimeError(f"HTTP {resp.status}: {data[:160]!r}")
            while True:
                line = resp.readline()
                if not line:
                    break
                line = line.strip()
                if not line or not line.startswith(b"data:"):
                    continue
                payload = line[5:].strip()
                if payload == b"[DONE]":
                    break
                try:
                    obj = json.loads(payload.decode("utf-8"))
                except Exception:
                    continue
                for ch in obj.get("choices") or []:
                    piece = (ch.get("delta") or {}).get("content") or ""
                    if piece:
                        acc += piece
                        try:
                            on_delta(acc)
                        except Exception:
                            pass
            return acc.strip()
        finally:
            conn.close()


class _YoudaoBackend:
    """有道智云：单句翻译，无上下文；失败由 Translator 回退到大模型后端。"""
    name = "youdao"
    uses_context = False

    ENDPOINT = "https://openapi.youdao.com/api"
    LANG_FROM = "en"
    LANG_TO = "zh-CHS"

    def __init__(self, app_key="", app_secret="", endpoint=None, timeout=10.0):
        self.app_key = str(app_key or "").strip()
        self.app_secret = str(app_secret or "").strip()
        self.endpoint = (endpoint or self.ENDPOINT).strip()
        self.timeout = float(timeout)

    @staticmethod
    def truncate(q: str) -> str:
        return q if len(q) <= 20 else q[:10] + str(len(q)) + q[-10:]

    def sign(self, q: str, salt: str, curtime: str) -> str:
        raw = self.app_key + self.truncate(q) + salt + curtime + self.app_secret
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _one(self, text: str) -> str:
        if not (self.app_key and self.app_secret):
            raise RuntimeError("有道 appKey/appSecret 未配置")
        salt = str(uuid.uuid4())
        curtime = str(int(time.time()))
        form = urllib.parse.urlencode({
            "q": text,
            "from": self.LANG_FROM,
            "to": self.LANG_TO,
            "appKey": self.app_key,
            "salt": salt,
            "curtime": curtime,
            "sign": self.sign(text, salt, curtime),
            "signType": "v3",
        }).encode("utf-8")
        u = urllib.parse.urlsplit(self.endpoint)
        conn = http.client.HTTPSConnection(u.hostname, u.port or 443, timeout=self.timeout)
        try:
            conn.request("POST", u.path or "/", body=form,
                         headers={"Content-Type": "application/x-www-form-urlencoded",
                                  "Connection": "close"})
            resp = conn.getresponse()
            data = resp.read()
            if resp.status != 200:
                raise RuntimeError(f"HTTP {resp.status}: {data[:160]!r}")
            obj = json.loads(data.decode("utf-8"))
            if str(obj.get("errorCode", "0")) != "0":
                raise RuntimeError(f"有道错误码 {obj.get('errorCode')}")
            tr = obj.get("translation") or []
            return (tr[0] if tr else "").strip()
        finally:
            conn.close()

    def run(self, texts):
        return [self._one(t) for t in texts]

    def run_ctx(self, text, recent, on_delta=None):
        return self._one(text)


class _YoudaoFreeBackend:
    """有道翻译「免费网页版」：走桌面词典的公开接口，不需要 key。

    非官方接口，随时可能失效或被限流；失败由 Translator 回退到大模型。
    """
    name = "youdao_free"
    uses_context = False

    ENDPOINT = "https://dict.youdao.com/dicttranslate"
    SALT = "cybibtzhdwayqjmrncst"

    def __init__(self, timeout=10.0):
        self.timeout = float(timeout or 10)

    def _one(self, text: str) -> str:
        import secrets
        tm = str(int(time.time() * 1000))
        raw = f"client=deskdict&mysticTime={tm}&product=deskdict&key={self.SALT}"
        sign = hashlib.md5(raw.encode("utf-8")).hexdigest()
        seed = secrets.token_hex(8)
        rid = seed + "0123456789abcdef"[sum(seed.encode()) % 16]
        params = {
            "keyfrom": "deskdict.main", "client": "deskdict",
            "from": ("ja" if getattr(self, "src_lang", "en") == "ja" else "en"), "to": "zh-CHS",
            "keyid": "deskdict", "mysticTime": tm,
            "pointParam": "client,product,mysticTime", "sign": sign,
            "domain": "0", "useTerm": "false", "noCheckPrivate": "false", "recTerms": "[]",
            "id": rid, "vendor": "fanyiweb_navigation", "in": "YoudaoDict_fanyiweb_navigation",
            "appVer": "11.2.0.0", "appZengqiang": "0", "abTest": "0", "model": "LENOVO",
            "screen": "1920*1080", "OsVersion": "10.0.19045", "network": "none",
            "mid": "windows10.0.19045", "appVersion": "11.2.0.0",
            "product": "deskdict", "source": "mine_transtab_realtime",
        }
        url = self.ENDPOINT + "?" + urllib.parse.urlencode(params)
        data = urllib.parse.urlencode({"i": text}).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers={
            "User-Agent": "Youdao Desktop Dict (Windows NT 10.0)",
            "Content-Type": "application/x-www-form-urlencoded",
            "Cookie": "DESKDICT_VENDOR=unknown",
            "Accept": "*/*",
        })
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            obj = json.loads(resp.read().decode("utf-8", "replace"))
        lines = obj.get("translateResult")
        if not lines:
            raise RuntimeError(f"有道网页版无结果: {str(obj)[:120]}")
        return "".join("".join(seg.get("tgt", "") for seg in line) for line in lines).strip()

    def run(self, texts):
        return [self._one(t) for t in texts]

    def run_ctx(self, text, recent, on_delta=None):
        return self._one(text)


class Translator:
    def __init__(self, model_dir, max_decoding_length=128, beam_size=1,
                 cache_size=2000, glossary=None, backend="auto", threads=6,
                 max_new_tokens=96, no_repeat_ngram_size=3, quantize=True,
                 api=None, engine=None, youdao=None):
        self.model_dir = model_dir
        self.glossary = {str(k): str(v) for k, v in (glossary or {}).items()}
        self.cache = _LruCache(cache_size)
        self.lock = threading.Lock()
        self._local_args = (max_decoding_length, beam_size, no_repeat_ngram_size,
                            max_new_tokens, threads, quantize)
        api = dict(api or {})
        self._recent = deque(maxlen=max(0, int(api.get("context_lines", 2))))
        self._fallback = None
        self.src_lang = "en"          # en | ja，pipeline 探测后写入
        self.last_error = ""
        key, key_source = resolve_api_key(api)
        self.key_source = key_source
        self.engine = (engine or "llm").lower()
        self._api_cfg = dict(api)
        self._api_key = key
        yd = dict(youdao or {})
        yd_ready = bool(str(yd.get("app_key") or "").strip() and
                        str(yd.get("app_secret") or "").strip())
        if self.engine == "youdao_free":
            self.impl = _YoudaoFreeBackend(float(yd.get("timeout", 10) or 10))
            self.backend = "youdao_free"
            self.load_ms = 0.0
            self._fallback = None
            return
        if self.engine == "youdao" and yd_ready:
            self.impl = _YoudaoBackend(yd.get("app_key", ""), yd.get("app_secret", ""),
                                       yd.get("endpoint"), yd.get("timeout", 10))
            self.backend = "youdao"
            self.load_ms = 0.0
            self._fallback = None
            return
        if self.engine == "youdao" and not yd_ready:
            # 没填有道 key 就别每句先失败一次：直接走大模型接口
            note("[mt] 有道 key 未配置 -> 直接用大模型接口")
            self.engine = "llm"
        backend = (backend or "auto").lower()
        use_api = backend == "api" or (backend == "auto" and bool(key))
        t0 = time.perf_counter()
        if use_api and not key:
            note("[mt] api backend requested but no API key -> local model")
            use_api = False
        if use_api:
            self.impl = _ApiBackend(base_url=api.get("base_url", "https://api.deepseek.com/v1"),
                                    model=api.get("model", "deepseek-chat"),
                                    api_key=key,
                                    timeout=api.get("timeout", 15),
                                    temperature=api.get("temperature", 0.3),
                                    glossary=self.glossary)
            self.backend = "api"
        else:
            self.impl = self._make_local(backend)
            self.backend = self.impl.name
        self.load_ms = (time.perf_counter() - t0) * 1000
        if self.backend == "api" and api.get("warmup", True):
            # first HTTPS round trip can take seconds (DNS+TLS); do it now
            threading.Thread(target=self._warmup, daemon=True).start()

    def _warmup(self):
        try:
            self.impl.run_ctx("Hello.", [])
        except Exception:
            pass

    def _make_local(self, backend="auto"):
        md, beams, ngram, max_new, threads, quant = self._local_args
        b = backend
        if b in ("auto", "ct2", "ctranslate2"):
            b = _detect_backend(self.model_dir)
        if b == "ctranslate2":
            return _Ct2Backend(self.model_dir, beams, md, threads)
        return _TorchBackend(self.model_dir, beams, ngram, max_new, threads, quant)

    def _ensure_fallback(self):
        """Build a fallback lazily: LLM backend first (if a key exists), else local model."""
        if getattr(self, "backend", "") in ("youdao", "youdao_free") and self._api_key:
            if self._fallback is None:
                self._fallback = _ApiBackend(
                    base_url=self._api_cfg.get("base_url", "https://api.deepseek.com/v1"),
                    model=self._api_cfg.get("model", "deepseek-chat"),
                    api_key=self._api_key,
                    timeout=self._api_cfg.get("timeout", 15),
                    temperature=self._api_cfg.get("temperature", 0.3),
                    glossary=self.glossary)
            return self._fallback
        if self._fallback is None:
            try:
                self._fallback = self._make_local("auto")
            except Exception:
                self._fallback = False
        return None if self._fallback is False else self._fallback

    def reset_context(self):
        """Forget the dialogue context and the cache (called when a run stops)."""
        try:
            self._recent.clear()
        except Exception:
            pass
        try:
            self.cache.d.clear()
        except Exception:
            pass

    def translate(self, text: str, on_delta=None) -> str:
        text = (text or "").strip()
        if not text:
            return ""
        # 日语原文也含汉字：只有英文源才把"已是中文"当作跳过条件
        if getattr(self, "src_lang", "en") != "ja" and has_cjk(text):
            return text
        hit = self.cache.get(text)
        if hit is not None:
            return hit
        norm = normalize_input(text) or text
        # 免费有道只做 英->中；日语自动改走大模型接口
        if getattr(self, "src_lang", "en") == "ja" and isinstance(
                self.impl, _YoudaoFreeBackend):
            alt = self._ensure_fallback()
            if alt is not None:
                note("[mt] 日语原文：免费有道不支持，改用大模型接口")
                self.impl, self.backend = alt, "api"
        zh = ""
        if hasattr(self.impl, "src_lang"):
            self.impl.src_lang = getattr(self, "src_lang", "en")
        with self.lock:
            try:
                if getattr(self.impl, "uses_context", False):
                    zh = self.impl.run_ctx(norm, list(self._recent), on_delta=on_delta)
                else:
                    zh = self.impl.run([norm])[0]
            except Exception as exc:
                self.last_error = f"{type(exc).__name__}: {exc}"
                note(f"[mt] {self.backend} failed ({self.last_error[:80]}) -> fallback")
                fb = self._ensure_fallback()
                if fb is not None:
                    if getattr(fb, "uses_context", False):
                        zh = fb.run_ctx(norm, list(self._recent), on_delta=on_delta)
                    else:
                        zh = fb.run([norm])[0]
        zh = self._glossary(_postprocess(zh or ""))
        if zh:
            self.cache.put(text, zh)
            if self._recent.maxlen:
                self._recent.append((norm, zh))
        return zh

    def translate_batch(self, texts):
        if getattr(self.impl, "uses_context", False):
            return [self.translate(t) for t in texts]
        out = [""] * len(texts)
        todo, idx, keys = [], [], []
        for i, t in enumerate(texts):
            t = (t or "").strip()
            if not t:
                continue
            if has_cjk(t):
                out[i] = t
                continue
            hit = self.cache.get(t)
            if hit is not None:
                out[i] = hit
                continue
            todo.append(normalize_input(t) or t)
            keys.append(t)
            idx.append(i)
        if todo:
            with self.lock:
                zh = self.impl.run(todo)
            for i, key, tr in zip(idx, keys, zh):
                tr = self._glossary(_postprocess(tr))
                self.cache.put(key, tr)
                out[i] = tr
        return out

    def _glossary(self, zh: str) -> str:
        for k, v in self.glossary.items():
            if k and k != v:
                zh = zh.replace(k, v)
        return zh
