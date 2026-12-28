"""Settings as data for its QML presentation: pages of cards, each row naming the state controls it shows.

The dialog builds pages from SettingsCard rows that hold plain state controls (see state_controls); SettingsBridge turns
them into the map Settings.qml draws and passes what QML changes back to those controls. No widgets are involved.
"""

import hashlib
import unicodedata
from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot, QTimer, QUrl
from PySide6.QtGui import QDesktopServices

from .core import normalized_name
from .i18n import tr
from .state_controls import Button, Choice, Control, Label, LineEdit, Number, Switch, TextArea
from .ui_helpers import settings_link_html, settings_page


def search_key(text):
    return normalized_name("".join(char for char in unicodedata.normalize("NFD", text)
                                   if not unicodedata.combining(char)))


class Static:
    """Fixed content in a row: text, a picture, or both. `role` tells QML how to style the text."""

    def __init__(self, text="", picture=None, rich=False, role=""):
        self.text, self.picture, self.rich, self.role = text, picture, rich, role


class Picture:
    """An image drawn for the current theme and screen: a metadata source's logo, a fast-start bolt, a QR code, or a
    file."""

    def __init__(self, kind, *args):
        self.kind, self.args = kind, args


class SettingsCard:
    """A titled group of rows. Each add_* method adds one row of a kind Settings.qml lays out."""

    def __init__(self, title="", description="", collapsible=False, collapsed=False, on_collapse=None):
        """A `collapsible` card can be folded to its title, for long lists people only look at now and then; it starts
        `collapsed` or not, and `on_collapse(collapsed)` is told each time it is folded or opened, to remember it."""
        self.title, self.description = title, description
        self.collapsible, self.collapsed, self.on_collapse = collapsible, collapsible and collapsed, on_collapse
        self.rows = []

    def _add(self, **row):
        self.rows.append({"label": "", "note": "", "controls": (), "static": (), **row})

    def add_row(self, label, *controls, note="", static=(), heading=False, label_picture=None, label_icon="",
                label_badge="", badge_tip="", label_detail="", actions=(), lead=()):
        """Controls, with the row's label shown beside a single control, and static text after them. A `heading`
        label names the thing the row is about, such as a plugin, so it stands out like a title. A `label_icon`, one of
        MediaFlo's line icons, is drawn in the theme's text color before a label with no picture. A `label_badge`, such
        as BETA, is a small pill after the label, explained by `badge_tip`. `label_detail`, such as a version, follows
        the label in muted text, and `actions` are buttons at the right end of the label's line. `lead` controls, such
        as a switch turning the thing on or off, come first on that line, so they line up from row to row however many
        actions each has."""
        self._add(kind="controls", label=label, controls=controls, static=tuple(static), note=note, heading=heading,
                  label_picture=label_picture, label_icon=label_icon, label_badge=label_badge, badge_tip=badge_tip,
                  label_detail=label_detail, actions=tuple(actions), lead=tuple(lead))

    def add_text(self, *static, label="", note="", label_picture=None):
        """Text or pictures with no control, such as a hint, an example, or a tool's status."""
        self._add(kind="static", label=label, static=static, note=note, label_picture=label_picture)

    def add_flow(self, label, pictures, note=""):
        """Pictures side by side, such as the sources' logos."""
        self._add(kind="flow", label=label, static=tuple(Static(picture=picture) for picture in pictures), note=note)

    def add_legend(self, label, entries, note=""):
        """(picture, caption) pairs, one under another."""
        self._add(kind="legend", label=label, entries=tuple(entries), note=note)

    def add_grid(self, label, entries, note=""):
        """(name, field, suffix, switch or None) rows of named fields, lined up."""
        self._add(kind="grid", label=label, entries=tuple(entries), note=note)

    def add_pair(self, key, action):
        """A keyboard shortcut and what it does."""
        self._add(kind="pair", label=key, static=(Static(action),))

    def add_credit(self, picture, text):
        """A source's logo beside the credit it asks for."""
        self._add(kind="credit", label_picture=picture, static=(Static(text, rich=True, role="sourceCredit"),))

    def add_header(self, picture, static, controls):
        """A large picture beside a title, text, and controls, as at the top of About."""
        self._add(kind="header", static=(Static(picture=picture), *static), controls=tuple(controls))

    def controls(self):
        for row in self.rows:
            yield from row.get("lead", ())
            yield from row.get("actions", ())
            yield from row["controls"]
            yield from (item for item in row["static"] if isinstance(item, Control))
            for entry in row.get("entries", ()) if row["kind"] == "grid" else ():
                yield from (control for control in (entry[1], entry[3]) if control is not None)


class SettingsPage:
    def __init__(self, title, summary, *cards, actions=()):
        """`actions` are the page's quick actions, beside its title so they never scroll out of reach: buttons, or
        (button, card) pairs whose card is brought into view when the button is used, such as a QR code it shows.
        A button may also be in a card; both places draw the same control."""
        self.title, self.summary, self.cards = title, summary, cards
        self.actions = tuple(action if isinstance(action, tuple) else (action, None) for action in actions)
        self.group = ""


class PageStack(QObject):
    """Which page Settings shows, with the part of QStackedWidget's interface the dialog and its callers use."""

    currentChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pages = []
        self.index = 0

    def addWidget(self, page):
        self.pages.append(page)

    def count(self):
        return len(self.pages)

    def widget(self, index):
        return self.pages[index] if 0 <= index < len(self.pages) else None

    def indexOf(self, page):
        return self.pages.index(page) if page in self.pages else -1

    def currentIndex(self):
        return self.index

    def setCurrentIndex(self, index):
        if 0 <= index < len(self.pages) and index != self.index:
            self.index = index
            self.currentChanged.emit(index)

    def currentWidget(self):
        return self.widget(self.index)

    def setCurrentWidget(self, page):
        self.setCurrentIndex(self.indexOf(page))


class SettingsBridge(QObject):
    stateChanged = Signal()
    # A page's quick action was used whose card should be brought into view: (page, card).
    revealRequested = Signal(int, int)

    def __init__(self, dialog, parent=None):
        super().__init__(parent)
        self.dialog = dialog
        self.panel = None
        self.controls = {}
        self._keys = {}
        self._images = {}
        self._state = {}
        # A burst of changes, such as a naming preset filling in every name, is drawn once.
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self.sync)
        for page in dialog.tabs.pages:
            controls = [control for card in page.cards for control in card.controls()]
            for control in dict.fromkeys(controls + [action for action, _ in page.actions]):
                self._key(control)
                control.changed.connect(self._timer.start)
            for action, card in page.actions:
                if card in page.cards and hasattr(action, "clicked"):
                    action.clicked.connect(lambda *_args, page=page, card=card: self.revealRequested.emit(
                        self.dialog.tabs.pages.index(page), page.cards.index(card)))
        dialog.tabs.currentChanged.connect(self.sync)
        self.sync()

    state = Property("QVariantMap", lambda self: self._state, notify=stateChanged)

    def _key(self, control):
        key = self._keys.get(control)
        if key is None:
            key = f"setting_{control.objectName() or len(self._keys)}"
            self._keys[control] = key
            self.controls[key] = control
        return key

    @Slot(str, result="QVariantList")
    def searchSettings(self, query):
        """Return the best match in each card, using labels and help text rather than saved values."""
        query = search_key(query)
        words = query.split()
        if not words:
            return []

        results = []
        for page_index, page in enumerate(self._state["pages"]):
            for card_index, card in enumerate(page["cards"]):
                title = card["title"] or page["title"]
                context = search_key(f"{page['title']} {title}")
                entries = [(title, card["description"])]
                for row in card["rows"]:
                    labels = [row["label"], *(control.get("label", "") for control in row["controls"]),
                              *(field["label"] for field in row["gridRows"])]
                    entries.extend((label, row.get("note", "")) for label in labels if label)
                    entries.extend((field["toggle"]["label"], field["toggle"]["tooltip"])
                                   for field in row["gridRows"] if field.get("toggle"))
                best = None
                for label, note in entries:
                    key = search_key(label)
                    if query == key:
                        rank = 0
                    elif all(word in key for word in words):
                        rank = 1
                    elif all(word in f"{key} {context}" for word in words):
                        rank = 2
                    elif all(word in f"{key} {context} {search_key(note)}" for word in words):
                        rank = 3
                    else:
                        continue
                    if best is None or rank < best[0]:
                        best = rank, label
                if best is not None:
                    rank, label = best
                    path = page["title"] if title in (label, page["title"]) else f"{page['title']} → {title}"
                    results.append((rank, {"label": label, "path": path, "page": page_index, "card": card_index}))
        return [result for _, result in sorted(results, key=lambda entry: entry[0])]

    def _picture(self, picture):
        """(address, logical width, logical height) of a picture, drawn for the theme and screen it is shown on."""
        if picture is None:
            return "", 0, 0
        if picture.kind == "file":
            path, width, height = picture.args
            return Path(path).as_uri(), width, height
        if self.panel is None:
            return "", 0, 0
        from .source_logos import dark_background, logo_pixmap
        from .queue_table import bolt_pixmap

        ratio = self.dialog.devicePixelRatioF() or 1.0
        dark = dark_background(self.dialog.palette())
        key = (picture.kind, picture.args, dark, ratio)
        if key not in self._images:
            if picture.kind == "logo":
                source, height = picture.args
                pixmap = logo_pixmap(source, height, dark, ratio)
            elif picture.kind == "qr":
                from .remote import qr_pixmap

                text, size = picture.args
                pixmap = qr_pixmap(text, size, ratio)
            else:
                level, size = picture.args
                pixmap = bolt_pixmap(level, size, ratio)
            if pixmap is None or pixmap.isNull():
                self._images[key] = ("", 0, 0)
            else:
                size = pixmap.deviceIndependentSize()
                # A QR code's text holds the pairing code, and slashes would break the image's address: name it by a hash.
                args = (hashlib.sha256(picture.args[0].encode()).hexdigest()[:16], *picture.args[1:]) if picture.kind == "qr" else picture.args
                name = "-".join(map(str, (picture.kind, *args, int(dark), ratio)))
                self._images[key] = (self.panel.images.put(name, pixmap.toImage()), round(size.width()), round(size.height()))
        return self._images[key]

    def refresh_pictures(self):
        """Draw the pictures again when the theme switches between light and dark or the screen's pixels change; the
        rest of Settings follows the theme in QML."""
        from .source_logos import dark_background

        if (dark_background(self.dialog.palette()), self.dialog.devicePixelRatioF()) != self._look:
            self.sync()

    def _control(self, control, fallback_label=""):
        common = {"key": self._key(control), "enabled": control.isEnabled(), "tooltip": control.toolTip()}
        if isinstance(control, Switch):
            return {**common, "type": "switch", "label": control.text() or control.accessibleName() or fallback_label,
                    "value": control.isChecked()}
        if isinstance(control, Choice):
            return {**common, "type": "select", "value": control.currentIndex(),
                    "options": [control.itemText(index) for index in range(control.count())]}
        if isinstance(control, TextArea):
            return {**common, "type": "textarea", "value": control.toPlainText(), "placeholder": control.placeholderText(),
                    "height": control.height, "label": control.accessibleName() or fallback_label}
        if isinstance(control, LineEdit):
            return {**common, "type": "password" if control.password else "text", "value": control.text(),
                    "placeholder": control.placeholderText(), "label": control.accessibleName() or fallback_label}
        if isinstance(control, Number):
            return {**common, "type": "number", "value": control.value(), "minimum": control.minimum(),
                    "maximum": control.maximum(), "suffix": control.suffix(), "label": control.accessibleName() or fallback_label}
        if isinstance(control, Button):
            menu = control.menu()
            if menu is not None:
                # A menu filled as it opens, such as the labels from Settings → Filenames, is filled now: QML shows
                # these options when it opens.
                menu.aboutToShow.emit()
                options = [{"index": index, "label": action.text().replace("\t", "  ")}
                           for index, action in enumerate(menu.actions()) if not action.isSeparator()]
                return {**common, "type": "menu", "label": control.text(), "options": options}
            return {**common, "type": "button", "label": control.text(), "icon": control.icon}
        return common

    def _static(self, item):
        if isinstance(item, Label):
            return {"text": item.text(), "image": "", "width": 0, "height": 0, "rich": item.rich, "role": item.role}
        image, width, height = self._picture(item.picture)
        return {"text": item.text, "image": image, "width": width, "height": height, "rich": item.rich, "role": item.role}

    def _row(self, row):
        kind = row["kind"]
        label_image = self._picture(row.get("label_picture"))[0]
        static = [self._static(item) for item in row["static"]]
        result = {"label": row["label"], "labelImage": label_image, "labelIcon": "" if label_image else row.get("label_icon", ""),
                  "labelHeading": bool(row.get("heading")),
                  "labelBadge": row.get("label_badge", ""), "badgeTip": row.get("badge_tip", ""),
                  "labelDetail": row.get("label_detail", ""),
                  "labelActions": [self._control(control) for control in row.get("actions", ())],
                  "labelLead": [self._control(control) for control in row.get("lead", ())],
                  "controls": [], "static": static, "gridRows": [],
                  "staticFirst": False, "staticFlow": False, "staticHeader": False, "pair": False}
        if row["note"]:
            result["note"] = row["note"]
            result["noteLink"] = settings_link_html(row["note"])
        if kind == "controls":
            controls = row["controls"]
            entries = [self._control(control, row["label"] if len(controls) == 1 else "") for control in controls]
            types = [entry["type"] for entry in entries]
            # A lone switch says what it does itself; other single controls, and a choice with its number or button or a
            # field with its button, sit under the row's label, as does everything in a row headed by what it is about.
            if not (row.get("heading") or (len(entries) == 1 and types[0] != "switch")
                    or types in (["select", "number"], ["select", "button"], ["text", "button"])):
                result["label"] = ""
            result["controls"] = entries
        elif kind == "static":
            result["staticFirst"] = any(value["image"] for value in static)
        elif kind == "flow":
            result["staticFlow"] = True
        elif kind == "legend":
            result["legendRows"] = [{"image": self._picture(picture)[0], "text": text} for picture, text in row["entries"]]
        elif kind == "grid":
            result["gridRows"] = [{"label": name, "suffix": suffix, "field": self._control(field),
                                   "toggle": self._control(toggle) if toggle is not None else None}
                                  for name, field, suffix, toggle in row["entries"]]
        elif kind == "pair":
            result["pair"] = True
        elif kind == "diagram":
            # AutomationFlo's schematic, drawn small, with a way into its own window (flow.py).
            result["flowDiagram"] = True
            result["flow"] = row.get("flow") or {}
        elif kind == "credit":
            result["sourceCredit"] = True
        elif kind == "header":
            result["staticHeader"] = True
            result["controls"] = [self._control(control) for control in row["controls"]]
        return result

    def _card(self, card):
        return {"title": card.title, "description": card.description, "descriptionLink": settings_link_html(card.description),
                "collapsible": card.collapsible, "collapsed": card.collapsed, "rows": [self._row(row) for row in card.rows]}

    def _page_actions(self, page):
        return [{**self._control(action), "reveal": page.cards.index(card) if card in page.cards else -1}
                for action, card in page.actions]

    def sync(self, *_args):
        from .source_logos import dark_background

        self._timer.stop()
        self._look = (dark_background(self.dialog.palette()), self.dialog.devicePixelRatioF())
        pages = [{"title": page.title, "description": page.summary, "cards": [self._card(card) for card in page.cards],
                  "actions": self._page_actions(page), "group": page.group} for page in self.dialog.tabs.pages]
        state = {"pages": pages, "page": self.dialog.tabs.currentIndex(), "search": tr("Search settings"), "results": tr("Search results"),
                 "clearSearch": tr("Clear search"), "noResults": tr("No settings found."), "save": tr("Save"),
                 "expandCard": tr("Show {v0}"), "collapseCard": tr("Hide {v0}")}
        if state != self._state:
            self._state = state
            self.stateChanged.emit()

    @Slot(str)
    def openLink(self, link):
        """A link in help text: `settings:<key>` goes to that page here, and anything else opens in the browser."""
        key = settings_page(link)
        if key:
            self.dialog.show_page(key)
        else:
            QDesktopServices.openUrl(QUrl(link))

    # AutomationFlo's links from the Settings page: a folder, another Settings page, a plugin, or its own window.

    @Slot(str)
    def openFlowFolder(self, path):
        if path and Path(path).expanduser().is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).expanduser())))

    @Slot(str)
    def openFlowSettings(self, page):
        self.dialog.show_page(page)

    @Slot(str, str)
    def openFlowPlugin(self, identifier, key):
        main = getattr(self.dialog, "main", None)
        if hasattr(main, "configure_plugin"):
            self.dialog.reject()
            QTimer.singleShot(0, main, lambda: main.configure_plugin(identifier, key))

    @Slot()
    def openFlowWindow(self):
        main = getattr(self.dialog, "main", None)
        if hasattr(main, "show_flow_window"):
            main.show_flow_window()

    @Slot(int, int, bool)
    def setCollapsed(self, page, card, collapsed):
        """Fold a collapsible card to its title, or open it."""
        pages = self.dialog.tabs.pages
        cards = pages[page].cards if 0 <= page < len(pages) else ()
        found = cards[card] if 0 <= card < len(cards) else None
        if found is not None and found.collapsible and found.collapsed != collapsed:
            found.collapsed = collapsed
            if found.on_collapse is not None:
                found.on_collapse(collapsed)
        self.sync()

    @Slot(int)
    def selectPage(self, index):
        self.dialog.tabs.setCurrentIndex(index)

    @Slot(str, str)
    def setText(self, key, value):
        control = self.controls.get(key)
        if isinstance(control, LineEdit):
            if control is self.dialog.movie_template or control is self.dialog.tv_template:
                self.dialog.template_target = control
            control.edit(value)
        self.sync()

    @Slot(str, bool)
    def setChecked(self, key, value):
        control = self.controls.get(key)
        if isinstance(control, Switch):
            control.setChecked(value)
        self.sync()

    @Slot(str, int)
    def setIndex(self, key, index):
        control = self.controls.get(key)
        if isinstance(control, Choice):
            control.setCurrentIndex(index)
        elif isinstance(control, Number):
            control.setValue(index)
        self.sync()

    @Slot(str)
    def click(self, key):
        control = self.controls.get(key)
        if isinstance(control, (Button, Switch)):
            control.click()
        self.sync()

    @Slot(str, int)
    def triggerMenu(self, key, index):
        control = self.controls.get(key)
        if isinstance(control, Button) and control.menu() is not None:
            actions = control.menu().actions()
            if 0 <= index < len(actions) and not actions[index].isSeparator():
                actions[index].trigger()
        self.sync()

    @Slot()
    def accept(self):
        self.dialog.accept()
        self.sync()

    @Slot()
    def reject(self):
        self.dialog.reject()
