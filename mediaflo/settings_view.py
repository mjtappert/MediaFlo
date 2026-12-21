"""Expose the existing Settings dialog controls and behavior to its QML presentation."""

import unicodedata

from PySide6.QtCore import Property, QObject, Signal, Slot, Qt, QSignalBlocker, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap, QTextCursor
from PySide6.QtWidgets import (
    QAbstractButton, QCheckBox, QComboBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,
    QScrollArea, QSpinBox, QTextEdit, QWidget,
)

from .cards import Card
from .core import normalized_name
from .i18n import tr
from .ui_helpers import settings_link_html, settings_page


def search_key(text):
    return normalized_name("".join(char for char in unicodedata.normalize("NFD", text)
                                   if not unicodedata.combining(char)))


class SettingsBridge(QObject):
    stateChanged = Signal()

    def __init__(self, dialog, parent=None):
        super().__init__(parent)
        self.dialog = dialog
        self.panel = None
        self.controls = {}
        self._images = {}
        self._state = {}
        self._worker_timer = QTimer(self)
        self._worker_timer.setInterval(300)
        self._worker_timer.timeout.connect(self._sync_worker)
        self.sync()
        dialog.tabs.currentChanged.connect(self.sync)
        for control in self.controls.values():
            if isinstance(control, QLineEdit):
                control.textChanged.connect(self.sync)
            elif isinstance(control, QPlainTextEdit):
                control.textChanged.connect(self.sync)
            elif isinstance(control, QComboBox):
                control.currentIndexChanged.connect(self.sync)
            elif isinstance(control, QCheckBox):
                control.toggled.connect(self.sync)
            elif isinstance(control, QSpinBox):
                control.valueChanged.connect(self.sync)

    state = Property("QVariantMap", lambda self: self._state, notify=stateChanged)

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

    @staticmethod
    def _supported(widget):
        return isinstance(widget, (QCheckBox, QComboBox, QLineEdit, QPlainTextEdit, QSpinBox, QAbstractButton))

    def _control_widgets(self, root):
        candidates = []
        if self._supported(root):
            candidates.append(root)
        candidates.extend(root.findChildren(QWidget))
        found = []
        supported_types = (QCheckBox, QComboBox, QLineEdit, QPlainTextEdit, QSpinBox, QAbstractButton)
        for widget in candidates:
            if not isinstance(widget, supported_types) or widget in found:
                continue
            ancestor = widget.parentWidget()
            nested_editor = False
            while ancestor is not None:
                if isinstance(ancestor, (QComboBox, QSpinBox)):
                    nested_editor = True
                    break
                if ancestor is root:
                    break
                ancestor = ancestor.parentWidget()
            if not nested_editor:
                found.append(widget)
        return found

    def _image(self, widget):
        if self.panel is None:
            return ""
        pixmap = widget.pixmap() if isinstance(widget, QLabel) else QPixmap()
        if pixmap is None or pixmap.isNull():
            return ""
        key = str(id(widget))
        image = pixmap.toImage()
        previous = self._images.get(key)
        if previous is not None and previous[1] == image:
            return previous[0]
        url = self.panel.images.put(f"settings-{key}", image)
        self._images[key] = (url, image)
        return url

    def _control(self, widget, fallback_label=""):
        key = str(id(widget))
        self.controls[key] = widget
        common = {"key": key, "enabled": widget.isEnabled(), "tooltip": widget.toolTip()}
        if isinstance(widget, QCheckBox):
            return {
                **common, "type": "switch", "label": widget.text() or widget.accessibleName() or fallback_label,
                "value": widget.isChecked(),
            }
        if isinstance(widget, QComboBox):
            return {
                **common, "type": "select", "value": widget.currentIndex(),
                "options": [widget.itemText(index) for index in range(widget.count())],
            }
        if isinstance(widget, QLineEdit):
            return {
                **common, "type": "password" if widget.echoMode() == QLineEdit.EchoMode.Password else "text",
                "value": widget.text(), "placeholder": widget.placeholderText(),
                "label": widget.accessibleName() or fallback_label,
            }
        if isinstance(widget, QPlainTextEdit):
            height = widget.minimumHeight() if widget.minimumHeight() else max(80, widget.sizeHint().height())
            if widget is self.dialog.collections:
                height = 80
            return {
                **common, "type": "textarea", "value": widget.toPlainText(),
                "placeholder": widget.placeholderText(), "height": height,
                "label": widget.accessibleName() or fallback_label,
            }
        if isinstance(widget, QSpinBox):
            return {
                **common, "type": "number", "value": widget.value(), "minimum": widget.minimum(),
                "maximum": widget.maximum(), "suffix": widget.suffix(), "label": widget.accessibleName() or fallback_label,
            }
        if isinstance(widget, QAbstractButton):
            menu = widget.menu()
            if menu is not None:
                options = []
                for index, action in enumerate(menu.actions()):
                    if not action.isSeparator():
                        options.append({"index": index, "label": action.text().replace("\t", "  ")})
                return {**common, "type": "menu", "label": widget.text(), "options": options}
            return {**common, "type": "button", "label": widget.text(), "icon": widget.property("mediafloIcon") or ""}
        return common

    def _static(self, widget):
        if isinstance(widget, QLabel):
            pixmap = widget.pixmap()
            # QML sizes in logical pixels; a HiDPI pixmap's width() is in device pixels and would draw it too large.
            size = pixmap.deviceIndependentSize() if pixmap and not pixmap.isNull() else None
            return {"text": widget.text(), "image": self._image(widget),
                    "width": round(size.width()) if size else 0,
                    "height": round(size.height()) if size else 0,
                    "rich": widget.textFormat() == Qt.TextFormat.RichText,
                    "role": widget.objectName()}
        if isinstance(widget, QTextEdit):
            return {"text": widget.toHtml(), "image": "", "width": 0, "height": 0,
                    "rich": True, "role": "richText"}
        return None

    def _static_items(self, content):
        if isinstance(content, (QLabel, QTextEdit)):
            candidates = [content]
        else:
            candidates = content.findChildren(QWidget)
        static = []
        for widget in candidates:
            if not isinstance(widget, (QLabel, QTextEdit)):
                continue
            ancestor = widget.parentWidget()
            inside_control = False
            while ancestor is not None and ancestor is not content:
                if isinstance(ancestor, (QAbstractButton, QComboBox, QLineEdit, QPlainTextEdit, QSpinBox)):
                    inside_control = True
                    break
                ancestor = ancestor.parentWidget()
            if inside_control or getattr(widget, "box", None) is not None:
                continue
            value = self._static(widget)
            if value and (value["text"] or value["image"]):
                static.append(value)
        return static

    def _card(self, card):
        grid = card.grid
        heading = ""
        description = ""
        for index in range(grid.count()):
            widget = grid.itemAt(index).widget()
            if isinstance(widget, QLabel) and widget.objectName() == "cardTitle":
                heading = widget.text()
            elif isinstance(widget, QLabel) and widget.objectName() == "hint" and not description:
                row, _, _, _ = grid.getItemPosition(index)
                if row == 1 or not heading:
                    description = widget.text()

        rows = []
        for row_index in range(grid.rowCount()):
            left_item = grid.itemAtPosition(row_index, 0)
            right_item = grid.itemAtPosition(row_index, 1)
            left = left_item.widget() if left_item else None
            right = right_item.widget() if right_item else None
            if left is None and right is None:
                continue
            if left is right:
                content, label_widget = left, None
            else:
                content, label_widget = right, left
            if isinstance(content, QLabel) and content.objectName() in ("cardTitle", "hint"):
                if content.objectName() == "hint":
                    for target in reversed(rows):
                        if target.get("controls") or target.get("static") or target.get("gridRows"):
                            target["note"] = content.text()
                            target["noteLink"] = settings_link_html(content.text())
                            break
                continue
            if content is None:
                continue

            label = label_widget.text() if isinstance(label_widget, QLabel) else ""
            if isinstance(label_widget, QLabel) and label_widget.pixmap() and not label_widget.pixmap().isNull():
                label_image = self._image(label_widget)
            else:
                label_image = ""
            content_layout = content.layout() if isinstance(content, QWidget) else None
            if isinstance(content_layout, QGridLayout):
                grid_rows = []
                legend_rows = []
                for content_row in range(content_layout.rowCount()):
                    cells = [
                        content_layout.itemAtPosition(content_row, column).widget()
                        for column in range(content_layout.columnCount())
                        if content_layout.itemAtPosition(content_row, column) is not None
                    ]
                    field = next((widget for widget in cells if isinstance(widget, QLineEdit)), None)
                    labels = [widget for widget in cells if isinstance(widget, QLabel)]
                    if field is None:
                        if len(cells) == len(labels) == 2:
                            icon, caption = labels
                            pixmap = icon.pixmap()
                            if pixmap and not pixmap.isNull() and caption.text():
                                legend_rows.append({"image": self._image(icon), "text": caption.text()})
                        continue
                    field_data = self._control(field)
                    name = next((widget.text() for widget in labels if widget.objectName() != "hint"), "")
                    suffix = next((widget.text() for widget in labels if widget.objectName() == "hint"), "")
                    toggle = next((widget for widget in cells if isinstance(widget, QCheckBox)), None)
                    grid_rows.append({"label": name, "suffix": suffix, "field": field_data,
                                      "toggle": self._control(toggle) if toggle is not None else None})
                if grid_rows:
                    rows.append({"label": label, "labelImage": label_image, "controls": [],
                                 "static": [], "gridRows": grid_rows,
                                 "staticFirst": False, "staticFlow": False,
                                 "staticHeader": False, "pair": False})
                    continue
                if legend_rows and len(legend_rows) == content_layout.rowCount():
                    rows.append({"label": label, "labelImage": label_image, "controls": [],
                                 "static": [], "gridRows": [], "legendRows": legend_rows,
                                 "staticFirst": False, "staticFlow": False,
                                 "staticHeader": False, "pair": False})
                    continue
            controls = self._control_widgets(content)
            static = self._static_items(content)
            entries = []
            if controls:
                for control in controls:
                    fallback = label if len(controls) == 1 else ""
                    entries.append(self._control(control, fallback))
                static_flow = (bool(static) and all(value["image"] and not value["text"] for value in static)
                               and isinstance(content.layout(), QHBoxLayout))
                static_header = (bool(static) and bool(controls) and bool(static[0]["image"])
                                 and isinstance(content.layout(), QHBoxLayout))
                static_first = any(value["image"] for value in static) and not (static_flow or static_header)
                show_row_label = ((len(entries) == 1 and entries[0]["type"] != "switch")
                                  or [entry["type"] for entry in entries] in (["select", "number"], ["text", "button"]))
                rows.append({"label": label if show_row_label else "",
                             "labelImage": label_image, "controls": entries, "static": static,
                             "gridRows": [],
                             "staticFirst": static_first, "staticFlow": static_flow,
                             "staticHeader": static_header, "pair": False})
            else:
                if static or label:
                    static_flow = (bool(static) and all(value["image"] and not value["text"] for value in static)
                                   and isinstance(content.layout(), QHBoxLayout))
                    pair = isinstance(label_widget, QLabel) and label_widget.objectName() == "keycap" and len(static) == 1
                    source_credit = bool(label_image and not label and len(static) == 1
                                         and static[0]["role"] == "sourceCredit")
                    rows.append({"label": label,
                                 "labelImage": label_image, "controls": [],
                                 "static": static,
                                 "gridRows": [],
                                 "staticFirst": any(value["image"] for value in static) and not static_flow,
                                 "sourceCredit": source_credit,
                                 "staticFlow": static_flow, "staticHeader": False, "pair": pair})
        return {"title": heading, "description": description, "descriptionLink": settings_link_html(description), "rows": rows}

    def sync(self, *_args):
        pages = []
        self.controls.clear()
        for index in range(self.dialog.tabs.count()):
            scroll = self.dialog.tabs.widget(index)
            body = scroll.widget() if isinstance(scroll, QScrollArea) else scroll
            layout = body.layout()
            title = self.dialog.tabs.tabText(index)
            description = ""
            cards = []
            for position in range(layout.count()):
                widget = layout.itemAt(position).widget()
                if isinstance(widget, QLabel) and widget.objectName() == "pageTitle":
                    title = widget.text()
                elif isinstance(widget, QLabel) and widget.objectName() == "hint" and not description:
                    description = widget.text()
                elif isinstance(widget, Card):
                    cards.append(self._card(widget))
            pages.append({"title": title, "description": description, "cards": cards, "group": self.dialog.page_groups[scroll]})
        self._state = {"pages": pages, "page": self.dialog.tabs.currentIndex(),
                       "search": tr("Search settings"), "results": tr("Search results"),
                       "clearSearch": tr("Clear search"), "noResults": tr("No settings found."), "save": tr("Save")}
        self.stateChanged.emit()

    def _sync_worker(self):
        if self.dialog.library_worker is None:
            self._worker_timer.stop()
        self.sync()

    @Slot(str)
    def openLink(self, link):
        """A link in help text: `settings:<key>` goes to that page here, and anything else opens in the browser."""
        key = settings_page(link)
        if key:
            self.dialog.show_page(key)
        else:
            QDesktopServices.openUrl(QUrl(link))

    @Slot(int)
    def selectPage(self, index):
        if 0 <= index < self.dialog.tabs.count():
            self.dialog.tabs.setCurrentIndex(index)

    @Slot(str, str)
    def setText(self, key, value):
        control = self.controls.get(key)
        if isinstance(control, QLineEdit):
            if control is self.dialog.movie_template or control is self.dialog.tv_template:
                self.dialog.template_target = control
            if control in self.dialog.art_name_boxes.values() and control.text() != value:
                with QSignalBlocker(control):
                    control.setText(value)
                self.dialog.art_name_edited()
                self.sync()
            else:
                control.setText(value)
        elif isinstance(control, QPlainTextEdit):
            if control.toPlainText() != value:
                control.setPlainText(value)
                control.moveCursor(QTextCursor.MoveOperation.End)

    @Slot(str, bool)
    def setChecked(self, key, value):
        control = self.controls.get(key)
        if isinstance(control, QCheckBox):
            control.setChecked(value)

    @Slot(str, int)
    def setIndex(self, key, index):
        control = self.controls.get(key)
        if isinstance(control, QComboBox):
            control.setCurrentIndex(index)
        elif isinstance(control, QSpinBox):
            control.setValue(index)

    @Slot(str)
    def click(self, key):
        control = self.controls.get(key)
        if isinstance(control, QAbstractButton):
            control.click()
        if control is self.dialog.reread_button and self.dialog.library_worker is not None:
            self._worker_timer.start()
        self.sync()

    @Slot(str, int)
    def triggerMenu(self, key, index):
        control = self.controls.get(key)
        if isinstance(control, QAbstractButton) and control.menu() is not None:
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
