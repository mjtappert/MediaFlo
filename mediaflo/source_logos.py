"""The metadata sources' own logos, shown where MediaFlo shows their data, as their terms ask.

TMDB and TheTVDB publish logos for this, and TVmaze's brand guidelines let its logo be used anywhere. Logos are drawn
small, never taller than the text beside them, so they stay less prominent than MediaFlo's own logo, as TMDB's terms
require. TheTVDB's logo has a version for light and one for dark backgrounds, picked to match the theme, and is drawn
again when the theme changes. See assets/sources/README.md for where each logo comes from.
"""

from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QIcon, QImage, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import QLabel

from .core import SOURCE_NAMES
from .i18n import tr
from .theme import luminance

FOLDER = Path(__file__).with_name("assets") / "sources"
# (logo on a light background, logo on a dark background). TMDB's and TVmaze's one logo reads on both.
LOGOS = {"tmdb": ("tmdb.svg", "tmdb.svg"), "tvdb": ("thetvdb-light.png", "thetvdb-dark.png"), "tvmaze": ("tvmaze.png", "tvmaze.png")}
SITES = {"tmdb": "https://www.themoviedb.org", "tvdb": "https://thetvdb.com", "tvmaze": "https://www.tvmaze.com"}


def title_url(source, kind, identifier):
    """The page for a movie or show on its source's website, or "" without an ID."""
    if identifier in (None, ""):
        return ""
    if source == "tmdb":
        return f"https://www.themoviedb.org/{'tv' if kind == 'tv' else 'movie'}/{identifier}"
    if source == "tvdb":
        return f"https://thetvdb.com/dereferrer/{'series' if kind == 'tv' else 'movie'}/{identifier}"
    if source == "tvmaze":
        return f"https://www.tvmaze.com/shows/{identifier}"
    return ""


def dark_background(palette):
    return luminance(palette.color(QPalette.ColorRole.Window)) < 0.18


def logo_pixmap(source, height, dark=False, ratio=1.0):
    """The source's logo `height` pixels tall, sharp on a screen with `ratio` device pixels per pixel, or None for a
    source with no logo to use."""
    if source not in LOGOS:
        return None
    path = FOLDER / LOGOS[source][1 if dark else 0]
    if path.suffix == ".svg":
        from PySide6.QtSvg import QSvgRenderer

        renderer = QSvgRenderer(str(path))
        size = renderer.defaultSize()
        image = QImage(round(size.width() * height / size.height() * ratio), round(height * ratio), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        renderer.render(painter, QRectF(0, 0, image.width(), image.height()))
        painter.end()
    else:
        image = QImage(str(path)).scaledToHeight(round(height * ratio), Qt.TransformationMode.SmoothTransformation)
    pixmap = QPixmap.fromImage(image)
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def logo_icon(source, height, palette):
    """The logo as an icon for a menu or list, or an empty icon for a source with none."""
    pixmap = logo_pixmap(source, height, dark_background(palette), 2.0)
    return QIcon(pixmap) if pixmap else QIcon()


def logo_size(source, height):
    """How much room the logo takes at `height`, for setting an icon size."""
    pixmap = logo_pixmap(source, height)
    return QSize(round(pixmap.width()), height) if pixmap else QSize(0, height)


class SourceLogo(QLabel):
    """A source's logo, or its name for a source without one, linking to `url` or else to the source's website."""

    def __init__(self, source="", height=16, url="", parent=None):
        super().__init__(parent)
        self.logo_height = height
        self.source, self.url = "", ""
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.set_source(source, url)

    def set_source(self, source, url=""):
        self.source, self.url = source, url or SITES.get(source, "")
        # Showing a logo that is not in a window yet would open it as a window of its own for a moment, which flickers
        # on Windows; one placed in a window later shows with it.
        if not source:
            self.hide()
        elif not self.isWindow():
            self.show()
        self.draw()

    def draw(self):
        name = SOURCE_NAMES.get(self.source, self.source)
        # The window's background, since the cards and pages a logo sits on are often transparent.
        pixmap = logo_pixmap(self.source, self.logo_height, dark_background(self.window().palette()), self.devicePixelRatioF())
        if pixmap is not None:
            self.setPixmap(pixmap)
        else:
            self.setText(f"<a href='{self.url}'>{name}</a>" if self.url else name)
        self.setAccessibleName(name)
        self.setToolTip(tr("Open on {v0}").format(v0=name) + (f"\n{self.url}" if self.url else ""))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.url:
            QDesktopServices.openUrl(QUrl(self.url))
            return
        super().mousePressEvent(event)

    def showEvent(self, event):
        # Drawn again once it is in its window, whose background picks TheTVDB's version.
        self.draw()
        super().showEvent(event)

    def changeEvent(self, event):
        super().changeEvent(event)
        # TheTVDB's logo has a version for each background, so a new theme, or a screen with other pixels, redraws it.
        if event.type() in (event.Type.PaletteChange, event.Type.StyleChange, event.Type.DevicePixelRatioChange, event.Type.ParentChange):
            self.draw()
