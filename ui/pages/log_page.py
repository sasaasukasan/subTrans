"""内置控制台：彩色日志 + 暂停滚动 + 清空 + 导出。"""
from __future__ import annotations

import io
import os
import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (QCheckBox, QFileDialog, QHBoxLayout, QLabel,
                               QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

COLORS = {
    "info": "#9aa4b2",
    "ocr": "#7f8c9b",
    "watch": "#5aa9e6",
    "mt": "#e8e8e8",
    "error": "#ff6b6b",
    "ok": "#7bd88f",
}


class LogPage(QWidget):
    MAX_LINES = 4000

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        bar = QHBoxLayout()
        self.chk_pause = QCheckBox("暂停滚动")
        self.chk_errors = QCheckBox("只看错误")
        self.btn_clear = QPushButton("清空")
        self.btn_export = QPushButton("导出…")
        bar.addWidget(self.chk_pause)
        bar.addWidget(self.chk_errors)
        bar.addStretch(1)
        bar.addWidget(self.btn_clear)
        bar.addWidget(self.btn_export)
        lay.addLayout(bar)

        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(self.MAX_LINES)
        self.view.setFont(QFont("Consolas", 10))
        self.view.setStyleSheet(
            "QPlainTextEdit{background:#0f1318;color:#dfe3e8;border:1px solid #232a33;"
            "border-radius:8px;padding:6px;}")
        lay.addWidget(self.view, 1)

        self.hint = QLabel("管线日志会实时出现在这里")
        self.hint.setStyleSheet("color:#8a94a3;")
        lay.addWidget(self.hint)

        self._all = []            # keep for the "only errors" filter / export
        self.btn_clear.clicked.connect(self._clear)
        self.btn_export.clicked.connect(self._export)
        self.chk_errors.toggled.connect(self._rebuild)

    # ---------------------------------------------------------------- api
    def append(self, level: str, msg: str):
        stamp = time.strftime("%H:%M:%S")
        self._all.append((stamp, level, msg))
        if self.chk_errors.isChecked() and level not in ("error",):
            return
        self._write(stamp, level, msg)

    def info(self, msg):
        self.append("info", msg)

    def _write(self, stamp, level, msg):
        if self.chk_pause.isChecked():
            return
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(COLORS.get(level, "#dfe3e8")))
        cur = self.view.textCursor()
        cur.movePosition(QTextCursor.End)
        head = QTextCharFormat()
        head.setForeground(QColor("#5c6675"))
        cur.insertText(f"{stamp} ", head)
        cur.insertText(msg + "\n", fmt)
        bar = self.view.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _clear(self):
        self._all.clear()
        self.view.clear()

    def _rebuild(self):
        self.view.clear()
        for stamp, level, msg in self._all[-self.MAX_LINES:]:
            if self.chk_errors.isChecked() and level != "error":
                continue
            self._write(stamp, level, msg)

    def _export(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "导出日志", os.path.join(os.path.expanduser("~"), "subTrans-log.txt"),
            "文本文件 (*.txt)")
        if not path:
            return
        with io.open(path, "w", encoding="utf-8") as f:
            for stamp, level, msg in self._all:
                f.write(f"{stamp} [{level}] {msg}\n")
        self.info(f"日志已导出：{path}")
