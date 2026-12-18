"""把一张方形 PNG 做成 subTrans 的图标（图标 PNG + 多尺寸 ICO）。

用法：
    .venv\\Scripts\\python.exe tools\\make_icons.py 你的图.png

产出：
    assets/icon.png        运行时图标（浅蓝圆角底 + 你的图，托盘/标题栏/任务栏用它）
    assets/icon_plain.png  同样的图，透明底，不放底色的版本
    assets/subTrans.ico    多尺寸（16~256）ICO，打包时嵌进 exe

只想换纯透明版：把 assets/icon_plain.png 复制成 assets/icon.png 即可（不用重新打包也能看到效果）。
"""
from __future__ import annotations

import os
import struct
import sys

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRect, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QGuiApplication,
    QImage,
    QLinearGradient,
    QPainter,
    QPen,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "assets")
ICO_SIZES = [16, 24, 32, 40, 48, 64, 96, 128, 256]


def content_bbox(img: QImage):
    """按 alpha 找内容包围盒，去掉四周透明留白。"""
    w, h = img.width(), img.height()
    minx, miny, maxx, maxy = w, h, -1, -1
    for y in range(h):
        for x in range(w):
            if (img.pixel(x, y) >> 24) & 0xFF > 8:
                minx = min(minx, x)
                miny = min(miny, y)
                maxx = max(maxx, x)
                maxy = max(maxy, y)
    if maxx < 0:
        return QRect(0, 0, w, h)
    return QRect(minx, miny, maxx - minx + 1, maxy - miny + 1)


def render(book: QImage, size: int = 512, tile: bool = True) -> QImage:
    """book 是裁好的内容图；tile=True 时加浅蓝圆角底。"""
    canvas = QImage(size, size, QImage.Format_ARGB32)
    canvas.fill(QColor(0, 0, 0, 0))
    p = QPainter(canvas)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)

    m = size * 0.04
    box = QRectF(m, m, size - 2 * m, size - 2 * m)
    if tile:
        grad = QLinearGradient(box.topLeft(), box.bottomRight())
        grad.setColorAt(0.0, QColor("#eef3ff"))
        grad.setColorAt(1.0, QColor("#cfdcfb"))
        p.setBrush(QBrush(grad))
        p.setPen(QPen(QColor("#aebfe8"), max(1.0, size * 0.006)))
        p.drawRoundedRect(box, size * 0.22, size * 0.22)

    pad = box.adjusted(size * 0.10, size * 0.10, -size * 0.10, -size * 0.10) if tile else box
    tw = pad.width()
    th = tw * book.height() / book.width()
    if th > pad.height():
        th = pad.height()
        tw = th * book.width() / book.height()
    x = (size - tw) / 2
    y = (size - th) / 2
    scaled = book.scaled(int(tw), int(th), Qt.KeepAspectRatio, Qt.SmoothTransformation)
    if tile:  # 很淡的投影，白底上也有轮廓
        p.setOpacity(0.20)
        p.drawImage(QRectF(x + size * 0.012, y + size * 0.016, tw, th), scaled)
        p.setOpacity(1.0)
    p.drawImage(QRectF(x, y, tw, th), scaled)
    p.end()
    return canvas


def write_ico(png512: QImage, path: str) -> None:
    """手写 ICO 容器：每个尺寸一帧 PNG（Vista+ 原生支持）。"""
    frames = []
    for s in ICO_SIZES:
        img = png512.scaled(s, s, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.WriteOnly)
        img.save(buf, "PNG")
        buf.close()
        frames.append((s, bytes(ba)))

    header = struct.pack("<HHH", 0, 1, len(frames))
    offset = 6 + 16 * len(frames)
    entries = bytearray()
    for s, data in frames:
        dim = 0 if s >= 256 else s
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    with open(path, "wb") as f:
        f.write(header + bytes(entries) + b"".join(d for _, d in frames))


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    src = sys.argv[1]
    app = QGuiApplication([])  # noqa: F841  (QPainter 需要)

    raw = QImage(src).convertToFormat(QImage.Format_ARGB32)
    if raw.isNull():
        print(f"读不出图片：{src}")
        return 1
    book = raw.copy(content_bbox(raw))

    os.makedirs(ASSETS, exist_ok=True)
    tiled = render(book, 512, tile=True)
    plain = render(book, 512, tile=False)
    tiled.save(os.path.join(ASSETS, "icon.png"), "PNG")
    plain.save(os.path.join(ASSETS, "icon_plain.png"), "PNG")
    write_ico(tiled, os.path.join(ASSETS, "subTrans.ico"))

    print("已生成：")
    print("  assets/icon.png        （运行时用这张，浅蓝底）")
    print("  assets/icon_plain.png  （透明底版本）")
    print("  assets/subTrans.ico    （打包 exe 用，16~256 多尺寸）")
    print("换 exe 图标还要重新打包：.venv\\Scripts\\python.exe -m PyInstaller subTrans.spec --noconfirm")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
