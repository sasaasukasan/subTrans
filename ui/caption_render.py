"""Shared caption layout + painting.

The overlay window and the style page's live preview must look identical, so
both go through here: build the font, wrap the text (with CJK punctuation
rules), and paint outlined lines into a rect.

All style values are in *physical* pixels (the same numbers the user types and
the same space the game screenshots are measured in); Qt works in logical
pixels, so everything is divided by the device pixel ratio on the way in.
"""
from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen

# characters that must not start a line (closing / trailing punctuation)
NO_LINE_START = "）)】」』〕〉》〉、，。．！？；：…—～·,.;:!?)]}>»”’"
# characters that must not end a line (opening punctuation)
NO_LINE_END = "（(【「『〔〈《〈[<«“‘"

BOLD_WORDS = ("bold", "demibold", "black", "600", "700", "800", "900")


def style_value(style, key, default):
    try:
        v = style.get(key, default)
    except AttributeError:
        return default
    return default if v is None else v


def build_font(style: dict, dpr: float) -> QFont:
    size = int(style_value(style, "font_size", 32))
    phys = max(6, int(round(size / (dpr or 1.0))))
    f = QFont(str(style_value(style, "font_family", "Microsoft YaHei UI")))
    f.setPixelSize(phys)
    if str(style_value(style, "font_weight", "normal")).lower() in BOLD_WORDS:
        f.setWeight(QFont.Bold)
    f.setStyleStrategy(QFont.PreferAntialias)
    return f


def pad_px(style: dict, dpr: float) -> int:
    """Inner padding in logical pixels; keeps the stroke from being clipped."""
    stroke = int(style_value(style, "stroke_width", 2))
    return max(2, int(round((10 + 2 * stroke) / (dpr or 1.0))))


def line_height_px(style: dict, dpr: float) -> int:
    fm = QFontMetrics(build_font(style, dpr))
    return max(1, int(round(fm.height() * float(style_value(style, "line_spacing", 1.25)))))


# breaking *after* these is preferred (they end a clause); a space counts too
_PUNCT_AFTER = set(NO_LINE_START) | {" "}
_SPEAKER_MARKS = "：:"


def _greedy_lines(block: str, fm: QFontMetrics, limit: float) -> list[str]:
    """逐字符贪心，同时保证标点禁则（行首不出现收尾标点、行尾不留下开引号）。"""
    out: list[str] = []
    cur = ""
    for ch in block:
        if not cur:
            cur = ch
            continue
        if fm.horizontalAdvance(cur + ch) <= limit:
            cur += ch
            continue
        # would overflow: closing punctuation may still hang off the edge
        if ch in NO_LINE_START:
            cur += ch
            continue
        # don't leave an opening punctuation dangling at the end of a line
        if cur[-1] in NO_LINE_END and len(cur) > 1:
            out.append(cur[:-1])
            cur = cur[-1] + ch
            continue
        out.append(cur)
        cur = ch
    if cur:
        out.append(cur)
    return out


def _valid_break(block: str, i: int) -> bool:
    """断在第 i 个字符前是否违反标点禁则。"""
    if i <= 0 or i >= len(block):
        return False
    if block[i] in NO_LINE_START:      # 行首不能是收尾标点
        return False
    if block[i - 1] in NO_LINE_END:    # 行尾不能是开引号
        return False
    return True


def _best_breaks(block: str, fm: QFontMetrics, limit: float) -> list[str]:
    """动态规划断行：全篇「行长不齐」代价最小，同时偏好标点后断行。

    代价 = 每行 (剩余宽度/限宽)² × 100（末行不计），
          断在标点后 −25，行首行尾违规（见 NO_LINE_START / NO_LINE_END）直接不可选，
          少于 3 个字的行 +60，避免孤字。
    """
    n = len(block)
    if n <= 1:
        return [block]
    # 逐字宽度累加（比反复量整段前缀便宜得多；中文没有字距调整，误差可忽略）
    prefix = [0.0] * (n + 1)
    for i, ch in enumerate(block):
        prefix[i + 1] = prefix[i] + fm.horizontalAdvance(ch)

    INF = float("inf")
    best = [INF] * (n + 1)
    prev = [-1] * (n + 1)
    best[0] = 0.0
    for i in range(1, n + 1):
        for j in range(i - 1, -1, -1):
            w = prefix[i] - prefix[j]
            if w > limit and i - j > 1:
                continue
            if j > 0 and not _valid_break(block, j):
                continue
            slack = max(0.0, limit - w)
            cost = (slack / limit) ** 2 * 100.0
            if block[j - 1] in _PUNCT_AFTER:
                cost -= 30.0                     # 标点后断行更自然
            if block[j - 1] in _SPEAKER_MARKS:
                cost += 40.0                     # 别在「名字：」后面断
            if i - j < 4:
                cost += 70.0                     # 孤字：少于 4 字算一行很难看
            if i == n:
                cost += 12.0                     # 末行略偏好（避免为了凑整句多折一行）
            total = best[j] + cost
            if total < best[i] - 1e-9:
                best[i] = total
                prev[i] = j
        if best[i] == INF:                       # 单字放不下时兜底
            j = max(0, i - 1)
            best[i] = best[j] + 0.0
            prev[i] = j

    cuts = []
    i = n
    while i > 0 and prev[i] >= 0:
        cuts.append(i)
        i = prev[i]
    cuts.reverse()
    out, last = [], 0
    for i in cuts:
        out.append(block[last:i])
        last = i
    if last < n:
        out.append(block[last:])
    return out


def _tidy_breaks(lines: list[str], fm: QFontMetrics, limit: float) -> list[str]:
    """多行时把每个断点往最近的标点挪一点；再消掉末行孤字。

    （动态规划路径下已基本不需要，保留给极端情况兜底。）
    """
    if len(lines) < 2:
        return lines
    lines = list(lines)
    for k in range(len(lines) - 1):
        cur, nxt = lines[k], lines[k + 1]
        if not nxt:
            continue
        best = None
        for shift in range(1, min(10, len(cur))):
            i = len(cur) - shift
            if i < 2:
                break
            cand_left, cand_right = cur[:i], cur[i:] + nxt
            if fm.horizontalAdvance(cand_left) > limit:
                continue
            if fm.horizontalAdvance(cand_right) > limit:
                continue
            if not _valid_break(cur + nxt, i):
                continue
            if cur[i - 1] in _PUNCT_AFTER:
                best = (cand_left, cand_right)
                break
        if best:
            lines[k], lines[k + 1] = best
    if len(lines) >= 2:
        last = lines[-1]
        if fm.horizontalAdvance(last) < limit * 0.30 and len(lines[-1]) <= 3:
            prev = lines[-2]
            take = 0
            while (take < len(prev) - 3
                   and fm.horizontalAdvance(last) < limit * 0.42):
                take += 1
                if _valid_break(prev, len(prev) - take):
                    last = prev[-take:] + last
                    lines[-2] = prev[:-take]
                    lines[-1] = last
    return lines


def wrap_text(text: str, style: dict, dpr: float, max_width: int) -> list[str]:
    """按语义断行：一行放得下就一行；放不下先试两行均衡断行，再多行用贪心 + 标点修正。"""
    text = (text or "").replace("\r", "")
    if not text:
        return []
    fm = QFontMetrics(build_font(style, dpr))
    limit = max(20, int(max_width))
    out: list[str] = []
    for block in text.split("\n"):
        if not block:
            continue
        # 末尾的收尾标点允许「悬挂」出一点点，别为了一个句号强行折行
        hang = 0
        while hang < len(block) and block[len(block) - 1 - hang] in NO_LINE_START:
            hang += 1
        if fm.horizontalAdvance(block[:len(block) - hang]) <= limit:
            out.append(block)
            continue
        lines = _best_breaks(block, fm, limit)
        if not lines:
            lines = _greedy_lines(block, fm, limit)
        out.extend(lines)
    return out


def layout_lines(text: str, style: dict, dpr: float, width_logical: int) -> list[str]:
    pad = pad_px(style, dpr)
    return wrap_text(text, style, dpr, int(width_logical) - 2 * pad)


def draw_caption(p: QPainter, rect, lines, style: dict, dpr: float,
                 provisional: bool = False, draw_background: bool = True):
    """Paint the caption into `rect` (logical pixels), bottom aligned."""
    st = style or {}
    if draw_background:
        alpha = float(style_value(st, "alpha", 0.0) or 0.0)
        if alpha > 0.01 and not st.get("transparent", True):
            bg = QColor(str(style_value(st, "bg", "#101418")))
            bg.setAlphaF(min(1.0, alpha))
            r = int(style_value(st, "radius", 10))
            p.setPen(Qt.NoPen)
            p.setBrush(bg)
            p.drawRoundedRect(QRectF(rect), r, r)
    if not lines:
        return
    font = build_font(st, dpr)
    fm = QFontMetrics(font)
    pad = pad_px(st, dpr)
    lh = line_height_px(st, dpr)
    color = QColor(str(style_value(st, "provisional_color" if provisional else "fg",
                                   "#bdbdbd" if provisional else "#ffffff")))
    stroke = int(round(int(style_value(st, "stroke_width", 2)) / (dpr or 1.0)))
    stroke_color = QColor(str(style_value(st, "stroke_color", "#000000")))
    align = str(style_value(st, "text_align", "center")).lower()
    w = rect.width()
    n = len(lines)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.TextAntialiasing, True)
    for i, line in enumerate(lines):
        adv = fm.horizontalAdvance(line)
        if align == "left":
            x = rect.left() + pad
        elif align == "right":
            x = rect.right() - pad - adv
        else:
            x = rect.left() + (w - adv) / 2.0
        box_bottom = rect.bottom() - pad - (n - 1 - i) * lh
        baseline = box_bottom - (lh - fm.height()) / 2.0 - fm.descent()
        path = QPainterPath()
        path.addText(x, baseline, font, line)
        if stroke > 0:
            p.setPen(QPen(stroke_color, stroke * 2, Qt.SolidLine,
                          Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawPath(path)


def caption_height(style: dict, dpr: float, lines_count: int | None = None) -> int:
    """Window height for `max_lines` (or exactly `lines_count`) lines."""
    st = style or {}
    n = max(1, int(style_value(st, "max_lines", 4)))
    if lines_count:
        n = max(1, int(lines_count))
    return line_height_px(st, dpr) * n + 2 * pad_px(st, dpr)
