from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget


class GazeOverlay(QWidget):
    def __init__(self, screen):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus
                         | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setGeometry(screen.geometry())
        self.point = None
        self.calibrating = True

    def update_point(self, point, calibrating):
        self.point = point
        self.calibrating = calibrating
        self.show()
        self.update()

    def paintEvent(self, event):
        if self.point is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        x, y = self.point[0] * self.width(), self.point[1] * self.height()
        if self.calibrating:
            painter.setBrush(QColor("#FFC857"))
            painter.setPen(QPen(QColor("#202020"), 2))
            painter.drawEllipse(QPointF(x, y), 14, 14)
        else:
            painter.setBrush(QColor("#FFC857"))
            painter.setPen(QPen(QColor("#202020"), 1))
            painter.drawEllipse(QPointF(x, max(4, y - 18)), 4, 4)
