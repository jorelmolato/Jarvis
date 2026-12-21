from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence


DEFAULT_LISTENING_SHORTCUT = "Ctrl+I"
DEFAULT_CONTINUOUS_SHORTCUT = "Ctrl+L"


def parse_listening_shortcut(value):
    if not isinstance(value, str) or not value:
        raise ValueError("Choose a listening shortcut with a modifier and a letter, number, or function key.")
    sequence = QKeySequence.fromString(value, QKeySequence.SequenceFormat.PortableText)
    if sequence.count() != 1:
        raise ValueError("Choose a single listening shortcut.")
    combination = sequence[0]
    key = combination.key().value
    modifiers = combination.keyboardModifiers().value
    allowed = (Qt.KeyboardModifier.ControlModifier.value | Qt.KeyboardModifier.AltModifier.value
               | Qt.KeyboardModifier.ShiftModifier.value)
    if not modifiers or modifiers & ~allowed:
        raise ValueError("The listening shortcut needs Ctrl, Alt, or Shift.")
    if ord("A") <= key <= ord("Z") or ord("0") <= key <= ord("9"):
        virtual_key = key
    elif Qt.Key.Key_F1.value <= key <= Qt.Key.Key_F24.value:
        virtual_key = 0x70 + key - Qt.Key.Key_F1.value
    elif key == Qt.Key.Key_Space.value:
        virtual_key = 0x20
    else:
        raise ValueError("Use a letter, number, Space, or function key for the listening shortcut.")
    native_modifiers = 0x4000
    if modifiers & Qt.KeyboardModifier.AltModifier.value:
        native_modifiers |= 0x0001
    if modifiers & Qt.KeyboardModifier.ControlModifier.value:
        native_modifiers |= 0x0002
    if modifiers & Qt.KeyboardModifier.ShiftModifier.value:
        native_modifiers |= 0x0004
    if native_modifiers == 0x4003 and virtual_key == 0x20:
        raise ValueError("Ctrl+Alt+Space is reserved for text commands.")
    return native_modifiers, virtual_key
