"""Plain state objects for views drawn in QML.

Settings and the main window's footer used to keep hidden Qt Widgets as the state their QML mirrored, so every theme
change restyled widgets nobody saw. These objects keep the same small part of the widget API those callers use
(text(), setChecked(), currentData(), and so on) and say when they change, without being widgets.
"""

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QAction


class Control(QObject):
    """What every control has: text, a tooltip, and whether it is enabled and shown. `changed` fires on any change."""

    changed = Signal()

    def __init__(self, text="", tooltip="", parent=None):
        super().__init__(parent)
        self._text = text
        self._tooltip = tooltip
        self._enabled = True
        self._hidden = False
        self._accessible_name = ""
        self._accessible_description = ""

    def _set(self, name, value):
        if getattr(self, name) != value:
            setattr(self, name, value)
            self.changed.emit()
            return True
        return False

    def text(self):
        return self._text

    def setText(self, text):
        self._set("_text", text)

    def toolTip(self):
        return self._tooltip

    def setToolTip(self, tooltip):
        self._set("_tooltip", tooltip)

    def isEnabled(self):
        return self._enabled

    def setEnabled(self, enabled):
        self._set("_enabled", bool(enabled))

    def isHidden(self):
        return self._hidden

    def isVisible(self):
        return not self._hidden

    def setVisible(self, visible):
        self._set("_hidden", not visible)

    def show(self):
        self.setVisible(True)

    def hide(self):
        self.setVisible(False)

    def accessibleName(self):
        return self._accessible_name

    def setAccessibleName(self, name):
        self._set("_accessible_name", name)

    def accessibleDescription(self):
        return self._accessible_description

    def setAccessibleDescription(self, description):
        self._set("_accessible_description", description)

    def setFocus(self):
        """QML owns keyboard focus; validation asking for it is harmless."""

    def clear(self):
        self.setText("")


class Label(Control):
    """Text shown as it is, such as an example or a status line. `role` tells QML how to style it."""

    def __init__(self, text="", role="", rich=False, parent=None):
        super().__init__(text, "", parent)
        self.role = role
        self.rich = rich


class Switch(Control):
    clicked = Signal(bool)
    toggled = Signal(bool)

    def __init__(self, text="", checked=False, tooltip="", parent=None):
        super().__init__(text, tooltip, parent)
        self._checked = bool(checked)

    def isChecked(self):
        return self._checked

    def setChecked(self, checked):
        if self._set("_checked", bool(checked)):
            self.toggled.emit(self._checked)

    def toggle(self):
        self.setChecked(not self._checked)

    def click(self):
        if self._enabled:
            self.toggle()
            self.clicked.emit(self._checked)


class ActionList(QObject):
    """A menu's entries as QActions, for a button whose menu QML draws."""

    aboutToShow = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._actions = []

    def addAction(self, text, callback=None):
        action = QAction(text, self)
        if callback is not None:
            action.triggered.connect(lambda _checked=False: callback())
        self._actions.append(action)
        return action

    def addSeparator(self):
        action = QAction(self)
        action.setSeparator(True)
        self._actions.append(action)
        return action

    def clear(self):
        for action in self._actions:
            action.deleteLater()
        self._actions = []

    def actions(self):
        return list(self._actions)


class Button(Control):
    clicked = Signal()

    def __init__(self, text="", tooltip="", icon="", parent=None):
        super().__init__(text, tooltip, parent)
        self.icon = icon
        # How QML draws it: "primary" filled with the accent, "emphasis" outlined in it, "chip" as a rounded chip.
        self.role = ""
        self._menu = None
        self._checkable = False
        self._checked = False
        self._group = None

    def click(self):
        if self._enabled:
            if self._checkable and not (self._checked and self._group is not None):
                self.setChecked(not self._checked)
            self.clicked.emit()

    def isCheckable(self):
        return self._checkable

    def setCheckable(self, checkable):
        self._checkable = bool(checkable)

    def isChecked(self):
        return self._checked

    def setChecked(self, checked):
        checked = bool(checked) and self._checkable
        if self._group is not None and checked:
            for other in self._group:
                if other is not self:
                    other._set("_checked", False)
        self._set("_checked", checked)

    def join(self, group):
        """Make this one of a list of buttons of which only one is checked, as an exclusive QButtonGroup does."""
        self._group = group
        group.append(self)

    def menu(self):
        return self._menu

    def setMenu(self, menu):
        self._menu = menu


class LineEdit(Control):
    textChanged = Signal(str)
    textEdited = Signal(str)
    editingFinished = Signal()
    returnPressed = Signal()

    def __init__(self, text="", placeholder="", tooltip="", password=False, parent=None):
        super().__init__(text, tooltip, parent)
        self._placeholder = placeholder
        self.password = password

    def setText(self, text):
        if self._set("_text", text):
            self.textChanged.emit(text)

    def edit(self, text):
        """Text typed in QML: textEdited fires as well, as it does for typing in a QLineEdit."""
        if text != self._text:
            self.setText(text)
            self.textEdited.emit(text)

    def insert(self, text):
        self.setText(self._text + text)

    def clear(self):
        self.setText("")

    def placeholderText(self):
        return self._placeholder

    def setPlaceholderText(self, text):
        self._set("_placeholder", text)


class TextArea(LineEdit):
    """Several lines of text, such as a list with one entry per line."""

    def __init__(self, text="", placeholder="", height=80, tooltip="", parent=None):
        super().__init__(text, placeholder, tooltip, parent=parent)
        self.height = height

    def toPlainText(self):
        return self._text

    def setPlainText(self, text):
        self.setText(text)

    def insertPlainText(self, text):
        self.insert(text)


class Choice(Control):
    """A dropdown: items of (text, data), one chosen."""

    currentIndexChanged = Signal(int)

    def __init__(self, items=(), tooltip="", parent=None):
        super().__init__("", tooltip, parent)
        self._items = []
        self._index = -1
        for text, data in items:
            self.addItem(text, data)

    def addItem(self, text, data=None):
        self._items.append((text, data))
        self.changed.emit()
        if self._index < 0:
            self.setCurrentIndex(0)

    def clear(self):
        self._items = []
        self.setCurrentIndex(-1)
        self.changed.emit()

    def count(self):
        return len(self._items)

    def itemText(self, index):
        return self._items[index][0] if 0 <= index < len(self._items) else ""

    def itemData(self, index):
        return self._items[index][1] if 0 <= index < len(self._items) else None

    def findData(self, data):
        return next((index for index, (_, value) in enumerate(self._items) if value == data), -1)

    def currentIndex(self):
        return self._index

    def setCurrentIndex(self, index):
        index = index if 0 <= index < len(self._items) else -1
        if self._set("_index", index):
            self.currentIndexChanged.emit(index)

    def currentData(self):
        return self.itemData(self._index)

    def currentText(self):
        return self.itemText(self._index)

    def text(self):
        return self.currentText()


class Number(Control):
    valueChanged = Signal(int)

    def __init__(self, value=0, minimum=0, maximum=99, suffix="", parent=None):
        super().__init__("", "", parent)
        self._minimum, self._maximum, self._suffix = minimum, maximum, suffix
        self._value = min(max(value, minimum), maximum)

    def value(self):
        return self._value

    def setValue(self, value):
        value = min(max(int(value), self._minimum), self._maximum)
        if self._set("_value", value):
            self.valueChanged.emit(value)

    def minimum(self):
        return self._minimum

    def maximum(self):
        return self._maximum

    def setRange(self, minimum, maximum):
        self._minimum, self._maximum = minimum, maximum
        self.changed.emit()
        self.setValue(self._value)

    def suffix(self):
        return self._suffix

    def setSuffix(self, suffix):
        self._set("_suffix", suffix)


class Progress(Control):
    """A progress bar's range and value; a range of 0 to 0 means busy, with no measure of how far it has got."""

    def __init__(self, parent=None):
        super().__init__("", "", parent)
        self._minimum, self._maximum, self._value = 0, 100, 0

    def minimum(self):
        return self._minimum

    def maximum(self):
        return self._maximum

    def value(self):
        return self._value

    def setRange(self, minimum, maximum):
        if (self._minimum, self._maximum) != (minimum, maximum):
            self._minimum, self._maximum = minimum, maximum
            self.changed.emit()

    def setValue(self, value):
        self._set("_value", value)


class StatusLine(QObject):
    """The status bar's message, as QStatusBar keeps it: a message with a timeout clears itself when it runs out."""

    messageChanged = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._message = ""
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.clearMessage)

    def showMessage(self, message, timeout=0):
        self._timer.stop()
        if timeout > 0:
            self._timer.start(timeout)
        if message != self._message:
            self._message = message
            self.messageChanged.emit(message)

    def clearMessage(self):
        self.showMessage("")

    def currentMessage(self):
        return self._message
