"""AutomationFlo's full view: a window of its own with the schematic (AutomationFlo.qml), the window size button the
large windows share, and links from each tile to where it is set up. Settings → AutomationFlo shows a compact copy."""

from pathlib import Path

from PySide6.QtCore import Property, QRect, QSize, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import QDialog, QVBoxLayout

from . import flow
from .i18n import tr
from .quick import QuickPanel, dialog_parent, keep_open
from .window_sizes import WindowSizes

LOGO = Path(__file__).with_name("assets") / "mediaflo.svg"
# How often an open AutomationFlo looks again, so work in progress and new problems show.
REFRESH = 2000


def flow_words():
    """The words AutomationFlo's QML shows, in the interface language."""
    return {"title": "AutomationFlo", "summary": tr("How files move into, through, and out of MediaFlo on this computer"),
            "automatic": tr("Automatic"), "byHand": tr("By hand"), "metadata": tr("Titles and artwork"), "problem": tr("Needs a look"),
            "off": tr("Off"), "working": tr("Working"), "sendsTo": tr("Sends to"), "windowSize": tr("Window size"), "close": tr("Close"),
            "missing": tr("This folder is not there"), "logo": LOGO.as_uri(),
            "hint": tr("Choose a tile to see its folders and where it is set up."),
            "openFull": tr("Open full view"),
            "simplify": tr("Simplify"),
            "simplifyTip": tr("Leave out what is turned off, so only what happens now is drawn."),
            "help": tr("How to read AutomationFlo"),
            "helpTitle": tr("How to read AutomationFlo"),
            "helpText": tr("Files move left to right: where they come from, the plugins that prepare them, MediaFlo, "
                           "what sends them on, and where they end up. Solid arrows happen on their own, dashed gray ones "
                           "by hand, dashed blue ones bring titles and artwork, and orange ones need a look. Point at a "
                           "tile to trace its arrows, and click it for its folders and where it is set up."),
            "gotIt": tr("Got it"),
            "emptyTitle": tr("Not much to show yet"),
            "emptyText": tr("Files you add by hand go through MediaFlo to your folders. Choose watch folders for "
                            "Automation, or add plugins, and AutomationFlo shows where else files come from and go."),
            "setUpAutomation": tr("Set up Automation"),
            "addPlugins": tr("Add plugins")}


class FlowLinks:
    """The links a tile's card follows, for the window and for Settings: a folder, a Settings page, or a plugin at one
    of its settings. Mixed into a QObject with `main`, the MediaFlo main window."""

    @Slot(str)
    def openFlowFolder(self, path):
        if path and Path(path).expanduser().is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).expanduser())))

    @Slot(str)
    def openFlowSettings(self, page):
        configure = getattr(self.main, "configure", None)
        if callable(configure):
            QTimer.singleShot(0, self.main, lambda: configure(page=page))

    @Slot(str, str)
    def openFlowPlugin(self, identifier, key):
        configure = getattr(self.main, "configure_plugin", None)
        if callable(configure):
            configure(identifier, key)


class FlowWindow(FlowLinks, WindowSizes, QDialog):
    changed = Signal()

    def deleteLater(self):
        QuickPanel.release_all(self)
        super().deleteLater()

    def __init__(self, main):
        super().__init__(dialog_parent(main))
        keep_open(self, main)
        self.main = main
        self.setWindowTitle("AutomationFlo")
        self.setWindowIcon(QIcon(str(LOGO)))
        self.setWindowFlag(Qt.WindowType.WindowMinimizeButtonHint, True)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        available = self.screen().availableGeometry()
        self.standard_size = QSize(min(1320, int(available.width() * 0.9)), min(800, int(available.height() * 0.88)))
        self.setMinimumSize(min(900, self.standard_size.width()), min(560, self.standard_size.height()))
        rect = QRect(0, 0, self.standard_size.width(), self.standard_size.height())
        rect.moveCenter(available.center())
        self.setGeometry(rect)
        self.view = None
        self._state = {"windowSize": "standard", "windowSizes": self.window_size_choices(), "fullScreen": False, "maximized": False,
                       "flow": {"nodes": [], "edges": [], "lanes": []},
                       "helpShown": not main.settings.value(flow.HELP_KEY, False, type=bool),
                       "simplify": main.settings.value(flow.SIMPLIFY_KEY, False, type=bool)}
        self.timer = QTimer(self)
        self.timer.setInterval(REFRESH)
        self.timer.timeout.connect(self.refresh)
        self.refresh()
        self.view = QuickPanel("AutomationFloWindow", "flow", {"dialog": self, "words": flow_words()}, self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.view)

    @Property("QVariantMap", notify=changed)
    def state(self):
        return self._state

    def set_state(self, **values):
        changed = {key: value for key, value in values.items() if self._state.get(key) != value}
        if changed:
            self._state = {**self._state, **changed}
            self.changed.emit()

    @Slot()
    def refresh(self):
        self.set_state(flow=flow.build(self.main))

    @Slot()
    def dismissHelp(self):
        """The help shown the first time AutomationFlo opens was read; it stays away until asked for again."""
        self.main.settings.setValue(flow.HELP_KEY, True)
        self.set_state(helpShown=False)

    @Slot()
    def showHelp(self):
        self.set_state(helpShown=not self._state["helpShown"])

    @Slot(bool)
    def setSimplify(self, on):
        self.main.settings.setValue(flow.SIMPLIFY_KEY, bool(on))
        self.set_state(simplify=bool(on))
        self.refresh()
        changed = getattr(self.main, "flow_changed", None)
        if callable(changed):
            changed()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == event.Type.WindowStateChange:
            self._queue_window_state()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._queue_window_state()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
        self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)
