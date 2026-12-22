"""The tiles of the Artwork tab's Artwork for media servers: one for each kind of image, with a preview of the one that
will be saved, a switch to save that kind or not, and a click on the preview to pick another; and the window that asks
before a picked image replaces one already there."""

from PySide6.QtGui import QImage, QPixmap

from .i18n import tr
from .quick import QuickDialog, RowModel


def image_facts(data):
    """A picture's size in pixels and in bytes, as "1920 × 1080 · 412 KB"."""
    pixmap = QPixmap()
    size = f"{len(data) / 1024:,.0f} KB" if len(data) < 1024 * 1024 else f"{len(data) / 1024 / 1024:,.1f} MB"
    return f"{pixmap.width()} × {pixmap.height()} · {size}" if pixmap.loadFromData(data) else size


class ReplaceArtworkDialog(QuickDialog):
    """Ask before an image chosen in the Artwork tab replaces one already beside the videos, showing both. Accepted
    means replace it."""

    def __init__(self, existing, chosen, name, parent=None):
        super().__init__(tr("Replace {v0}?").format(v0=name), parent, size=(660, 520), minimum=(600, 480))
        words = {"title": tr("Replace {v0}?").format(v0=name),
                 "summary": tr("There is already a {v0} beside your videos. It is kept unless you replace it; Undo puts it back if you change your mind.").format(v0=name),
                 "keep": tr("Keep the existing one"), "replace": tr("Replace it"), "unreadable": tr("Cannot be shown")}
        self.pictures = RowModel(("key", "title", "source", "facts"), self)
        self.show_qml("ReplaceArtwork", words, pictures=self.pictures)
        rows = []
        for key, title, data in (("existing", tr("On disk now"), existing), ("chosen", tr("Your choice"), chosen)):
            image = QImage.fromData(data)
            rows.append({"key": key, "title": title, "source": self.view.images.put(key, image) if not image.isNull() else "", "facts": image_facts(data)})
        self.pictures.set_rows(rows)
