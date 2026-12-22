"""The metadata sources' own logos, shown where MediaFlo shows their data, as their terms ask.

TMDB and TheTVDB publish logos for this, and TVmaze's brand guidelines let its logo be used anywhere. Logos are drawn
small, never taller than the text beside them, so they stay less prominent than MediaFlo's own logo, as TMDB's terms
require. TheTVDB's logo has a version for light and one for dark backgrounds, picked to match the theme, and is drawn
again when the theme changes. See assets/sources/README.md for where each logo comes from.
"""

from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QImage, QPainter, QPalette, QPixmap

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
