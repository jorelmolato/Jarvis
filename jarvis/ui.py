import copy
import ctypes
import math
import queue
import sys
from ctypes import wintypes

import comtypes
import sounddevice as sd
import uiautomation as auto
from PySide6.QtCore import QAbstractNativeEventFilter, QElapsedTimer, Qt, QTimer
from PySide6.QtGui import (
    QAction, QColor, QIcon, QKeySequence, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
    QHeaderView, QKeySequenceEdit, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QPushButton,
    QScrollArea, QSlider, QStackedWidget, QSystemTrayIcon, QTabWidget, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from .app import Assistant, ROOT, load_config, save_config
from .audio import microphones
from .browser import capture_page
from .gaze import GazeTracker
from .gaze_overlay import GazeOverlay
from .hotkeys import DEFAULT_CONTINUOUS_SHORTCUT, DEFAULT_LISTENING_SHORTCUT, parse_listening_shortcut
from .overlay import Overlays
from .single_instance import InstanceLock
from .text_commands import TextCommands
from .voice import DEFAULT_VOICE, VOICES
from .windows import focused_target


STYLE = """
QWidget { color: #e9f1fb; font-family: 'Segoe UI'; font-size: 13px; }
QMainWindow, QWidget#commandPanel { background: #101722; }
QWidget#header { background: rgba(36, 52, 70, 220); border-bottom: 1px solid #354358; }
QWidget#dashboard { background: qradialgradient(cx: 0.5, cy: 0.45, radius: 0.75,
    fx: 0.5, fy: 0.45, stop: 0 #1b2c3b, stop: 0.5 #151e2b, stop: 1 #101722); }
QWidget#statusCard { background: qlineargradient(x1: 0, y1: 0, x2: 1, y2: 1,
    stop: 0 rgba(53, 78, 99, 205), stop: 1 rgba(30, 45, 62, 195));
    border: 1px solid rgba(126, 164, 190, 110); border-radius: 12px; }
QWidget#settingsPage { background: #172230; }
QLabel { background: transparent; }
QLabel#brand { color: #a5e8f4; font-weight: 700; letter-spacing: 2px; }
QLabel#eyebrow { color: #8ddbe8; font-size: 10px; font-weight: 600; letter-spacing: 2px; }
QLabel#title { font-size: 27px; font-weight: 700; color: #f3f8ff; }
QLabel#subtitle, QLabel#hint { color: #b0bfd1; }
QLabel#status { color: #e4f3ff; font-weight: 600; }
QLabel#panelMessage { background: rgba(44, 63, 83, 190); border: 1px solid #3c5269;
    border-radius: 12px; padding: 14px; color: #e4f3ff; font-weight: 600; }
QTabWidget::pane { border: 1px solid #35465a; border-radius: 10px; background: #172230; }
QTabBar::tab { background: transparent; padding: 11px 20px; color: #b0bfd1; }
QTabBar::tab:selected { color: #a5e8f4; border-bottom: 2px solid #82dbea; }
QLineEdit, QKeySequenceEdit, QComboBox, QTableWidget { background: rgba(17, 27, 41, 220); color: #edf5ff;
    border: 1px solid #52647a; border-radius: 7px; padding: 7px; selection-background-color: #356496; }
QLineEdit:focus, QKeySequenceEdit:focus, QComboBox:focus, QTableWidget:focus {
    border: 1px solid #9deafa; }
QComboBox QAbstractItemView { background: #202d3f; color: #edf5ff; selection-background-color: #356496; }
QHeaderView::section { background: #27374a; color: #d7e4f3; border: 0; padding: 7px; }
QPushButton { background: qlineargradient(x1: 0, y1: 0, x2: 0, y2: 1,
    stop: 0 rgba(74, 101, 125, 185), stop: 1 rgba(37, 55, 75, 180));
    border: 1px solid rgba(145, 178, 200, 125); border-radius: 9px; padding: 9px 14px; }
QPushButton:hover { background: rgba(80, 115, 140, 215); }
QPushButton:focus { border: 1px solid #b1f3ff; }
QPushButton:disabled { background: #202a36; color: #8998a9; border-color: #354252; }
QPushButton#primary { background: rgba(150, 229, 244, 225); color: #10232c;
    border: 1px solid #96e5f4; font-weight: 700; }
QPushButton#primary:hover { background: rgba(186, 242, 250, 235); }
QPushButton#primary:focus { border: 1px solid #ffffff; }
QPushButton#primary:disabled { background: #304652; color: #9baeb8; border-color: #405967; }
QCheckBox { spacing: 8px; }
QSlider::groove:horizontal { height: 5px; background: #52647a; border-radius: 2px; }
QSlider::handle:horizontal { background: #96e5f4; width: 15px; margin: -5px 0; border-radius: 7px; }
QScrollArea { border: 0; background: transparent; }
QScrollBar:vertical { background: #172230; width: 10px; margin: 0; }
QScrollBar::handle:vertical { background: #53687e; border-radius: 5px; min-height: 24px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal { background: #172230; height: 10px; margin: 0; }
QScrollBar::handle:horizontal { background: #53687e; border-radius: 5px; min-width: 24px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }
QMenu { background: #202d3f; color: #edf5ff; border: 1px solid #52647a; }
QMenu::item { padding: 7px 26px; }
QMenu::item:selected { background: #374e65; }
"""

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.RegisterHotKey.restype = wintypes.BOOL
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
user32.UnregisterHotKey.restype = wintypes.BOOL
user32.GetForegroundWindow.restype = wintypes.HWND
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL


def icon(active):
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor("#1a293d"))
    painter.setPen(QPen(QColor("#72baff" if active else "#8695aa"), 3))
    painter.drawEllipse(4, 4, 56, 56)
    painter.setPen(QPen(QColor("#a8d7ff" if active else "#b1bdce"), 4))
    painter.drawArc(17, 15, 30, 30, 25 * 16, -250 * 16)
    painter.end()
    return QIcon(pixmap)


class HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, callback, listening_callback, continuous_callback):
        super().__init__()
        self.callback = callback
        self.listening_callback = listening_callback
        self.continuous_callback = continuous_callback
        self.listening_id = None
        self.continuous_id = None

    def nativeEventFilter(self, event_type, message):
        if event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            msg = ctypes.cast(int(message), ctypes.POINTER(wintypes.MSG)).contents
            if msg.message == 0x0312 and msg.wParam == 0x4A52:
                self.callback()
                return True, 0
            if msg.message == 0x0312 and msg.wParam == self.listening_id:
                self.listening_callback()
                return True, 0
            if msg.message == 0x0312 and msg.wParam == self.continuous_id:
                self.continuous_callback()
                return True, 0
        return False, 0


class DecorativeWave(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(72)
        self.setMaximumHeight(130)
        self.setAccessibleName("Decorative animated waveform, not microphone audio")
        self.setToolTip("Decorative animation; not microphone activity.")
        self.elapsed = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update)

    def showEvent(self, event):
        super().showEvent(event)
        self.elapsed.start()
        self.timer.start(50)

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        width, height = self.width(), self.height()
        halo = QRadialGradient(width * 0.5, height * 0.5, max(width * 0.35, height))
        halo.setColorAt(0, QColor(53, 166, 202, 35))
        halo.setColorAt(1, QColor(53, 166, 202, 0))
        painter.fillRect(self.rect(), halo)
        gradient = QLinearGradient(0, 0, width, 0)
        gradient.setColorAt(0, QColor(53, 201, 232, 15))
        gradient.setColorAt(0.35, QColor(92, 228, 239, 190))
        gradient.setColorAt(0.75, QColor(157, 133, 239, 190))
        gradient.setColorAt(1, QColor(157, 133, 239, 15))
        phase = self.elapsed.elapsed() * 0.0014 if self.elapsed.isValid() else 0
        for index in range(9):
            scale = 1.0 - index * 0.075
            alpha = 0.9 - index * 0.065
            path = QPainterPath()
            for x in range(0, width + 1, 2):
                position = x / max(width, 1)
                envelope = math.sin(math.pi * position) ** 2
                y = (height / 2 + math.sin(position * math.pi * 6 - phase + index * 0.12)
                     * envelope * height * 0.38 * scale)
                if x == 0:
                    path.moveTo(x, y)
                else:
                    path.lineTo(x, y)
            path.lineTo(width, height / 2)
            painter.setOpacity(alpha)
            painter.setPen(QPen(gradient, 1.2))
            painter.drawPath(path)


class CommandPanel(QWidget):
    def __init__(self, owner):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint)
        self.owner = owner
        self.setObjectName("commandPanel")
        self.setWindowTitle("Jarvis command")
        self.resize(520, 230)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        heading = QLabel("Text command")
        heading.setObjectName("title")
        layout.addWidget(heading)
        self.message = QLabel("Enter a command.")
        self.message.setObjectName("panelMessage")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.input = QLineEdit()
        self.input.setPlaceholderText("e.g. open chrome")
        self.input.setMaxLength(1000)
        self.input.returnPressed.connect(owner.submit_text)
        layout.addWidget(self.input)
        row = QHBoxLayout()
        self.send = QPushButton("Send")
        self.send.setObjectName("primary")
        self.send.clicked.connect(owner.submit_text)
        self.confirm = QPushButton("Confirm")
        self.confirm.clicked.connect(lambda: owner.text_answer("confirm"))
        self.cancel = QPushButton("Cancel")
        self.cancel.clicked.connect(owner.cancel_text)
        row.addWidget(self.send)
        row.addWidget(self.confirm)
        row.addWidget(self.cancel)
        layout.addLayout(row)
        self.confirm.hide()

    def closeEvent(self, event):
        self.owner.cancel_text()
        event.accept()


class MainWindow(QMainWindow):
    def __init__(self, application, config, speech_path):
        super().__init__()
        self.application = application
        self.config = config
        self.speech_path = speech_path
        self.assistant = Assistant()
        self.gaze = GazeTracker()
        self.assistant.gaze = self.gaze
        self.gaze_overlay = None
        self.text_commands = TextCommands()
        self.text_target = (None, "Select an editable field before opening the command panel.")
        self.text_page = (None, "Select the configured Chrome window before opening the command panel.")
        self.text_prompt = False
        self.text_confirmation = False
        self.overlays = Overlays(application)
        self.quitting = False
        self.active = False
        self.stopping = False
        self.current_phase = "idle"
        self.error_message = ""
        self.setWindowTitle("Jarvis")
        self.resize(800, 700)
        self.setMinimumSize(680, 560)
        self.setWindowIcon(icon(False))
        self._build_ui()
        self.command_panel = CommandPanel(self)
        self._build_tray()
        self._populate()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(100)
        self._set_running(False)
        self.hotkey_filter = HotkeyFilter(self.open_command_panel, self.shortcut_command, self.toggle_continuous)
        self.application.installNativeEventFilter(self.hotkey_filter)
        self.hotkey_registered = bool(user32.RegisterHotKey(
            int(self.winId()), 0x4A52, 0x0001 | 0x0002 | 0x4000, 0x20))
        if not self.hotkey_registered:
            self.status.setText("Ctrl+Alt+Space is unavailable. Use the tray or Text command button.")
        modifiers, key = parse_listening_shortcut(config.get("listening_shortcut", DEFAULT_LISTENING_SHORTCUT))
        if user32.RegisterHotKey(int(self.winId()), 0x4A53, modifiers, key):
            self.hotkey_filter.listening_id = 0x4A53
        else:
            self.show_error("The listening shortcut is unavailable. Choose another in settings.")
        modifiers, key = parse_listening_shortcut(config.get("continuous_shortcut", DEFAULT_CONTINUOUS_SHORTCUT))
        if user32.RegisterHotKey(int(self.winId()), 0x4A55, modifiers, key):
            self.hotkey_filter.continuous_id = 0x4A55
        else:
            self.show_error("The continuous listening shortcut is unavailable. Choose another in settings.")
        if config.get("start_listening", False):
            QTimer.singleShot(0, self.start_listening)

    def _build_ui(self):
        container = QWidget()
        outer = QVBoxLayout(container)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        header = QWidget()
        header.setObjectName("header")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(26, 10, 26, 10)
        brand_icon = QLabel()
        brand_icon.setPixmap(icon(False).pixmap(22, 22))
        header_layout.addWidget(brand_icon)
        brand = QLabel("JARVIS")
        brand.setObjectName("brand")
        header_layout.addWidget(brand)
        header_layout.addStretch()
        self.activity_indicator = QLabel("Microphone off")
        self.activity_indicator.setObjectName("hint")
        header_layout.addWidget(self.activity_indicator)
        self.settings_button = QPushButton("Settings")
        self.settings_button.clicked.connect(lambda: self.pages.setCurrentIndex(1))
        header_layout.addWidget(self.settings_button)
        outer.addWidget(header)

        self.pages = QStackedWidget()
        outer.addWidget(self.pages, 1)
        dashboard = QWidget()
        dashboard.setObjectName("dashboard")
        dashboard_layout = QVBoxLayout(dashboard)
        dashboard_layout.setContentsMargins(34, 24, 34, 24)
        dashboard_layout.setSpacing(12)
        dashboard_layout.addStretch(3)
        eyebrow = QLabel("PRIVATE  |  LOCAL  |  YOURS")
        eyebrow.setObjectName("eyebrow")
        eyebrow.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title = QLabel("How can I help?")
        title.setObjectName("title")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle = QLabel("Your private, local voice assistant")
        subtitle.setObjectName("subtitle")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        dashboard_layout.addWidget(eyebrow)
        dashboard_layout.addWidget(title)
        dashboard_layout.addWidget(subtitle)
        dashboard_layout.addWidget(DecorativeWave())
        controls = QHBoxLayout()
        self.start_button = QPushButton("Start listening")
        self.start_button.setObjectName("primary")
        self.start_button.clicked.connect(self.start_listening)
        self.stop_button = QPushButton("Stop listening")
        self.stop_button.clicked.connect(self.stop_listening)
        controls.addWidget(self.start_button)
        controls.addWidget(self.stop_button)
        text_button = QPushButton("Text command")
        text_button.clicked.connect(self.open_command_panel)
        controls.addWidget(text_button)
        self.gaze_button = QPushButton("Start eye tracking")
        self.gaze_button.setToolTip("Uses EyeTrax with the default camera.")
        self.gaze_button.clicked.connect(self.toggle_gaze)
        controls.addWidget(self.gaze_button)
        dashboard_layout.addLayout(controls)
        dashboard_layout.addStretch(1)
        self.pages.addWidget(dashboard)

        footer = QWidget()
        footer_layout = QVBoxLayout(footer)
        footer_layout.setContentsMargins(26, 0, 26, 20)
        status_card = QWidget()
        status_card.setObjectName("statusCard")
        card_layout = QHBoxLayout(status_card)
        card_layout.setContentsMargins(16, 13, 16, 13)
        status_layout = QVBoxLayout()
        status_layout.setSpacing(4)
        self.status = QLabel("Stopped. Microphone is off.")
        self.status.setObjectName("status")
        self.status.setWordWrap(True)
        status_layout.addWidget(self.status)
        self.heard = QLabel("Last heard: nothing yet")
        self.heard.setObjectName("hint")
        self.heard.setWordWrap(True)
        status_layout.addWidget(self.heard)
        card_layout.addLayout(status_layout, 1)
        self.shortcut_hint = QLabel()
        self.shortcut_hint.setObjectName("hint")
        self.shortcut_hint.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        card_layout.addWidget(self.shortcut_hint)
        footer_layout.addWidget(status_card)
        outer.addWidget(footer)

        settings = QWidget()
        settings_layout = QVBoxLayout(settings)
        settings_layout.setContentsMargins(26, 20, 26, 20)
        settings_header = QHBoxLayout()
        settings_title = QLabel("Settings")
        settings_title.setObjectName("title")
        settings_header.addWidget(settings_title)
        settings_header.addStretch()
        back = QPushButton("Back to assistant")
        back.clicked.connect(lambda: self.pages.setCurrentIndex(0))
        settings_header.addWidget(back)
        settings_layout.addLayout(settings_header)
        self.tabs = QTabWidget()
        settings_layout.addWidget(self.tabs, 1)
        general_scroll = QScrollArea()
        general_scroll.setFrameShape(QFrame.Shape.NoFrame)
        general_scroll.setWidgetResizable(True)
        general_scroll.setWidget(self._general_tab())
        self.tabs.addTab(general_scroll, "General")
        self.tabs.addTab(self._apps_tab(), "Applications")
        bottom = QHBoxLayout()
        self.save_button = QPushButton("Save settings")
        self.save_button.setObjectName("primary")
        self.save_button.clicked.connect(self.save_settings)
        bottom.addStretch()
        bottom.addWidget(self.save_button)
        settings_layout.addLayout(bottom)
        self.pages.addWidget(settings)
        self.setCentralWidget(container)

    def _general_tab(self):
        tab = QWidget()
        tab.setObjectName("settingsPage")
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(20, 20, 20, 20)
        form = QFormLayout()
        form.setSpacing(16)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.mic_combo = QComboBox()
        mic_row = QHBoxLayout()
        mic_row.addWidget(self.mic_combo, 1)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh_microphones)
        mic_row.addWidget(refresh)
        form.addRow("Microphone", mic_row)
        self.wake = QLineEdit()
        form.addRow("Wake phrase", self.wake)
        self.listening_shortcut = QKeySequenceEdit()
        self.listening_shortcut.setMaximumSequenceLength(1)
        form.addRow("Listening shortcut", self.listening_shortcut)
        self.continuous_shortcut = QKeySequenceEdit()
        self.continuous_shortcut.setMaximumSequenceLength(1)
        form.addRow("Continuous listening shortcut", self.continuous_shortcut)
        self.voice_combo = QComboBox()
        for voice, (label, _) in VOICES.items():
            self.voice_combo.addItem(label, voice)
        form.addRow("Voice", self.voice_combo)
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume_label = QLabel()
        self.volume.valueChanged.connect(lambda value: self.volume_label.setText(f"{value}%"))
        volume_row = QHBoxLayout()
        volume_row.addWidget(self.volume, 1)
        volume_row.addWidget(self.volume_label)
        form.addRow("Voice volume", volume_row)
        layout.addLayout(form)
        self.overlay_check = QCheckBox("Show command edge glow on all screens")
        self.start_check = QCheckBox("Start listening when Jarvis opens")
        layout.addWidget(self.overlay_check)
        layout.addWidget(self.start_check)
        hint = QLabel("The listening shortcut starts one command without the wake phrase. "
                      "The continuous shortcut toggles hands-free commands without the wake phrase. "
                      "Its gold or lavender glow stays visible even if the command glow is disabled. "
                      "Wait for the blue glow before speaking. "
                      "Use Ctrl, Alt, or Shift with a letter, number, Space, or function key. "
                      "Dictation types immediately into the selected field, including password fields. "
                      "The microphone remains off until listening starts. "
                      "Settings can be changed while listening is stopped.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addStretch()
        return tab

    def _table(self, columns):
        table = QTableWidget(0, len(columns))
        table.setHorizontalHeaderLabels(columns)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.verticalHeader().setVisible(False)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        return table

    def _apps_tab(self):
        tab = QWidget()
        tab.setObjectName("settingsPage")
        layout = QVBoxLayout(tab)
        hint = QLabel("Installed Start menu apps are discovered automatically. "
                      "Optional aliases below are also used for Chrome navigation.")
        hint.setWordWrap(True)
        hint.setObjectName("hint")
        layout.addWidget(hint)
        self.apps_table = self._table(["Spoken name (lowercase)", "Executable path"])
        layout.addWidget(self.apps_table)
        controls = QHBoxLayout()
        add = QPushButton("Add executable")
        add.clicked.connect(self.add_app)
        remove = QPushButton("Remove selected")
        remove.clicked.connect(lambda: self.remove_row(self.apps_table))
        controls.addWidget(add)
        controls.addWidget(remove)
        controls.addStretch()
        layout.addLayout(controls)
        return tab

    def _build_tray(self):
        self.tray = QSystemTrayIcon(icon(False), self)
        self.tray.setToolTip("Jarvis - microphone off")
        menu = QMenu(self)
        show = QAction("Open Jarvis", self)
        show.triggered.connect(self.show_window)
        menu.addAction(show)
        text_action = QAction("Text command (Ctrl+Alt+Space)", self)
        text_action.triggered.connect(self.open_command_panel)
        menu.addAction(text_action)
        self.tray_start = QAction("Start listening", self)
        self.tray_start.triggered.connect(self.start_listening)
        menu.addAction(self.tray_start)
        self.tray_stop = QAction("Stop listening", self)
        self.tray_stop.triggered.connect(self.stop_listening)
        menu.addAction(self.tray_stop)
        menu.addSeparator()
        quit_action = QAction("Exit", self)
        quit_action.triggered.connect(self.exit_app)
        menu.addAction(quit_action)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self.tray_activated)
        self.tray_available = QSystemTrayIcon.isSystemTrayAvailable()
        if self.tray_available:
            self.tray.show()

    def _populate(self):
        self.wake.setText(self.config["wake_phrase"])
        self.listening_shortcut.setKeySequence(QKeySequence.fromString(
            self.config.get("listening_shortcut", DEFAULT_LISTENING_SHORTCUT),
            QKeySequence.SequenceFormat.PortableText))
        self.continuous_shortcut.setKeySequence(QKeySequence.fromString(
            self.config.get("continuous_shortcut", DEFAULT_CONTINUOUS_SHORTCUT),
            QKeySequence.SequenceFormat.PortableText))
        self.voice_combo.setCurrentIndex(self.voice_combo.findData(self.config.get("voice", DEFAULT_VOICE)))
        self.volume.setValue(self.config.get("voice_volume", 100))
        self.overlay_check.setChecked(self.config.get("overlay_enabled", True))
        self.start_check.setChecked(self.config.get("start_listening", False))
        self._update_shortcut_hint()
        self.refresh_microphones()
        for name, path in self.config["apps"].items():
            self.add_row(self.apps_table, (name, path))

    def _update_shortcut_hint(self):
        listening = self.config.get("listening_shortcut", DEFAULT_LISTENING_SHORTCUT)
        continuous = self.config.get("continuous_shortcut", DEFAULT_CONTINUOUS_SHORTCUT)
        self.shortcut_hint.setText(f"Listening: {listening}\nContinuous: {continuous}")

    def refresh_microphones(self):
        selection = self.mic_combo.currentData() if self.mic_combo.count() else self.config.get("microphone")
        self.mic_combo.clear()
        self.mic_combo.addItem("System default", None)
        try:
            devices = microphones()
        except (sd.PortAudioError, OSError) as exc:
            QMessageBox.warning(self, "Microphone", f"Could not list microphones: {exc}")
            devices = []
        seen = set()
        for _, identity in devices:
            key = (identity["name"], identity["hostapi"])
            if key in seen:
                continue
            seen.add(key)
            count = sum(item == identity for _, item in devices)
            label = f'{identity["name"]} - {identity["hostapi"]}'
            if count > 1:
                label += " (ambiguous)"
            self.mic_combo.addItem(label, identity)
        index = next((i for i in range(self.mic_combo.count()) if self.mic_combo.itemData(i) == selection), -1)
        if index < 0:
            self.mic_combo.addItem(f'Unavailable: {selection["name"]} - {selection["hostapi"]}', selection)
            index = self.mic_combo.count() - 1
        self.mic_combo.setCurrentIndex(index)

    @staticmethod
    def add_row(table, values):
        row = table.rowCount()
        table.insertRow(row)
        for column, value in enumerate(values):
            table.setItem(row, column, QTableWidgetItem(value))

    @staticmethod
    def remove_row(table):
        rows = sorted({index.row() for index in table.selectedIndexes()}, reverse=True)
        for row in rows:
            table.removeRow(row)

    def add_app(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose application", "", "Windows executable (*.exe)")
        if path:
            self.add_row(self.apps_table, ("", path.replace("/", "\\")))
            self.apps_table.setCurrentCell(self.apps_table.rowCount() - 1, 0)
            self.apps_table.editItem(self.apps_table.currentItem())

    @staticmethod
    def table_values(table):
        return [[table.item(row, col).text().strip() if table.item(row, col) else ""
                 for col in range(table.columnCount())] for row in range(table.rowCount())]

    def save_settings(self):
        if self.active:
            return False
        config = copy.deepcopy(self.config)
        config["wake_phrase"] = self.wake.text().strip().lower()
        config["microphone"] = self.mic_combo.currentData()
        config["voice"] = self.voice_combo.currentData()
        config["voice_volume"] = self.volume.value()
        config["overlay_enabled"] = self.overlay_check.isChecked()
        config["start_listening"] = self.start_check.isChecked()
        config["listening_shortcut"] = self.listening_shortcut.keySequence().toString(
            QKeySequence.SequenceFormat.PortableText)
        config["continuous_shortcut"] = self.continuous_shortcut.keySequence().toString(
            QKeySequence.SequenceFormat.PortableText)
        rows = self.table_values(self.apps_table)
        if len({name for name, _ in rows}) != len(rows):
            QMessageBox.warning(self, "Settings", "Application names must be unique.")
            return False
        config["apps"] = dict(rows)
        new_id = None
        new_continuous_id = None
        try:
            modifiers, key = parse_listening_shortcut(config["listening_shortcut"])
            continuous_key = parse_listening_shortcut(config["continuous_shortcut"])
            if (modifiers, key) == continuous_key:
                raise ValueError("Listening and continuous listening shortcuts must be different.")
            old_shortcut = self.config.get("listening_shortcut", DEFAULT_LISTENING_SHORTCUT)
            if parse_listening_shortcut(old_shortcut) != (modifiers, key):
                new_id = 0x4A54 if self.hotkey_filter.listening_id == 0x4A53 else 0x4A53
                if not user32.RegisterHotKey(int(self.winId()), new_id, modifiers, key):
                    new_id = None
                    raise ValueError("The listening shortcut is unavailable. Choose another shortcut.")
            old_continuous = self.config.get("continuous_shortcut", DEFAULT_CONTINUOUS_SHORTCUT)
            if parse_listening_shortcut(old_continuous) != continuous_key:
                new_continuous_id = 0x4A56 if self.hotkey_filter.continuous_id == 0x4A55 else 0x4A55
                if not user32.RegisterHotKey(int(self.winId()), new_continuous_id, *continuous_key):
                    new_continuous_id = None
                    raise ValueError("The continuous listening shortcut is unavailable. Choose another shortcut.")
            save_config(config)
        except (OSError, ValueError) as exc:
            if new_id is not None:
                user32.UnregisterHotKey(int(self.winId()), new_id)
            if new_continuous_id is not None:
                user32.UnregisterHotKey(int(self.winId()), new_continuous_id)
            QMessageBox.warning(self, "Settings", str(exc))
            return False
        if new_id is not None:
            if self.hotkey_filter.listening_id is not None:
                user32.UnregisterHotKey(int(self.winId()), self.hotkey_filter.listening_id)
            self.hotkey_filter.listening_id = new_id
        if new_continuous_id is not None:
            if self.hotkey_filter.continuous_id is not None:
                user32.UnregisterHotKey(int(self.winId()), self.hotkey_filter.continuous_id)
            self.hotkey_filter.continuous_id = new_continuous_id
        self.config = config
        self._update_shortcut_hint()
        self.status.setText("Settings saved. Microphone is off.")
        return True

    def start_listening(self, *, shortcut=False, continuous=False):
        if self.text_commands.worker and self.text_commands.worker.is_alive():
            self.show_error("Finish or cancel the text command before starting listening.")
            return
        if self.active or not self.save_settings():
            return
        self.error_message = ""
        try:
            if self.assistant.start(copy.deepcopy(self.config), self.speech_path,
                                    shortcut=shortcut, continuous=continuous):
                self._set_running(True)
                if continuous:
                    self.current_phase = "processing"
                    self.update_overlay()
            else:
                self.show_error("Wait for listening to finish stopping.")
        except (OSError, ValueError, RuntimeError) as exc:
            self.show_error(str(exc))

    def stop_listening(self):
        if self.active and not self.stopping:
            self.stopping = True
            self.assistant.stop()
            self.stop_button.setEnabled(False)
            self.tray_stop.setEnabled(False)
            self.overlays.set_state("idle", False)
            self.status.setText("Stopping; waiting for the current operation...")

    def shortcut_command(self):
        if self.quitting:
            return
        if self.stopping:
            self.show_error("Wait for listening to finish stopping.")
        elif self.active:
            if not self.assistant.request_command():
                self.show_error("Wait for the current command to finish before using the listening shortcut.")
        else:
            self.start_listening(shortcut=True)

    def toggle_continuous(self):
        if self.quitting:
            return
        if self.stopping:
            self.show_error("Wait for listening to finish stopping.")
        elif self.active:
            enabled = self.assistant.toggle_continuous()
            self.status.setText("Continuous listening enabled." if enabled else
                                "Continuous listening off; wake phrase listening remains active.")
            self.update_overlay()
        else:
            self.start_listening(continuous=True)

    def update_overlay(self):
        phase = self.current_phase
        if self.assistant.continuous.is_set():
            phase = "continuous_processing" if phase == "processing" else "continuous"
        self.overlays.set_state(phase, self.config.get("overlay_enabled", True))

    def _set_running(self, active):
        self.active = active
        self.stopping = False
        self.activity_indicator.setText("Listening active" if active else "Microphone off")
        self.tabs.setEnabled(not active)
        self.save_button.setEnabled(not active)
        self.start_button.setEnabled(not active)
        self.stop_button.setEnabled(active)
        self.tray_start.setEnabled(not active)
        self.tray_stop.setEnabled(active)
        self.tray.setIcon(icon(active))
        self.tray.setToolTip("Jarvis - listening active" if active else "Jarvis - microphone off")

    def poll(self):
        try:
            while True:
                kind, value = self.assistant.events.get_nowait()
                if kind == "status":
                    self.status.setText(value)
                elif kind == "heard":
                    self.heard.setText(f"Last heard: {value}")
                elif kind == "phase":
                    if not self.quitting:
                        self.current_phase = value
                        self.update_overlay()
                elif kind == "error":
                    self.error_message = value
                    self.show_error(value)
                elif kind == "done":
                    self.current_phase = "idle"
                    self.overlays.set_state("idle", False)
                    if not self.quitting:
                        self._set_running(False)
                    self.status.setText(f"Stopped: {self.error_message}" if self.error_message
                                        else "Stopped. Microphone is off.")
        except queue.Empty:
            pass
        self.poll_gaze()
        self.poll_text()

    def toggle_gaze(self):
        if self.gaze.worker and self.gaze.worker.is_alive():
            self.gaze.stop()
            self.gaze_button.setEnabled(False)
            self.status.setText("Stopping EyeTrax eye tracking...")
            return
        screen = self.application.primaryScreen()
        if screen is None:
            self.show_error("No primary display is available for eye tracking.")
            return
        geometry = screen.geometry()
        ratio = screen.devicePixelRatio()
        try:
            if self.gaze.start(ROOT / "models" / "face_landmarker.task",
                               round(geometry.width() * ratio), round(geometry.height() * ratio)):
                self.gaze_overlay = GazeOverlay(screen)
                self.gaze_button.setText("Stop eye tracking")
                self.status.setText("Starting camera and EyeTrax eye tracking...")
        except (OSError, RuntimeError) as exc:
            self.show_error(str(exc))

    def poll_gaze(self):
        try:
            while True:
                kind, value = self.gaze.events.get_nowait()
                if kind in ("calibration", "point") and self.gaze_overlay and not self.quitting:
                    self.gaze_overlay.update_point(value, kind == "calibration")
                elif kind == "status":
                    self.status.setText(value)
                elif kind == "lost":
                    if self.gaze_overlay:
                        self.gaze_overlay.hide()
                    self.status.setText(value)
                elif kind == "error":
                    self.show_error("Eye tracking: " + value)
                elif kind == "done":
                    if self.gaze_overlay:
                        self.gaze_overlay.close()
                        self.gaze_overlay = None
                    self.gaze_button.setText("Start eye tracking")
                    self.gaze_button.setEnabled(True)
        except queue.Empty:
            pass
        if (self.quitting and (not self.assistant.worker or not self.assistant.worker.is_alive())
                and (not self.text_commands.worker or not self.text_commands.worker.is_alive())
                and (not self.gaze.worker or not self.gaze.worker.is_alive())):
            self.timer.stop()
            self.overlays.close()
            self.tray.hide()
            self.application.quit()

    def show_error(self, message):
        self.status.setText(message)
        if self.isVisible():
            QMessageBox.warning(self, "Jarvis", message)
        elif self.tray_available:
            self.tray.showMessage("Jarvis", message, QSystemTrayIcon.MessageIcon.Warning, 10000)

    def show_window(self):
        if self.quitting:
            return
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def open_command_panel(self):
        if self.quitting:
            return
        if not self.command_panel.isVisible() and not (
            self.text_commands.worker and self.text_commands.worker.is_alive()
        ):
            try:
                with auto.UIAutomationInitializerInThread():
                    target = focused_target()
                self.text_target = (target, "")
            except (RuntimeError, comtypes.COMError) as exc:
                self.text_target = (None, str(exc) or "Windows could not inspect the selected field.")
            try:
                if "chrome" not in self.config["apps"]:
                    raise RuntimeError("Configure Chrome before navigating a page.")
                with auto.UIAutomationInitializerInThread():
                    self.text_page = (capture_page(self.config["apps"]["chrome"]), "")
            except (RuntimeError, comtypes.COMError) as exc:
                self.text_page = (None, str(exc) or "Windows could not inspect the browser page.")
        self.command_panel.show()
        self.command_panel.raise_()
        self.command_panel.activateWindow()
        self.command_panel.input.setFocus()

    def submit_text(self):
        text = self.command_panel.input.text().strip()
        if not text:
            self.command_panel.message.setText("Enter a command.")
            return
        if self.text_prompt:
            self.text_answer(text)
            return
        if self.active or (self.assistant.worker and self.assistant.worker.is_alive()):
            self.command_panel.message.setText("Stop voice listening before using a text command.")
            return
        if self.text_commands.worker and self.text_commands.worker.is_alive():
            self.command_panel.message.setText("A command is already running.")
            return
        self.command_panel.input.clear()
        self.command_panel.input.setEnabled(False)
        self.command_panel.send.setEnabled(False)
        self.command_panel.message.setText("Starting local AI...")
        self.text_commands.start(copy.deepcopy(self.config), text, self.text_target,
                                 self.text_page, int(self.command_panel.winId()))

    def text_answer(self, answer):
        if not self.text_prompt:
            return
        self.text_prompt = False
        self.command_panel.input.clear()
        self.command_panel.input.setEnabled(False)
        self.command_panel.send.setEnabled(False)
        self.command_panel.confirm.hide()
        self.text_commands.answer(answer)

    def cancel_text(self):
        self.text_prompt = False
        self.text_commands.stop()
        self.command_panel.hide()

    def poll_text(self):
        try:
            while True:
                kind, value = self.text_commands.events.get_nowait()
                if self.quitting:
                    if kind == "text_error":
                        self.show_error(value)
                    continue
                if kind in ("text_status", "text_response", "text_error"):
                    if kind != "text_status" or value.startswith(("Starting local AI", "Heard:")):
                        self.command_panel.message.setText(value.replace("Say confirm or cancel.",
                                                                         "Choose Confirm or Cancel."))
                    if kind == "text_error":
                        self.command_panel.show()
                elif kind == "phase":
                    self.text_confirmation = value == "confirmation"
                elif kind == "text_prompt":
                    self.text_prompt = True
                    is_confirmation = self.text_confirmation
                    self.command_panel.confirm.setVisible(is_confirmation)
                    self.command_panel.input.setEnabled(not is_confirmation)
                    self.command_panel.send.setEnabled(not is_confirmation)
                    self.command_panel.show()
                    self.command_panel.raise_()
                    self.command_panel.activateWindow()
                    if not is_confirmation:
                        self.command_panel.input.setFocus()
                elif kind == "text_refocus":
                    foreground = user32.GetForegroundWindow()
                    panel = int(self.command_panel.winId())
                    self.command_panel.hide()
                    if foreground == panel:
                        user32.SetForegroundWindow(value)
                    self.text_commands.refocus_event.set()
                elif kind == "text_done":
                    self.text_prompt = False
                    self.command_panel.input.setEnabled(True)
                    self.command_panel.send.setEnabled(True)
                    self.command_panel.confirm.hide()
                    if self.command_panel.isVisible():
                        self.command_panel.input.setFocus()
        except queue.Empty:
            pass

    def tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.show_window()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == event.Type.WindowStateChange and self.isMinimized() and self.tray_available:
            QTimer.singleShot(0, self.hide)

    def closeEvent(self, event):
        if not self.quitting and self.tray_available:
            event.ignore()
            self.hide()
        else:
            event.ignore()
            self.exit_app()

    def exit_app(self):
        if not self.quitting:
            self.quitting = True
            self.gaze.stop()
            if self.gaze_overlay:
                self.gaze_overlay.close()
            self.hide()
            self.text_commands.stop()
            self.command_panel.hide()
            if self.hotkey_registered:
                user32.UnregisterHotKey(int(self.winId()), 0x4A52)
                self.hotkey_registered = False
            if self.hotkey_filter.listening_id is not None:
                user32.UnregisterHotKey(int(self.winId()), self.hotkey_filter.listening_id)
                self.hotkey_filter.listening_id = None
            if self.hotkey_filter.continuous_id is not None:
                user32.UnregisterHotKey(int(self.winId()), self.hotkey_filter.continuous_id)
                self.hotkey_filter.continuous_id = None
            self.application.removeNativeEventFilter(self.hotkey_filter)
            self.setEnabled(False)
            self.stop_listening()
            self.overlays.set_state("idle", False)
            self.tray.setToolTip("Jarvis - exiting...")


def main():
    application = QApplication(sys.argv)
    application.setQuitOnLastWindowClosed(False)
    application.setStyle("Fusion")
    application.setStyleSheet(STYLE)
    instance = InstanceLock()
    try:
        try:
            acquired = instance.acquire()
        except OSError as exc:
            QMessageBox.critical(None, "Jarvis", f"Cannot verify whether Jarvis is already running: {exc}")
            return 1
        if not acquired:
            QMessageBox.information(None, "Jarvis", "Jarvis is already running. Check the system tray.")
            return 0
        try:
            config, speech_path = load_config()
        except (OSError, RuntimeError, ValueError) as exc:
            QMessageBox.critical(None, "Jarvis setup", str(exc))
            return 1
        window = MainWindow(application, config, speech_path)
        window.show()
        return application.exec()
    finally:
        instance.close()


if __name__ == "__main__":
    sys.exit(main())
