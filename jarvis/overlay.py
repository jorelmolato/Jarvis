import math

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QRadialGradient
from PySide6.QtWidgets import QApplication, QWidget


class CornerGlow(QWidget):
    def __init__(self, screen):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus
                         | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.phase = "command"
        self.tick = 0
        self.position_on(screen)

    def position_on(self, screen):
        geometry = screen.geometry()
        width, height = min(300, geometry.width()), min(260, geometry.height())
        self.setGeometry(geometry.right() - width + 1, geometry.bottom() - height + 1, width, height)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        intensity = 0.75 + 0.2 * math.sin(self.tick / 5)
        color = {"command": (35, 155, 255), "processing": (78, 115, 255),
                 "confirmation": (99, 197, 255), "continuous": (255, 200, 87),
                 "continuous_processing": (230, 230, 250)}.get(self.phase, (35, 155, 255))
        center = QPointF(self.width() - 3, self.height() - 3)
        glow = QRadialGradient(center, max(self.width(), self.height()) * 0.95)
        glow.setColorAt(0, QColor(*color, int(160 * intensity)))
        glow.setColorAt(0.35, QColor(*color, int(70 * intensity)))
        glow.setColorAt(1, QColor(*color, 0))
        painter.fillRect(QRectF(self.rect()), glow)


class Overlays:
    def __init__(self, application):
        self.application = application
        self.windows = {}
        self.enabled = True
        self.phase = "idle"
        self.timer = QTimer()
        self.timer.timeout.connect(self.animate)
        application.screenAdded.connect(self.add_screen)
        application.screenRemoved.connect(self.remove_screen)
        for screen in application.screens():
            self.add_screen(screen)

    def add_screen(self, screen):
        if screen not in self.windows:
            window = CornerGlow(screen)
            self.windows[screen] = window
            screen.geometryChanged.connect(lambda geometry, s=screen: self.reposition(s))
            self.refresh()

    def remove_screen(self, screen):
        window = self.windows.pop(screen, None)
        if window:
            window.hide()
            window.deleteLater()

    def reposition(self, screen):
        if screen in self.windows:
            self.windows[screen].position_on(screen)

    def set_state(self, phase, enabled):
        self.phase, self.enabled = phase, enabled
        self.refresh()

    def refresh(self):
        visible = (self.phase in ("continuous", "continuous_processing") or
                   self.enabled and self.phase in ("command", "processing", "confirmation"))
        if visible and not self.timer.isActive():
            self.timer.start(50)
        elif not visible:
            self.timer.stop()
        for window in self.windows.values():
            window.phase = self.phase
            if visible:
                window.show()
                window.update()
            else:
                window.hide()

    def animate(self):
        if self.enabled and self.phase != "idle":
            for window in self.windows.values():
                window.tick += 1
                window.update()

    def close(self):
        self.timer.stop()
        for window in self.windows.values():
            window.close()
