"""显示样式页：字幕窗的字体 / 描边 / 颜色 / 背景 / 位置的图形化设置。

Right side is a live preview drawn by the *same* code path as the real overlay
(`ui/caption_render.py`), so what you see here is what the game shows.
"""
from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontDatabase, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox,
                               QFormLayout, QFrame, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QScrollArea, QSlider, QSpinBox,
                               QSplitter, QVBoxLayout, QWidget)

from ui import caption_render as R

SAMPLE_SHORT = "Mayuri：这件事我一直没敢说出口。"
SAMPLE_LONG = ("Mayuri：我本以为来到学园后就能放下这段记忆，可越是和你亲近，"
               "就越是在你身上看到她的影子。")
SAMPLE_MULTI = ("Suoh：（她当时那句话背后的真正动机，我一直都没弄明白——是出于愧疚，"
                "还是只是想把我留在身边？）")

# CJK-friendly families first, then whatever else the machine has
FONT_PREFS = ["Microsoft YaHei UI", "Microsoft YaHei", "思源黑体", "Source Han Sans SC",
              "Noto Sans CJK SC", "PingFang SC", "SimHei", "SimSun", "Segoe UI"]


class ColorButton(QPushButton):
    """A flat button that shows and edits one colour."""

    def __init__(self, color="#ffffff", parent=None):
        super().__init__(parent)
        self._color = QColor(color)
        self.setFixedHeight(26)
        self.setMinimumWidth(84)
        self.clicked.connect(self._pick)
        self._refresh()

    def _refresh(self):
        c = self._color
        light = c.lightness() > 140
        self.setText(c.name())
        self.setStyleSheet(
            f"QPushButton{{background:{c.name()};color:{'#111111' if light else '#ffffff'};"
            f"border:1px solid #2b3542;border-radius:6px;font-size:11px;}}"
            f"QPushButton:hover{{border-color:#3d7eff;}}")

    def _pick(self):
        c = QColorDialog.getColor(self._color, self, "选择颜色")
        if c.isValid():
            self.set_color(c.name())

    def set_color(self, value):
        self._color = QColor(value)
        self._refresh()

    def color(self):
        return self._color.name()


class PreviewCanvas(QWidget):
    """Mock game frame + the caption, so the layout above the box is visible."""

    def __init__(self, page, parent=None):
        super().__init__(parent)
        self.page = page
        self.sample = SAMPLE_SHORT
        self.provisional = False
        self.setMinimumSize(315, 195)      # 420×260 × 0.75
        self.setStyleSheet("border:1px solid #232a33;border-radius:8px;")
        self.setAttribute(Qt.WA_StyledBackground, False)

    def set_sample(self, text):
        self.sample = text
        self.update()

    def paintEvent(self, _ev):
        st = self.page.collect()
        dpr = self.page.dpr
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        # ---- mock scene
        g = QLinearGradient(0, 0, 0, h)
        g.setColorAt(0.0, QColor("#232f3d"))
        g.setColorAt(1.0, QColor("#0d1117"))
        p.fillRect(0, 0, w, h, g)
        # ---- mock dialogue box (roughly FLOWERS' proportions)
        box_top = int(h * 0.72)
        box = QRectF(w * 0.05, box_top, w * 0.9, h * 0.24)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(232, 236, 240, 210))
        p.drawRoundedRect(box, 8, 8)
        p.setPen(QPen(QColor("#a6d49a"), 1.2))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(box, 8, 8)
        p.setPen(QColor("#1b2430"))
        f = QFont("Segoe UI", 8)
        p.setFont(f)
        p.drawText(box.adjusted(10, 6, -10, 0), Qt.AlignLeft | Qt.AlignVCenter,
                   "the game's own subtitle line (untouched)")
        # ---- caption: same geometry rules as MainWindow._place_overlay
        ov_w = max(120, min(int(st.get("width", 1380)) // dpr, w - 8))
        lines = R.layout_lines(self.sample, st, dpr, ov_w)
        cap_h = R.caption_height(st, dpr, len(lines))
        y = box_top - cap_h + int(st.get("y_offset", -12)) / dpr
        x = (w - ov_w) / 2 + int(st.get("x_offset", 0)) / dpr
        R.draw_caption(p, QRectF(x, y, ov_w, cap_h), lines, st, dpr,
                       provisional=self.provisional)
        # frame
        p.setPen(QPen(QColor("#2b3542"), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 8, 8)
        p.end()


class StylePage(QWidget):
    SAMPLE_SHORT = SAMPLE_SHORT
    SAMPLE_LONG = SAMPLE_LONG
    SAMPLE_MULTI = SAMPLE_MULTI

    def __init__(self, state, parent=None):
        super().__init__(parent)
        self.state = state
        self.dpr = float(self.screen().devicePixelRatio()) if self.screen() else 1.0
        self._loading = False
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(400)
        self._save_timer.timeout.connect(self._save)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel("显示样式")
        title.setStyleSheet("font-size:15px;font-weight:600;")
        self.btn_default = QPushButton("恢复默认")
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(self.btn_default)
        root.addLayout(head)

        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)

        # ---------------- controls
        left = QScrollArea()
        left.setWidgetResizable(True)
        left.setFrameShape(QFrame.NoFrame)
        holder = QWidget()
        col = QVBoxLayout(holder)
        col.setContentsMargins(0, 0, 8, 0)
        col.setSpacing(10)

        # 字体
        g_font = QGroupBox("字体")
        ff = QFormLayout(g_font)
        ff.setLabelAlignment(Qt.AlignRight)
        self.cb_family = QComboBox()
        fams = [f for f in FONT_PREFS if f in QFontDatabase.families()]
        fams += [f for f in QFontDatabase.families() if f not in fams]
        self.cb_family.addItems(fams)
        self.sp_size = QSpinBox()
        self.sp_size.setRange(10, 96)
        self.sp_size.setSuffix(" px")
        self.cb_weight = QComboBox()
        self.cb_weight.addItems(["normal", "bold"])
        self.sp_spacing = QDoubleSpinBox()
        self.sp_spacing.setRange(1.0, 2.5)
        self.sp_spacing.setSingleStep(0.05)
        self.sp_spacing.setDecimals(2)
        ff.addRow("字体", self.cb_family)
        ff.addRow("字号", self.sp_size)
        ff.addRow("字重", self.cb_weight)
        ff.addRow("行距", self.sp_spacing)
        col.addWidget(g_font)

        # 描边与颜色
        g_color = QGroupBox("描边与颜色")
        cf = QFormLayout(g_color)
        cf.setLabelAlignment(Qt.AlignRight)
        self.sp_stroke = QSpinBox()
        self.sp_stroke.setRange(0, 8)
        self.sp_stroke.setSuffix(" px")
        self.bt_stroke_color = ColorButton("#000000")
        self.bt_fg = ColorButton("#ffffff")
        self.bt_partial = ColorButton("#bdbdbd")
        cf.addRow("描边", self.sp_stroke)
        cf.addRow("描边颜色", self.bt_stroke_color)
        cf.addRow("文字颜色", self.bt_fg)
        cf.addRow("半成品", self.bt_partial)
        cf.setRowVisible(self.bt_partial, False)   # 半句翻译已关闭，暂时隐藏
        col.addWidget(g_color)

        # 背景
        g_bg = QGroupBox("背景")
        bf = QFormLayout(g_bg)
        bf.setLabelAlignment(Qt.AlignRight)
        self.chk_transparent = QCheckBox("透明（只留文字）")
        self.bt_bg = ColorButton("#101418")
        self.sl_alpha = QSlider(Qt.Horizontal)
        self.sl_alpha.setRange(0, 100)
        self.sp_radius = QSpinBox()
        self.sp_radius.setRange(0, 40)
        self.sp_radius.setSuffix(" px")
        bf.addRow("", self.chk_transparent)
        bf.addRow("背景色", self.bt_bg)
        bf.addRow("透明度", self.sl_alpha)
        bf.addRow("圆角", self.sp_radius)
        col.addWidget(g_bg)

        # 布局
        g_layout = QGroupBox("布局")
        lf = QFormLayout(g_layout)
        lf.setLabelAlignment(Qt.AlignRight)
        self.sp_width = QSpinBox()
        self.sp_width.setRange(240, 2600)
        self.sp_width.setSingleStep(20)
        self.sp_width.setSuffix(" px")
        self.sp_lines = QSpinBox()
        self.sp_lines.setRange(1, 8)
        self.cb_align = QComboBox()
        self.cb_align.addItems(["center", "left", "right"])
        self.sp_xoff = QSpinBox()
        self.sp_xoff.setRange(-600, 600)
        self.sp_xoff.setSuffix(" px")
        self.sp_yoff = QSpinBox()
        self.sp_yoff.setRange(-400, 400)
        self.sp_yoff.setSuffix(" px")
        lf.addRow("宽度", self.sp_width)
        lf.addRow("行数", self.sp_lines)
        lf.addRow("对齐", self.cb_align)
        lf.addRow("水平", self.sp_xoff)
        lf.addRow("垂直", self.sp_yoff)
        col.addWidget(g_layout)
        col.addStretch(1)
        left.setWidget(holder)
        # 左栏按自身需要的宽度锁死，预览再挤也不会把它切掉
        left.setMinimumWidth(max(holder.minimumSizeHint().width() + 18, 318))
        split.addWidget(left)

        # ---------------- preview
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(8)
        self.canvas = PreviewCanvas(self, right)
        rl.addWidget(self.canvas, 1)
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(QLabel("预览文字"))
        self.ed_sample = QLineEdit(SAMPLE_SHORT)
        self.ed_sample.setMinimumWidth(120)
        row.addWidget(self.ed_sample, 1)
        rl.addLayout(row)

        # 三个示例按钮单独一行，窄窗口下输入框才不会被挤没
        row2 = QHBoxLayout()
        row2.setSpacing(6)
        self.bt_s1 = QPushButton("短句")
        self.bt_s2 = QPushButton("长句")
        self.bt_s3 = QPushButton("三行")
        for b in (self.bt_s1, self.bt_s2, self.bt_s3):
            b.setFixedWidth(52)
            row2.addWidget(b)
        self.chk_partial = QCheckBox("半成品颜色")
        self.chk_partial.setVisible(False)     # 半句翻译已关闭，控件保留不显示
        row2.addSpacing(4)
        row2.addWidget(self.chk_partial)
        row2.addStretch(1)
        self.lbl_geo = QLabel("—")
        self.lbl_geo.setStyleSheet("color:#6b7480;font-size:11px;")
        row2.addWidget(self.lbl_geo)
        rl.addLayout(row2)
        split.addWidget(right)
        split.setChildrenCollapsible(False)
        split.setStretchFactor(0, 0)        # 左栏固定，右栏吃掉多余空间
        split.setStretchFactor(1, 1)
        split.setSizes([holder.minimumSizeHint().width(), 585])
        root.addWidget(split, 1)

        self.hint = QLabel("改动立即生效并自动保存；右边的预览就是游戏里的样子。")
        self.hint.setStyleSheet("color:#6b7480;font-size:11px;")
        root.addWidget(self.hint)

        # ---------------- wiring
        for w in (self.cb_family, self.cb_weight, self.cb_align):
            w.currentIndexChanged.connect(self._changed)
        for w in (self.sp_size, self.sp_stroke, self.sp_lines, self.sp_width,
                  self.sp_xoff, self.sp_yoff, self.sp_radius):
            w.valueChanged.connect(self._changed)
        self.sp_spacing.valueChanged.connect(self._changed)
        self.sl_alpha.valueChanged.connect(self._changed)
        self.chk_transparent.toggled.connect(self._on_transparent)
        self.chk_partial.toggled.connect(self._on_partial)
        for b in (self.bt_stroke_color, self.bt_fg, self.bt_partial, self.bt_bg):
            b.clicked.connect(self._changed_color)
        self.ed_sample.textChanged.connect(lambda t: self.canvas.set_sample(t))
        self.bt_s1.clicked.connect(lambda: self.ed_sample.setText(SAMPLE_SHORT))
        self.bt_s2.clicked.connect(lambda: self.ed_sample.setText(SAMPLE_LONG))
        self.bt_s3.clicked.connect(lambda: self.ed_sample.setText(SAMPLE_MULTI))
        self.btn_default.clicked.connect(self._reset)

        self.reload()

    # ---------------------------------------------------------------- data
    def collect(self):
        st = dict(self.state.cfg.get("overlay", {}))
        st.update({
            "font_family": self.cb_family.currentText(),
            "font_size": int(self.sp_size.value()),
            "font_weight": self.cb_weight.currentText(),
            "line_spacing": round(float(self.sp_spacing.value()), 2),
            "stroke_width": int(self.sp_stroke.value()),
            "stroke_color": self.bt_stroke_color.color(),
            "fg": self.bt_fg.color(),
            "provisional_color": self.bt_partial.color(),
            "transparent": bool(self.chk_transparent.isChecked()),
            "bg": self.bt_bg.color(),
            "alpha": 0.0 if self.chk_transparent.isChecked() else self.sl_alpha.value() / 100.0,
            "radius": int(self.sp_radius.value()),
            "width": int(self.sp_width.value()),
            "max_lines": int(self.sp_lines.value()),
            "text_align": self.cb_align.currentText(),
            "x_offset": int(self.sp_xoff.value()),
            "y_offset": int(self.sp_yoff.value()),
        })
        return st

    def reload(self):
        st = dict(self.state.cfg.get("overlay", {}))
        self._loading = True
        try:
            fam = str(st.get("font_family", "Microsoft YaHei UI"))
            i = self.cb_family.findText(fam)
            if i < 0:
                self.cb_family.insertItem(0, fam)
                i = 0
            self.cb_family.setCurrentIndex(i)
            self.sp_size.setValue(int(st.get("font_size", 32)))
            self.cb_weight.setCurrentText(str(st.get("font_weight", "normal")))
            self.sp_spacing.setValue(float(st.get("line_spacing", 1.25)))
            self.sp_stroke.setValue(int(st.get("stroke_width", 2)))
            self.bt_stroke_color.set_color(str(st.get("stroke_color", "#000000")))
            self.bt_fg.set_color(str(st.get("fg", "#ffffff")))
            self.bt_partial.set_color(str(st.get("provisional_color", "#bdbdbd")))
            self.chk_transparent.setChecked(bool(st.get("transparent", True)))
            self.bt_bg.set_color(str(st.get("bg", "#101418")))
            alpha = float(st.get("alpha", 0.0) or 0.0)
            self.sl_alpha.setValue(int(round((alpha if alpha > 0 else 0.45) * 100)))
            self.sp_radius.setValue(int(st.get("radius", 10)))
            self.sp_width.setValue(int(st.get("width", 1380)))
            self.sp_lines.setValue(int(st.get("max_lines", 4)))
            self.cb_align.setCurrentText(str(st.get("text_align", "center")))
            self.sp_xoff.setValue(int(st.get("x_offset", 0)))
            self.sp_yoff.setValue(int(st.get("y_offset", -12)))
        finally:
            self._loading = False
        self._sync_enabled()
        self.update_hint()

    # ---------------------------------------------------------------- events
    def _sync_enabled(self):
        on = not self.chk_transparent.isChecked()
        self.bt_bg.setEnabled(on)
        self.sl_alpha.setEnabled(on)
        self.sp_radius.setEnabled(on)

    def _on_transparent(self, _v):
        self._sync_enabled()
        self._changed()

    def _on_partial(self, v):
        self.canvas.provisional = bool(v)
        self.canvas.update()

    def update_hint(self):
        st = self.collect()
        self.lbl_geo.setText(
            f"字幕窗 {st['width']}×{R.caption_height(st, self.dpr)} px"
            f" · {st['max_lines']} 行")

    def _changed_color(self, *_a):
        self._changed()

    def _changed(self, *_a):
        if self._loading:
            return
        self.canvas.update()
        self.update_hint()
        st = self.collect()
        if hasattr(self.state, "set_overlay_style"):
            self.state.set_overlay_style(st, save=False)
        self._save_timer.start()

    def _save(self):
        self.state.set_overlay_style(self.collect(), save=True)
        self.hint.setText("已保存到 config.json")
        QTimer.singleShot(1800, lambda: self.hint.setText(
            "改动立即生效并自动保存；右边的预览就是游戏里的样子。"))

    def _reset(self):
        from core import config as cfgmod
        d = cfgmod.defaults().get("overlay", {})
        self._loading = True
        try:
            self.state.cfg["overlay"] = dict(d)
            self.reload()
        finally:
            self._loading = False
        self.canvas.update()
        self.state.set_overlay_style(self.collect(), save=True)
        self.hint.setText("已恢复默认样式")
