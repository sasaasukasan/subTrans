"""翻译设置页：后端选择、API 参数与连通性测试、上下文与节奏、术语表。

Saving writes `config.json` and, when the pipeline is running, reloads the
translation backend in place (OCR keeps running, only the MT worker restarts).
"""
from __future__ import annotations

import json
import os

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox,
                               QDoubleSpinBox, QFileDialog, QFormLayout,
                               QGroupBox, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QMessageBox, QPushButton, QScrollArea,
                               QSizePolicy, QSpinBox, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from core import config as cfgmod
from core import lang as langmod
from core import translate as trmod

class ProbeThread(QThread):
    done = Signal(dict)

    def __init__(self, api_cfg, parent=None):
        super().__init__(parent)
        self.api_cfg = dict(api_cfg or {})

    def run(self):
        try:
            res = trmod.api_probe(self.api_cfg)
        except Exception as exc:  # never let the thread die silently
            res = {"ok": False, "ms": 0.0, "zh": "", "error": repr(exc), "source": ""}
        self.done.emit(res)


class TranslatePage(QWidget):
    def __init__(self, state, parent=None):
        super().__init__(parent)
        self.state = state
        self._probe = None

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel("翻译设置")
        title.setStyleSheet("font-size:15px;font-weight:600;")
        self.lbl_status = QLabel("")
        self.lbl_status.setStyleSheet("color:#7f8b99;font-size:11px;")
        self.btn_default = QPushButton("恢复默认")
        head.addWidget(title)
        head.addSpacing(10)
        head.addWidget(self.lbl_status, 1)
        head.addWidget(self.btn_default)
        root.addLayout(head)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QScrollArea.NoFrame)
        holder = QWidget()
        col = QVBoxLayout(holder)
        col.setContentsMargins(0, 0, 8, 0)
        col.setSpacing(10)

        # ------------------------------------------------ 说明（本地模型已移除）
        note = QLabel("翻译只走 API。本地模型（transformers / CT2）已移除，"
                      "如需恢复请改 config.json 的 translate.backend。")
        note.setWordWrap(True)
        note.setStyleSheet("color:#6b7480;font-size:11px;")
        col.addWidget(note)


        # ------------------------------------------------ 引擎选择
        g_engine = QGroupBox("识别语言")
        ef = QFormLayout(g_engine)
        ef.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        ef.setLabelAlignment(Qt.AlignRight)
        # 只保留大模型接口：引擎不可选

        self.cb_src = QComboBox()
        self.cb_src.addItem("自动检测", "auto")
        self.cb_src.addItem("英语", "en")
        self.cb_src.addItem("日语", "ja")
        self.cb_src.setToolTip("OCR 用来识别的语言，同时也是翻译的源语言。\n"
                               "自动检测：每次开始识别先试一帧日语模型，认出假名就用日语。")
        from core import features
        if features.JA_OCR_ENABLED:
            ef.addRow("源语言", self.cb_src)
        else:
            # 日语模块默认隐藏：只用英文识别
            self.cb_src.setCurrentIndex(1)        # 英语
            self.cb_src.hide()
            self.lbl_src = QLabel("英语（当前版本只支持英文识别）")
            self.lbl_src.setStyleSheet("color:#6b7480;font-size:11px;")
            ef.addRow("源语言", self.lbl_src)
        col.addWidget(g_engine)

        self.g_youdao = None

        # ------------------------------------------------ API 设置
        g_api = QGroupBox("API 设置（OpenAI 兼容接口）")
        self.g_api = g_api
        api_box = QVBoxLayout(g_api)
        af = QFormLayout()
        # Windows style defaults to FieldsStayAtSizeHint, which leaves the
        # fields short and the group box half empty.
        af.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        af.setLabelAlignment(Qt.AlignRight)
        api_box.addLayout(af)
        self.ed_base = QLineEdit()
        self.ed_base.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.ed_base.setPlaceholderText("https://api.deepseek.com/v1")
        self.cb_model = QComboBox()
        self.cb_model.setEditable(True)
        self.cb_model.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.cb_model.addItems(["deepseek-chat", "deepseek-reasoner"])
        self.ed_key = QLineEdit()
        self.ed_key.setEchoMode(QLineEdit.Password)
        self.ed_key.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.ed_key.setPlaceholderText("留空 = 自动用环境变量或 DSH 凭据")
        self.ed_key.setMinimumWidth(120)
        self.chk_show_key = QCheckBox("显示")
        keyhost = QWidget()
        keyrow = QHBoxLayout(keyhost)
        keyrow.setContentsMargins(0, 0, 0, 0)
        keyrow.addWidget(self.ed_key, 1)
        keyrow.addWidget(self.chk_show_key)
        self.lbl_key_src = QLabel("")
        self.lbl_key_src.setStyleSheet("color:#6b7480;font-size:11px;")
        self.sp_timeout = QSpinBox()
        self.sp_timeout.setRange(3, 120)
        self.sp_timeout.setSuffix(" 秒")
        self.sp_temp = QDoubleSpinBox()
        self.sp_temp.setRange(0.0, 1.5)
        self.sp_temp.setSingleStep(0.05)
        self.sp_temp.setDecimals(2)
        self.sp_ctx = QSpinBox()
        self.sp_ctx.setRange(0, 8)
        self.sp_ctx.setSuffix(" 句上文")
        self.chk_warmup = QCheckBox("启动时预热（先发一条空请求，省掉首句的握手延迟）")
        af.addRow("接口地址", self.ed_base)
        af.addRow("模型", self.cb_model)
        af.addRow("API Key", keyhost)
        af.addRow("", self.lbl_key_src)
        af.addRow("超时", self.sp_timeout)
        af.addRow("temperature", self.sp_temp)
        af.addRow("上下文", self.sp_ctx)
        af.addRow("", self.chk_warmup)

        testhost = QWidget()
        testrow = QHBoxLayout(testhost)
        testrow.setContentsMargins(0, 0, 0, 0)
        self.btn_test = QPushButton("测试连接")
        self.lbl_test = QLabel("用一句示例台词试一下，不改任何设置")
        self.lbl_test.setWordWrap(True)
        self.lbl_test.setStyleSheet("color:#7f8b99;font-size:11px;")
        testrow.addWidget(self.btn_test)
        testrow.addWidget(self.lbl_test, 1)
        api_box.addWidget(testhost)
        col.addWidget(g_api)

        # ------------------------------------------------ pacing
        g_pace = QGroupBox("节奏")
        pf = QFormLayout(g_pace)
        pf.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        pf.setLabelAlignment(Qt.AlignRight)
        self.sp_hold = QSpinBox()
        self.sp_hold.setRange(30, 3000)      # 30ms ≈ 一帧 OCR 间隔；下限只影响句末带标点的句子
        self.sp_hold.setSingleStep(10)
        self.sp_hold.setSuffix(" ms")
        self.chk_partial = QCheckBox("打字过程中先翻半句（灰字），定稿再覆盖")
        self.sp_partial_chars = QSpinBox()
        self.sp_partial_chars.setRange(2, 40)
        self.sp_partial_chars.setSuffix(" 个字符起翻")
        pf.addRow("定稿等待", self.sp_hold)
        pf.addRow("", self.chk_partial)
        pf.addRow("半句阈值", self.sp_partial_chars)
        # 半句翻译已关闭：控件保留（配置项仍在），只是不显示
        pf.setRowVisible(self.chk_partial, False)
        pf.setRowVisible(self.sp_partial_chars, False)
        tip = QLabel("定稿等待：一句话的 OCR 文本稳定多久算说完（太小会把半句定稿，太大会等）。"
                     "在「开始识别」时生效。")
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#6b7480;font-size:11px;")
        pf.addRow("", tip)
        col.addWidget(g_pace)

        # ------------------------------------------------ glossary
        g_gl = QGroupBox("术语表（人名 / 专有名词强制译法）")
        gl = QVBoxLayout(g_gl)
        self.tb = QTableWidget(0, 2)
        self.tb.setHorizontalHeaderLabels(["原文（英文）", "译名（中文）"])
        self.tb.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tb.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.tb.verticalHeader().setDefaultSectionSize(26)
        self.tb.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tb.setMinimumHeight(180)
        gl.addWidget(self.tb)
        brow = QHBoxLayout()
        self.btn_add = QPushButton("添加一行")
        self.btn_del = QPushButton("删除选中")
        self.btn_import = QPushButton("导入 JSON…")
        self.btn_export = QPushButton("导出 JSON…")
        self.btn_gl_default = QPushButton("恢复预设人名")
        for b in (self.btn_add, self.btn_del, self.btn_import, self.btn_export,
                  self.btn_gl_default):
            brow.addWidget(b)
        brow.addStretch(1)
        self.lbl_gl = QLabel("")
        self.lbl_gl.setStyleSheet("color:#6b7480;font-size:11px;")
        brow.addWidget(self.lbl_gl)
        gl.addLayout(brow)
        col.addWidget(g_gl)
        col.addStretch(1)

        scroll.setWidget(holder)
        root.addWidget(scroll, 1)

        # ------------------------------------------------ wiring
        self.btn_default.clicked.connect(self._reset)
        self.btn_test.clicked.connect(self._test)
        self.chk_show_key.toggled.connect(
            lambda v: self.ed_key.setEchoMode(QLineEdit.Normal if v else QLineEdit.Password))
        self.btn_add.clicked.connect(lambda: self._add_row("", ""))
        self.btn_del.clicked.connect(self._del_rows)
        self.btn_import.clicked.connect(self._import)
        self.btn_export.clicked.connect(self._export)
        self.btn_gl_default.clicked.connect(self._glossary_default)
        self.chk_partial.toggled.connect(lambda _v: self._sync_pace())
        self.cb_src.currentIndexChanged.connect(self._changed)

        # ---- 自动保存：任何一处改动，去抖 600ms 后落盘
        self._loading = False
        self._auto = QTimer(self)
        self._auto.setSingleShot(True)
        self._auto.setInterval(600)
        self._auto.timeout.connect(self._autosave)
        for w in self.findChildren(QLineEdit):
            w.textChanged.connect(self._changed)
        for w in self.findChildren(QComboBox):
            w.currentIndexChanged.connect(self._changed)
        for w in (self.findChildren(QSpinBox) + self.findChildren(QDoubleSpinBox)):
            w.valueChanged.connect(self._changed)
        for w in self.findChildren(QCheckBox):
            w.toggled.connect(self._changed)
        for w in self.findChildren(QTableWidget):
            w.itemChanged.connect(self._changed)

        self.reload()

    # ---------------------------------------------------------------- 自动保存
    def _changed(self, *_a):
        if getattr(self, "_loading", False):
            return
        self._auto.start()

    def _autosave(self):
        """把所有改动写进 config.json（不弹任何对话框）。"""
        if getattr(self, "_loading", False):
            return
        tr, gl = self.collect()
        self.state.cfg.setdefault("dedup", {})["hold_ms"] = int(self.sp_hold.value())
        from core import features
        if features.JA_OCR_ENABLED:
            self.state.apply_src_language(self.cb_src.currentData() or "auto")
        self.state.apply_translate_settings(tr, gl)
        self.lbl_status.setText("已自动保存")

    # ---------------------------------------------------------------- load
    def reload(self):
        self._loading = True
        try:
            self._reload_inner()
        finally:
            self._loading = False

    def _reload_inner(self):
        tr = self.state.cfg.get("translate", {})
        api = tr.get("api", {}) or {}
        self.ed_base.setText(str(api.get("base_url") or "https://api.deepseek.com/v1"))
        self.cb_model.setCurrentText(str(api.get("model") or "deepseek-chat"))
        self.ed_key.setText(str(api.get("api_key") or ""))
        self.sp_timeout.setValue(int(api.get("timeout", 15)))
        self.sp_temp.setValue(float(api.get("temperature", 0.3)))
        self.sp_ctx.setValue(int(api.get("context_lines", 2)))
        self.chk_warmup.setChecked(bool(api.get("warmup", True)))
        key, src = trmod.resolve_api_key(api)
        self.lbl_key_src.setText(
            f"当前可用 key 来源：{ {'config': '本页填写', 'env': '环境变量 DEEPSEEK_API_KEY', 'dsh': 'DSH 凭据 ~/.dsh/.credentials.yaml'}.get(src, '未找到') }"
            + (f"（{key[:6]}…）" if key else ""))
        src_lang = langmod.norm_lang(self.state.cfg.get("ocr", {}).get("language"))
        sidx = self.cb_src.findData(src_lang)
        self.cb_src.setCurrentIndex(max(0, sidx))
        self._sync_engine()
        d = self.state.cfg.get("dedup", {})
        self.sp_hold.setValue(int(d.get("hold_ms", 50)))
        pa = self.state.cfg.get("partial", {}) or {}
        self.chk_partial.setChecked(bool(pa.get("enabled", True)))
        self.sp_partial_chars.setValue(int(pa.get("min_chars", 6)))
        self._load_glossary(self.state.cfg.get("glossary") or {})
        self._sync_pace()

    def _load_glossary(self, g):
        self.tb.setRowCount(0)
        for k, v in g.items():
            self._add_row(str(k), str(v))
        self.lbl_gl.setText(f"{self.tb.rowCount()} 条")

    def _add_row(self, k, v):
        r = self.tb.rowCount()
        self.tb.insertRow(r)
        self.tb.setItem(r, 0, QTableWidgetItem(k))
        self.tb.setItem(r, 1, QTableWidgetItem(v))
        self.lbl_gl.setText(f"{self.tb.rowCount()} 条")

    def _del_rows(self):
        rows = sorted({i.row() for i in self.tb.selectedIndexes()}, reverse=True)
        for r in rows:
            self.tb.removeRow(r)
        self.lbl_gl.setText(f"{self.tb.rowCount()} 条")

    # ---------------------------------------------------------------- state
    def _sync_engine(self):
        self.g_api.setVisible(True)       # 只留大模型接口

    def _sync_pace(self):
        self.sp_partial_chars.setEnabled(self.chk_partial.isChecked())

    # ---------------------------------------------------------------- collect
    def collect(self):
        tr = dict(self.state.cfg.get("translate", {}))
        api = dict(tr.get("api", {}) or {})
        api.update({
            "enabled": True,
            "base_url": self.ed_base.text().strip() or "https://api.deepseek.com/v1",
            "model": self.cb_model.currentText().strip() or "deepseek-chat",
            "api_key": self.ed_key.text().strip(),
            "timeout": int(self.sp_timeout.value()),
            "temperature": round(float(self.sp_temp.value()), 2),
            "context_lines": int(self.sp_ctx.value()),
            "warmup": bool(self.chk_warmup.isChecked()),
        })
        tr.update({
            "backend": "api",
            "model_dir": "",
            "api": api,
            "engine": "llm",
        })
        glossary = {}
        for r in range(self.tb.rowCount()):
            k_it = self.tb.item(r, 0)
            v_it = self.tb.item(r, 1)
            k = (k_it.text() if k_it else "").strip()
            v = (v_it.text() if v_it else "").strip()
            if k and v:
                glossary[k] = v
        return tr, glossary

    # ---------------------------------------------------------------- actions
    def _apply(self):
        """兼容旧调用：等同于立即自动保存（不弹对话框）。"""
        self._autosave()

    def _reset(self):
        d = cfgmod.defaults()
        self.state.cfg["translate"] = json.loads(json.dumps(d.get("translate", {})))

        self.state.cfg["glossary"] = dict(d.get("glossary", {}))
        self.state.cfg["dedup"]["hold_ms"] = d["dedup"]["hold_ms"]
        self.state.cfg["partial"]["enabled"] = d["partial"]["enabled"]
        self.state.cfg["partial"]["min_chars"] = d["partial"]["min_chars"]
        self.reload()
        self.state.apply_translate_settings(self.state.cfg["translate"],
                                            self.state.cfg["glossary"])
        self.lbl_status.setText("已恢复默认翻译设置")

    def _test(self):
        if self._probe is not None and self._probe.isRunning():
            return
        self.btn_test.setEnabled(False)
        self.lbl_test.setText("正在连接…")
        self.lbl_test.setStyleSheet("color:#d0a85c;font-size:11px;")
        api = dict(self.state.cfg.get("translate", {}).get("api", {}) or {})
        api.update({"base_url": self.ed_base.text().strip(),
                    "model": self.cb_model.currentText().strip(),
                    "api_key": self.ed_key.text().strip(),
                    "timeout": int(self.sp_timeout.value()),
                    "temperature": round(float(self.sp_temp.value()), 2)})
        self._probe = ProbeThread(api, self)
        self._probe.done.connect(self._on_probe)
        self._probe.start()

    def _on_probe(self, res):
        self.btn_test.setEnabled(True)
        if res.get("ok"):
            self.lbl_test.setStyleSheet("color:#6fbf73;font-size:11px;")
            self.lbl_test.setText(
                f"成功 {res['ms']:.0f} ms · {res['model']} · key {res.get('source') or '—'}")
            self.state.status.emit(
                f"翻译接口连通：{res['ms']:.0f} ms，示例译文「{res['zh'][:40]}」")
        else:
            self.lbl_test.setStyleSheet("color:#e06c75;font-size:11px;")
            self.lbl_test.setText("连接失败（详见状态栏/日志页）")
            self.state.status.emit(f"翻译接口连接失败：{str(res.get('error') or '未知错误')[:160]}")

    def _import(self):
        path, _f = QFileDialog.getOpenFileName(self, "导入术语表", "", "JSON (*.json);;所有文件 (*)")
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):  # [[en, zh], ...] also accepted
                data = {str(a): str(b) for a, b in data}
            if not isinstance(data, dict):
                raise ValueError("JSON 顶层要是 {原文: 译名}")
        except Exception as exc:
            QMessageBox.warning(self, "导入失败", str(exc))
            return
        self._load_glossary(data)
        self.lbl_status.setText(f"已导入 {self.tb.rowCount()} 条（点「保存并应用」生效）")

    def _export(self):
        path, _f = QFileDialog.getSaveFileName(self, "导出术语表", "glossary.json", "JSON (*.json)")
        if not path:
            return
        _tr, gl = self.collect()
        with open(path, "w", encoding="utf-8") as f:
            json.dump(gl, f, ensure_ascii=False, indent=2)
        self.lbl_status.setText(f"已导出 {len(gl)} 条到 {os.path.basename(path)}")

    def _glossary_default(self):
        d = cfgmod.defaults().get("glossary", {})
        self._load_glossary(d)
        self.lbl_status.setText("已恢复预设人名（点「保存并应用」生效）")
