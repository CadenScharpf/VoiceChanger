"""Scalable, custom-painted library cards."""

from math import cos, pi, sin
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import QPushButton, QSizePolicy


def artwork(key, custom):
    if custom.is_file():
        pix = QPixmap(str(custom))
        if not pix.isNull():
            return pix
    if key in COLORS:
        name = "soundboard" if key == "custom" else key
        return QPixmap(
            str(Path(__file__).resolve().parents[1] / "assets" / "art" / (name + ".webp"))
        )
    return QPixmap()


COLORS = {
    "natural": "7cd8b4",
    "radio": "ffac75",
    "robot": "7fbfff",
    "demonic": "ff819b",
    "helium": "fd99dd",
    "deep": "aa97ff",
    "echo": "6be2df",
    "megaphone": "ffd17e",
    "high": "b1de7d",
    "custom": "d4acff",
}


def glyph(p, key, color):
    p.save()
    p.setPen(
        QPen(color, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    )
    p.setBrush(Qt.BrushStyle.NoBrush)

    def path(points):
        p.drawPolyline(QPolygonF([QPointF(x, y) for x, y in points]))

    if key == "robot":
        p.drawRoundedRect(4, 11, 32, 23, 6, 6)
        p.drawLine(20, 5, 20, 11)
        p.drawLine(18, 4, 22, 4)
        for x in (14, 26):
            p.drawLine(x, 19, x, 23)
        p.drawLine(17, 29, 23, 29)
    elif key == "radio":
        p.drawRoundedRect(4, 12, 32, 21, 4, 4)
        p.drawLine(9, 12, 28, 3)
        p.drawEllipse(9, 17, 10, 10)
        for y in (19, 24, 29):
            p.drawLine(25, y, 31, y)
    elif key == "natural":
        p.drawRoundedRect(14, 3, 12, 22, 6, 6)
        p.drawArc(9, 8, 22, 22, 180 * 16, 180 * 16)
        p.drawLine(20, 30, 20, 36)
        p.drawLine(15, 36, 25, 36)
    elif key == "echo":
        for x in (0, 8, 16):
            p.drawArc(1 + x, 6, 17, 28, -72 * 16, 144 * 16)
        p.drawPoint(10, 20)
    elif key in ("high", "deep", "helium"):
        if key == "helium":
            p.drawEllipse(10, 3, 20, 24)
            path([(20, 27), (18, 31), (22, 31), (20, 27)])
            path([(20, 31), (22, 34), (19, 37)])
        else:
            if key == "deep":
                p.translate(40, 40)
                p.rotate(180)
            for y in (6, 17):
                path([(7, y + 12), (20, y), (33, y + 12)])
    elif key == "custom":
        for i, y in enumerate((11, 20, 29)):
            x = (14, 26, 17)[i]
            p.drawLine(5, y, x - 4, y)
            p.drawEllipse(x - 3, y - 3, 6, 6)
            p.drawLine(x + 4, y, 35, y)
    elif key == "megaphone":
        path([(5, 16), (14, 16), (29, 8), (29, 31), (14, 24), (5, 24), (5, 16)])
        path([(10, 24), (13, 33), (18, 33), (15, 25)])
        p.drawArc(29, 15, 6, 9, -80 * 16, 160 * 16)
    elif key == "demonic":
        path(
            [
                (6, 4),
                (12, 12),
                (28, 12),
                (34, 4),
                (34, 20),
                (30, 30),
                (20, 35),
                (10, 30),
                (6, 20),
                (6, 4),
            ]
        )
        path([(12, 19), (17, 22)])
        path([(28, 19), (23, 22)])
        p.drawLine(18, 28, 22, 28)
    else:
        for x, h in enumerate((4, 9, 15, 7, 12, 6, 3)):
            p.drawLine(5 + x * 5, 20 - h, 5 + x * 5, 20 + h)
    p.restore()


class VoiceTile(QPushButton):
    favorite = Signal()

    def __init__(self, key, name, binding, selected, star, art):
        super().__init__()
        self.key, self.name, self.binding, self.selected, self.star = (
            key,
            name,
            binding,
            selected,
            star,
        )
        self.image = artwork(key, art)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(108, 100)
        self.setAccessibleName(name)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(f"{name}   {binding}\nRight-click for artwork and shortcuts")
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

    def sizeHint(self):
        return QSize(145, 123)

    def mousePressEvent(self, evt):
        if (
            evt.button() == Qt.MouseButton.LeftButton
            and evt.position().x() > self.width() - 32
            and evt.position().y() < 32
        ):
            self.favorite.emit()
            evt.accept()
        else:
            super().mousePressEvent(evt)

    def paintEvent(self, evt):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        col = QColor("#" + COLORS.get(self.key, "6ce3cb"))
        rect = QRectF(1, 1, w - 2, h - 2)
        fill = QLinearGradient(0, 0, w, h)
        fill.setColorAt(
            0, QColor("#393353" if self.selected else "#2c3040" if self.underMouse() else "#222633")
        )
        fill.setColorAt(1, QColor("#292641" if self.selected else "#1b1e28"))
        border = QColor(
            "#b7a0ff"
            if self.selected
            else "#77699d"
            if self.underMouse() or self.hasFocus()
            else "#303543"
        )
        p.setBrush(fill)
        p.setPen(QPen(border, 2 if self.selected else 1))
        p.drawRoundedRect(rect, 12, 12)
        p.save()
        offset = 17 if self.binding else 10
        size = min(h - (46 if self.binding else 34), w - 36, 80)
        p.translate(w / 2, h / 2 - offset)
        if self.image.isNull():
            p.translate(-20, -20)
            glyph(p, self.key, col)
        else:
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            crop = QPainterPath()
            box = QRectF(-size / 2, -size / 2, size, size)
            crop.addRoundedRect(box, 12, 12)
            p.setClipPath(crop)
            p.drawPixmap(box, self.image, QRectF(self.image.rect()))
        p.restore()
        points = []
        for i in range(10):
            r = 7.5 if i % 2 == 0 else 3.6
            points.append(QPointF(w - 18 + r * sin(i * pi / 5), 18 - r * cos(i * pi / 5)))
        p.setBrush(QColor("#f9d380") if self.star else Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#f9d380" if self.star else "#676e87"), 1.2))
        if self.star or self.underMouse() or self.hasFocus():
            p.drawPolygon(QPolygonF(points))
        font = p.font()
        font.setPixelSize(14)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor("#f5f5fd"))
        p.drawText(
            5,
            h // 2 - offset + size // 2 + 1,
            w - 10,
            22,
            Qt.AlignmentFlag.AlignCenter,
            p.fontMetrics().elidedText(self.name, Qt.TextElideMode.ElideRight, w - 12),
        )
        font.setPixelSize(11)
        font.setBold(False)
        p.setFont(font)
        p.setPen(QColor("#acb1c7"))
        p.drawText(
            4,
            h // 2 - offset + size // 2 + 21,
            w - 8,
            15,
            Qt.AlignmentFlag.AlignCenter,
            p.fontMetrics().elidedText(self.binding, Qt.TextElideMode.ElideRight, w - 10),
        )
        if self.selected:
            p.setBrush(QColor("#b7a0ff"))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(11, 11, 16, 16)
            p.setPen(QPen(QColor("#272038"), 1.6))
            p.drawLine(15, 19, 18, 22)
            p.drawLine(18, 22, 23, 16)
        p.end()
