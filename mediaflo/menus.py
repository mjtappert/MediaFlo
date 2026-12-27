"""The app's own menus, drawn in QML. `Menu` keeps the part of QMenu's interface the window uses (addAction,
addMenu, addSeparator, clear, actions, popup, aboutToShow) over plain QActions, so the window fills its menus as it
always has; `MenuHost` hands an open menu's entries to AppMenu.qml and carries out the one chosen."""

import itertools

from PySide6.QtCore import QObject, QPoint, QTimer, Signal, Slot
from PySide6.QtGui import QAction, QCursor, QKeySequence

_ids = itertools.count(1)


def menu_text(text):
    """A QAction's text as a menu shows it: (label, shortcut), with the mnemonic marks taken out and && shown as &."""
    label, _, shortcut = text.partition("\t")
    label = label.replace("&&", "\0").replace("&", "").replace("\0", "&")
    return label, shortcut


class MenuAction(QAction):
    """A menu entry that opens a submenu; menu() gives the submenu, as QMenu.menuAction().menu() does."""

    def __init__(self, menu, parent=None):
        super().__init__(menu.title(), parent)
        self._menu = menu

    def menu(self):
        return self._menu


class Menu(QObject):
    aboutToShow = Signal()
    aboutToHide = Signal()
    changed = Signal()

    def __init__(self, parent=None, title=""):
        if isinstance(parent, str):
            parent, title = None, parent
        super().__init__(parent)
        self.id = f"menu{next(_ids)}"
        self._title = title
        self._actions = []
        self._tooltips = False
        self._visible = False
        self._menu_action = MenuAction(self, self)
        self._refresh = QTimer(self)
        self._refresh.setSingleShot(True)
        self._refresh.setInterval(0)
        self._refresh.timeout.connect(self.changed)

    def _watch(self, action):
        action.changed.connect(self._refresh.start)
        self._actions.append(action)
        self._refresh.start()
        return action

    def title(self):
        return self._title

    def setTitle(self, title):
        self._title = title
        self._menu_action.setText(title)

    def menuAction(self):
        return self._menu_action

    def addAction(self, text_or_action, callback=None):
        if isinstance(text_or_action, QAction):
            return self._watch(text_or_action)
        action = QAction(text_or_action, self)
        if callback is not None:
            action.triggered.connect(lambda _checked=False: callback())
        return self._watch(action)

    def addSeparator(self):
        action = QAction(self)
        action.setSeparator(True)
        return self._watch(action)

    def addMenu(self, title_or_menu):
        menu = title_or_menu if isinstance(title_or_menu, Menu) else Menu(self, title_or_menu)
        self._watch(menu.menuAction())
        return menu

    def clear(self):
        for action in self._actions:
            submenu = action.menu() if isinstance(action, MenuAction) else None
            if submenu is not None and submenu.parent() is self:
                submenu.deleteLater()
            elif action.parent() is self:
                action.deleteLater()
        self._actions = []
        self._refresh.start()

    def actions(self):
        return list(self._actions)

    def isEmpty(self):
        return not self._actions

    def setToolTipsVisible(self, visible):
        self._tooltips = bool(visible)

    def toolTipsVisible(self):
        return self._tooltips

    def isVisible(self):
        return self._visible

    def host(self):
        owner = self
        while owner is not None:
            host = getattr(owner, "menu_host", None)
            if host is not None:
                return host
            owner = owner.parent()
        return MenuHost.shared()

    def popup(self, position=None):
        """Open at `position`, a global QPoint, or at the pointer."""
        self.host().open(self, position)

    def exec(self, position=None):
        # Menus open without blocking: what is chosen runs once the menu has closed.
        self.popup(position)

    def hide(self):
        if self._visible:
            self.host().close(self)

    def entries(self):
        """The entries AppMenu.qml shows."""
        entries = []
        for action in self._actions:
            if not action.isVisible():
                continue
            if action.isSeparator():
                entries.append({"kind": "separator", "id": "", "text": "", "shortcut": "", "enabled": False,
                                "checkable": False, "checked": False, "tip": ""})
                continue
            submenu = action.menu() if isinstance(action, MenuAction) else None
            if submenu is not None:
                # QML asks for a submenu's entries by its id as it opens.
                self.host().register(submenu)
            label, shortcut = menu_text(action.text())
            if not shortcut and not action.shortcut().isEmpty():
                shortcut = action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
            entries.append({
                "kind": "menu" if submenu is not None else "action",
                "id": submenu.id if submenu is not None else f"{self.id}:{self._actions.index(action)}",
                "text": label, "shortcut": shortcut, "enabled": action.isEnabled(),
                "checkable": action.isCheckable(), "checked": action.isChecked(),
                "tip": action.toolTip() if self._tooltips and action.toolTip() != label else "",
                # Small art drawn before the text: one of icons.py's icons, or a logo for light and dark themes.
                "icon": action.property("menuIcon") or "",
                "logoLight": (action.property("menuLogo") or ("", ""))[0],
                "logoDark": (action.property("menuLogo") or ("", ""))[1],
                # A plugin's ID on its entry in the Plugins ▾ launcher, which can be dragged to reorder the plugins.
                "dragKey": action.property("dragKey") or "",
            })
        return entries


class MenuHost(QObject):
    """Opens menus in AppMenu.qml, given to QML as `menus`. `window` is the QQuickWindow they open over."""

    opened = Signal(str, "QVariantList", float, float, bool)
    refreshed = Signal(str, "QVariantList")
    closedAll = Signal()

    _shared = None

    def __init__(self, window=None, parent=None):
        super().__init__(parent)
        self.window = window
        self.menus = {}
        self.open_menus = []

    @classmethod
    def shared(cls):
        if cls._shared is None:
            cls._shared = cls()
        return cls._shared

    def register(self, menu):
        if menu.id not in self.menus:
            self.menus[menu.id] = menu
            menu.changed.connect(lambda menu=menu: self.refreshed.emit(menu.id, menu.entries()) if menu.isVisible() else None)
            menu.destroyed.connect(lambda _obj=None, key=menu.id: self.menus.pop(key, None))

    def show_menu(self, menu):
        self.register(menu)
        if not menu._visible:
            menu._visible = True
            self.open_menus.append(menu)
            menu.aboutToShow.emit()
        return menu.entries()

    def open(self, menu, position=None):
        for shown in list(self.open_menus):
            self.closed(shown.id)
        entries = self.show_menu(menu)
        at_pointer = position is None
        point = QPoint(position) if position is not None else QCursor.pos()
        if self.window is not None:
            point = self.window.mapFromGlobal(point)
        self.opened.emit(menu.id, entries, float(point.x()), float(point.y()), at_pointer)

    def close(self, menu):
        self.closed(menu.id)
        self.closedAll.emit()

    @Slot(str, result="QVariantList")
    def expand(self, menu_id):
        """A submenu is opening: fill it, as QMenu does on aboutToShow, and give its entries."""
        menu = self.menus.get(menu_id)
        return self.show_menu(menu) if menu is not None else []

    @Slot(str)
    def closed(self, menu_id):
        menu = self.menus.get(menu_id)
        if menu is not None and menu._visible:
            menu._visible = False
            if menu in self.open_menus:
                self.open_menus.remove(menu)
            menu.aboutToHide.emit()

    def action(self, entry_id):
        menu_id, _, index = entry_id.partition(":")
        menu = self.menus.get(menu_id)
        if menu is None or not index.isdigit() or int(index) >= len(menu._actions):
            return None
        return menu._actions[int(index)]

    @Slot(str)
    def trigger(self, entry_id):
        """Run the chosen entry once the menu has closed, so a dialog it opens does not open under the menu."""
        action = self.action(entry_id)
        if action is not None and action.isEnabled():
            QTimer.singleShot(0, action, action.trigger)
