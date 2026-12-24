"""Small monochrome controls, drawn at high DPI for the Windows desktop."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QComboBox

SHAPES = {
    "headphones": "M3 16v-4a9 9 0 0 1 18 0v4 M3 14h4v7H5q-2 0-2-2z M21 14h-4v7h2q2 0 2-2z",
    "send": "M3 10 21 3 14 21 11 13Z M11 13 21 3",
    "mic": "M9 5a3 3 0 1 1 6 0v6a3 3 0 1 1-6 0Z M5 10v1a7 7 0 1 0 14 0v-1 M12 18v4 M8 22h8",
    "sliders": "M3 7h3 M10 7h11 M3 17h11 M18 17h3 M6 7a2 2 0 1 0 4 0a2 2 0 1 0-4 0 M14 17a2 2 0 1 0 4 0a2 2 0 1 0-4 0",
    "back": "M20 12H4 M11 5 4 12 11 19",
    "plus": "M12 5v14 M5 12h14",
    "search": "M17 10a7 7 0 1 1-14 0a7 7 0 1 1 14 0 M15 15l6 6",
    "keyboard": "M4 5h16q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V7q0-2 2-2Z M6 9h.1 M10 9h.1 M14 9h.1 M18 9h.1 M6 12h.1 M10 12h.1 M14 12h.1 M18 12h.1 M8 15h8",
    "settings": "M10 2h4l.6 2.6 1.9.8 2.3-1.3 2.3 3.2-1.6 2 .5 1.8 2 1v3l-2.7.6-1 1.6.7 2.2-3 1.8-2-1.9h-3.4l-2 1.9-3-1.8.7-2.2-1-1.6L2 15.1v-3l2.1-1 .4-1.8-1.6-2 2.3-3.2 2.3 1.3 1.9-.8Z M15.5 12a3.5 3.5 0 1 0-7 0a3.5 3.5 0 1 0 7 0",
    "board": "M4 4h6v6H4z M14 4h6v6h-6z M4 14h6v6H4z M14 14h6v6h-6z",
    "voice": "M3 10v4 M7.5 6v12 M12 3v18 M16.5 7v10 M21 10v4",
}


def symbol(name, color="#c6cada"):
    line = SHAPES[name]
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="{line}" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>'
    pixmap = QPixmap(72, 72)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    QSvgRenderer(svg.encode()).render(p)
    p.end()
    return QIcon(pixmap)


class DeviceBox(QComboBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("#babdd0"), 1.6))
        x, y = self.width() - 16, self.height() // 2
        painter.drawLine(x - 4, y - 2, x, y + 2)
        painter.drawLine(x, y + 2, x + 4, y - 2)
        painter.end()
