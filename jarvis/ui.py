import copy
import queue
import sys

import sounddevice as sd
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QPushButton,
    QSlider, QSystemTrayIcon, QTabWidget, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from .app import Assistant, ROOT, load_config, save_config
from .audio import microphones
from .overlay import Overlays
from .voice import DEFAULT_VOICE, VOICES


STYLE = """
QWidget { background: #10141d; color: #e5e9f4; font-family: 'Segoe UI'; font-size: 13px; }
QMainWindow { background: #10141d; }
QLabel#title { font-size: 24px; font-weight: 700; color: #f3f6ff; }
QLabel#subtitle, QLabel#hint { color: #a7b3ca; }
QLabel#status { background: #1b2535; border: 1px solid #354766; border-radius: 12px;
                padding: 15px; color: #d7e8ff; font-weight: 600; }
QTabWidget::pane { border: 1px solid #2a3547; border-radius: 10px; background: #151c28; }
QTabBar::tab { background: transparent; padding: 11px 20px; color: #a7b3ca; }
QTabBar::tab:selected { color: #8bc7ff; border-bottom: 3px solid #72baff; }
QLineEdit, QComboBox, QTableWidget { background: #202a39; color: #edf3ff;
    border: 1px solid #43526a; border-radius: 6px; padding: 7px; selection-background-color: #356496; }
QComboBox QAbstractItemView { background: #202a39; color: #edf3ff; selection-background-color: #356496; }
QHeaderView::section { background: #253244; color: #c9d6eb; border: 0; padding: 7px; }
QPushButton { background: #28374d; border: 1px solid #405776; border-radius: 8px; padding: 9px 16px; }
QPushButton:hover { background: #354c6a; }
QPushButton:disabled { background: #222934; color: #778398; border-color: #303b4b; }
QPushButton#primary { background: #82c2ff; color: #10233a; border: none; font-weight: 700; }
QPushButton#primary:hover { background: #a6d4ff; }
QCheckBox { spacing: 8px; }
QSlider::groove:horizontal { height: 5px; background: #43526a; border-radius: 2px; }
QSlider::handle:horizontal { background: #82c2ff; width: 15px; margin: -5px 0; border-radius: 7px; }
QMenu { background: #202a39; color: #edf3ff; border: 1px solid #43526a; }
QMenu::item { padding: 7px 26px; }
QMenu::item:selected { background: #354c6a; }
"""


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


class MainWindow(QMainWindow):
    def __init__(self, application, config, speech_path):
        super().__init__()
        self.application = application
        self.config = config
        self.speech_path = speech_path
        self.assistant = Assistant()
        self.overlays = Overlays(application)
        self.quitting = False
        self.active = False
        self.error_message = ""
        self.setWindowTitle("Jarvis")
        self.resize(800, 700)
        self.setMinimumSize(680, 560)
        self.setWindowIcon(icon(False))
        self._build_ui()
        self._build_tray()
        self._populate()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(100)
        self._set_running(False)
        if config.get("start_listening", False):
            QTimer.singleShot(0, self.start_listening)

    def _build_ui(self):
        container = QWidget()
        outer = QVBoxLayout(container)
        outer.setContentsMargins(26, 24, 26, 24)
        title = QLabel("JARVIS")
        title.setObjectName("title")
        subtitle = QLabel("Your private, local voice assistant")
        subtitle.setObjectName("subtitle")
        outer.addWidget(title)
        outer.addWidget(subtitle)
        self.status = QLabel("Stopped. Microphone is off.")
        self.status.setObjectName("status")
        self.status.setWordWrap(True)
        outer.addWidget(self.status)
        self.heard = QLabel("Last heard: nothing yet")
        self.heard.setObjectName("hint")
        self.heard.setWordWrap(True)
        outer.addWidget(self.heard)
        controls = QHBoxLayout()
        self.start_button = QPushButton("Start listening")
        self.start_button.setObjectName("primary")
        self.start_button.clicked.connect(self.start_listening)
        self.stop_button = QPushButton("Stop listening")
        self.stop_button.clicked.connect(self.stop_listening)
        controls.addWidget(self.start_button)
        controls.addWidget(self.stop_button)
        controls.addStretch()
        outer.addLayout(controls)
        self.tabs = QTabWidget()
        outer.addWidget(self.tabs, 1)
        self.tabs.addTab(self._general_tab(), "General")
        self.tabs.addTab(self._apps_tab(), "Applications")
        self.tabs.addTab(self._fields_tab(), "Dictation")
        bottom = QHBoxLayout()
        self.save_button = QPushButton("Save settings")
        self.save_button.setObjectName("primary")
        self.save_button.clicked.connect(self.save_settings)
        bottom.addStretch()
        bottom.addWidget(self.save_button)
        outer.addLayout(bottom)
        self.setCentralWidget(container)

    def _general_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(20, 20, 20, 20)
        form = QFormLayout()
        form.setSpacing(16)
        self.mic_combo = QComboBox()
        mic_row = QHBoxLayout()
        mic_row.addWidget(self.mic_combo, 1)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh_microphones)
        mic_row.addWidget(refresh)
        form.addRow("Microphone", mic_row)
        self.wake = QLineEdit()
        form.addRow("Wake phrase", self.wake)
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
        self.overlay_check = QCheckBox("Show blue command glow on all screens")
        self.start_check = QCheckBox("Start listening when Jarvis opens")
        layout.addWidget(self.overlay_check)
        layout.addWidget(self.start_check)
        hint = QLabel("The microphone remains off until listening starts. "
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
        layout = QVBoxLayout(tab)
        hint = QLabel("Only explicitly configured executables can be launched by voice.")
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

    def _fields_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        hint = QLabel("Dictation requires confirmation and is limited to the approved application "
                      "and exact accessibility label. Do not approve sensitive fields.")
        hint.setWordWrap(True)
        hint.setObjectName("hint")
        layout.addWidget(hint)
        self.fields_table = self._table(["Configured app name", "Exact accessible field label"])
        layout.addWidget(self.fields_table)
        controls = QHBoxLayout()
        add = QPushButton("Add field")
        add.clicked.connect(lambda: self.add_row(self.fields_table, ("", "")))
        remove = QPushButton("Remove selected")
        remove.clicked.connect(lambda: self.remove_row(self.fields_table))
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
        self.voice_combo.setCurrentIndex(self.voice_combo.findData(self.config.get("voice", DEFAULT_VOICE)))
        self.volume.setValue(self.config.get("voice_volume", 100))
        self.overlay_check.setChecked(self.config.get("overlay_enabled", True))
        self.start_check.setChecked(self.config.get("start_listening", False))
        self.refresh_microphones()
        for name, path in self.config["apps"].items():
            self.add_row(self.apps_table, (name, path))
        for field in self.config["dictation_fields"]:
            self.add_row(self.fields_table, (field["app"], field["label"]))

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
        rows = self.table_values(self.apps_table)
        if len({name for name, _ in rows}) != len(rows):
            QMessageBox.warning(self, "Settings", "Application names must be unique.")
            return False
        config["apps"] = dict(rows)
        config["dictation_fields"] = [{"app": app, "label": label}
                                      for app, label in self.table_values(self.fields_table)]
        try:
            save_config(config)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Settings", str(exc))
            return False
        self.config = config
        self.status.setText("Settings saved. Microphone is off.")
        return True

    def start_listening(self):
        if self.active or not self.save_settings():
            return
        self.error_message = ""
        try:
            if self.assistant.start(copy.deepcopy(self.config), self.speech_path):
                self._set_running(True)
        except (OSError, ValueError, RuntimeError) as exc:
            self.show_error(str(exc))

    def stop_listening(self):
        if self.active:
            self.assistant.stop()
            self.stop_button.setEnabled(False)
            self.tray_stop.setEnabled(False)
            self.overlays.set_state("idle", False)
            self.status.setText("Stopping; waiting for the current operation...")

    def _set_running(self, active):
        self.active = active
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
                    self.overlays.set_state(value, self.config.get("overlay_enabled", True))
                elif kind == "error":
                    self.error_message = value
                    self.show_error(value)
                elif kind == "done":
                    self.overlays.set_state("idle", False)
                    self._set_running(False)
                    self.status.setText(f"Stopped: {self.error_message}" if self.error_message
                                        else "Stopped. Microphone is off.")
        except queue.Empty:
            pass
        if self.quitting and (not self.assistant.worker or not self.assistant.worker.is_alive()):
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
        self.showNormal()
        self.raise_()
        self.activateWindow()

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
            self.setEnabled(False)
            self.stop_listening()
            self.overlays.set_state("idle", False)


def main():
    application = QApplication(sys.argv)
    application.setQuitOnLastWindowClosed(False)
    application.setStyle("Fusion")
    application.setStyleSheet(STYLE)
    try:
        config, speech_path = load_config()
    except (OSError, RuntimeError, ValueError) as exc:
        QMessageBox.critical(None, "Jarvis setup", str(exc))
        return 1
    window = MainWindow(application, config, speech_path)
    window.show()
    return application.exec()


if __name__ == "__main__":
    sys.exit(main())
