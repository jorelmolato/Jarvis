import math

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QRadialGradient, QRegion
from PySide6.QtWidgets import QWidget


GLOW_WIDTH = 72 * 0.7


class EdgeGlow(QWidget):
    def __init__(self, screen):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus
                         | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.phase = "command"
        self.intensity = 1.0
        self.position_on(screen)

    def position_on(self, screen):
        self.setGeometry(screen.geometry())

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.fillRect(event.rect(), Qt.GlobalColor.transparent)
        color = {"command": (35, 155, 255), "processing": (78, 115, 255),
                 "confirmation": (99, 197, 255), "continuous": (255, 200, 87),
                 "continuous_processing": (230, 230, 250)}.get(self.phase, (35, 155, 255))
        width, height = self.width(), self.height()
        edge = min(GLOW_WIDTH, width / 2, height / 2)
        peak = round(105 * 0.7 * self.intensity)
        middle = round(42 * 0.7 * self.intensity)
        for rect, start, end in (
            (QRectF(edge, 0, width - 2 * edge, edge), (0, 0), (0, edge)),
            (QRectF(edge, height - edge, width - 2 * edge, edge), (0, height), (0, height - edge)),
            (QRectF(0, edge, edge, height - 2 * edge), (0, 0), (edge, 0)),
            (QRectF(width - edge, edge, edge, height - 2 * edge), (width, 0), (width - edge, 0)),
        ):
            gradient = QLinearGradient(*start, *end)
            gradient.setColorAt(0, QColor(*color, peak))
            gradient.setColorAt(0.3, QColor(*color, middle))
            gradient.setColorAt(1, QColor(*color, 0))
            painter.fillRect(rect, gradient)
        for x, y, center_x, center_y in (
            (0, 0, edge, edge), (width - edge, 0, width - edge, edge),
            (0, height - edge, edge, height - edge),
            (width - edge, height - edge, width - edge, height - edge),
        ):
            gradient = QRadialGradient(center_x, center_y, edge)
            gradient.setColorAt(0, QColor(*color, 0))
            gradient.setColorAt(0.7, QColor(*color, middle))
            gradient.setColorAt(1, QColor(*color, peak))
            painter.fillRect(QRectF(x, y, edge, edge), gradient)

    def update_glow(self):
        width, height = self.width(), self.height()
        edge = math.ceil(min(GLOW_WIDTH, width / 2, height / 2))
        region = (QRegion(0, 0, width, edge) | QRegion(0, height - edge, width, edge)
                  | QRegion(0, 0, edge, height) | QRegion(width - edge, 0, edge, height))
        self.update(region)


class Overlays:
    def __init__(self, application):
        self.application = application
        self.windows = {}
        self.enabled = True
        self.phase = "idle"
        self.tick = 0
        self.intensity = 1.0
        self.timer = QTimer()
        self.timer.timeout.connect(self.animate)
        application.screenAdded.connect(self.add_screen)
        application.screenRemoved.connect(self.remove_screen)
        for screen in application.screens():
            self.add_screen(screen)

    def add_screen(self, screen):
        if screen not in self.windows:
            window = EdgeGlow(screen)
            self.windows[screen] = window
            screen.geometryChanged.connect(lambda geometry, s=screen: self.reposition(s))
            self.refresh()

    def remove_screen(self, screen):
        window = self.windows.pop(screen, None)
        if window:
            window.hide()
            window.deleteLater()
            self.refresh()

    def reposition(self, screen):
        if screen in self.windows:
            self.windows[screen].position_on(screen)

    def set_state(self, phase, enabled):
        self.phase, self.enabled = phase, enabled
        self.refresh()

    def refresh(self):
        visible = (self.phase in ("continuous", "continuous_processing") or
                   self.enabled and self.phase in ("command", "processing", "confirmation"))
        if visible and self.windows:
            if not self.timer.isActive():
                self.timer.start(80)
        else:
            self.timer.stop()
            self.tick = 0
            self.intensity = 1.0
        for window in self.windows.values():
            window.phase = self.phase
            window.intensity = self.intensity
            if visible:
                window.show()
                window.update_glow()
            else:
                window.hide()

    def animate(self):
        self.tick = (self.tick + 1) % 50
        self.intensity = 0.75 + 0.25 * math.cos(self.tick * math.tau / 50)
        for window in self.windows.values():
            window.intensity = self.intensity
            window.update_glow()

    def close(self):
        self.timer.stop()
        for window in self.windows.values():
            window.close()
