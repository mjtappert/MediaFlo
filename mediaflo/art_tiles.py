"""The tiles of the Artwork tab's Artwork for media servers: one for each kind of image, with a preview of the one that
will be saved, a switch to save that kind or not, and a click on the preview to pick another; and the window that asks
before a picked image replaces one already there."""

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QCheckBox, QDialog, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QMenu, QPushButton, QToolButton,
                               QVBoxLayout)

from .cards import dialog_shell, hint
from .i18n import tr

PREVIEW = QSize(156, 88)


class ArtTile(QFrame):
    browse = Signal(str)
    adjust = Signal(str)
    choose_file = Signal(str)
    use_best = Signal(str)
    toggled = Signal(str, bool)

    def __init__(self, key, crops=False, parent=None):
        """With `crops`, the image is cut from another, so clicking it opens the crop editor."""
        super().__init__(parent)
        self.key = key
        self.setObjectName("artTile")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.preview = QToolButton()
        self.preview.setObjectName("artworkPreview")
        self.preview.setFixedSize(PREVIEW.width() + 8, PREVIEW.height() + 8)
        self.preview.setIconSize(PREVIEW)
        self.preview.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.preview.setCursor(Qt.CursorShape.PointingHandCursor)
        if crops:
            self.preview.setToolTip(tr("Click to choose which square of the poster is kept."))
            self.preview.clicked.connect(lambda: self.adjust.emit(self.key))
        else:
            self.preview.setToolTip(tr("Click to choose a different image from the matched source."))
            self.preview.clicked.connect(lambda: self.browse.emit(self.key))
        self.empty = QLabel(self.preview)
        self.empty.setObjectName("hint")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setGeometry(4, 4, PREVIEW.width(), PREVIEW.height())
        self.empty.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.fade = QGraphicsOpacityEffect(self.preview)
        self.preview.setGraphicsEffect(self.fade)
        layout.addWidget(self.preview)
        heading = QHBoxLayout()
        heading.setSpacing(4)
        self.name = QLabel()
        self.name.setStyleSheet("font-weight: 600;")
        heading.addWidget(self.name, 1)
        more = QToolButton()
        more.setObjectName("icon")
        more.setAutoRaise(True)
        more.setFixedSize(22, 22)
        more.setText("▾")
        more.setToolTip(tr("More ways to choose this image"))
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(more)
        self.menu = menu
        if crops:
            menu.addAction(tr("Adjust the square…"), lambda: self.adjust.emit(self.key))
        menu.addAction(tr("Choose from the matched source…"), lambda: self.browse.emit(self.key))
        menu.addAction(tr("Choose file…"), lambda: self.choose_file.emit(self.key))
        menu.addAction(tr("Use the best one"), lambda: self.use_best.emit(self.key))
        more.setMenu(menu)
        heading.addWidget(more)
        layout.addLayout(heading)
        self.caption = hint("")
        self.status = hint("")
        layout.addWidget(self.caption)
        layout.addWidget(self.status)
        self.switch = QCheckBox(tr("Save"))
        self.switch.toggled.connect(lambda on: self.toggled.emit(self.key, on))
        layout.addWidget(self.switch)
        layout.addStretch()
        self.setFixedWidth(PREVIEW.width() + 8)

    def show_state(self, name, caption, status, on, image=None, placeholder=""):
        """Show the kind's name, where it goes, what will be saved, whether it is saved at all, and the picture."""
        self.name.setText(name)
        self.caption.setText(caption)
        self.status.setText(status)
        self.switch.blockSignals(True)
        self.switch.setChecked(on)
        self.switch.blockSignals(False)
        pixmap = QPixmap()
        if image and pixmap.loadFromData(image):
            self.preview.setIcon(QIcon(pixmap.scaled(PREVIEW, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)))
            self.empty.setText("")
        else:
            self.preview.setIcon(QIcon())
            self.empty.setText(placeholder)
        # A kind that is not saved is shown faded, so the ones that are stand out.
        self.fade.setOpacity(1.0 if on else 0.35)


def image_facts(data):
    """A picture's size in pixels and in bytes, as "1920 × 1080 · 412 KB"."""
    pixmap = QPixmap()
    size = f"{len(data) / 1024:,.0f} KB" if len(data) < 1024 * 1024 else f"{len(data) / 1024 / 1024:,.1f} MB"
    return f"{pixmap.width()} × {pixmap.height()} · {size}" if pixmap.loadFromData(data) else size


class ReplaceArtworkDialog(QDialog):
    """Ask before an image chosen in the Artwork tab replaces one already beside the videos, showing both. Accepted
    means replace it."""

    def __init__(self, existing, chosen, name, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Replace {v0}?").format(v0=name))
        layout, bar = dialog_shell(self, tr("Replace {v0}?").format(v0=name),
                                   tr("There is already a {v0} beside your videos. It is kept unless you replace it; Undo puts it back if you change your mind.").format(v0=name))
        pictures = QHBoxLayout()
        pictures.setSpacing(18)
        for title, data in ((tr("On disk now"), existing), (tr("Your choice"), chosen)):
            column = QVBoxLayout()
            heading = QLabel(title)
            heading.setStyleSheet("font-weight: 600;")
            picture = QLabel()
            picture.setObjectName("artworkPreview")
            picture.setFixedSize(280, 280)
            picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pixmap = QPixmap()
            if pixmap.loadFromData(data):
                picture.setPixmap(pixmap.scaled(QSize(268, 268), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            else:
                picture.setText(tr("Cannot be shown"))
            column.addWidget(heading)
            column.addWidget(picture)
            column.addWidget(hint(image_facts(data)))
            pictures.addLayout(column)
        layout.addLayout(pictures)
        keep = QPushButton(tr("Keep the existing one"))
        keep.setDefault(True)
        keep.clicked.connect(self.reject)
        replace = QPushButton(tr("Replace it"))
        replace.clicked.connect(self.accept)
        bar.addStretch()
        bar.addWidget(keep)
        bar.addWidget(replace)
