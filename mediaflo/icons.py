"""Small line icons for buttons, drawn for MediaFlo on a 16 × 16 grid in the colour of the text beside them.

Widget buttons get them with set_icon(); QML gets the same drawings as `icons` and shows them with ButtonIcon.qml."""

import math
import weakref

from PySide6.QtCore import QByteArray, QObject, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication


def _gear():
    """A cog with eight teeth around a hollow centre."""
    points = []
    for tooth in range(8):
        middle = tooth * math.pi / 4
        for angle, radius in ((middle - 0.42, 4.6), (middle - 0.2, 6.4), (middle + 0.2, 6.4), (middle + 0.42, 4.6)):
            points.append(f"{8 + radius * math.cos(angle):.2f} {8 + radius * math.sin(angle):.2f}")
    return f'<path d="M{"L".join(points)}Z"/><circle cx="8" cy="8" r="2"/>'


DRAWINGS = {
    "add": '<path d="M8 3v10M3 8h10"/>',
    "apps": '<rect x="2.5" y="2.5" width="4.5" height="4.5" rx="1"/><rect x="9" y="2.5" width="4.5" height="4.5" rx="1"/>'
            '<rect x="2.5" y="9" width="4.5" height="4.5" rx="1"/><rect x="9" y="9" width="4.5" height="4.5" rx="1"/>',
    "audio": '<path d="M2.75 6.25h2l3.25-2.75v9l-3.25-2.75h-2z"/><path d="M10.5 6.25a2.5 2.5 0 0 1 0 3.5"/>'
             '<path d="M12.25 4.5a5 5 0 0 1 0 7"/>',
    "bolt": '<path d="M9 1.75L3.75 9h4l-1 5.25L12.25 7h-4z"/>',
    "camera": '<rect x="2" y="4.75" width="12" height="8.5" rx="1.5"/><path d="M5.5 4.75l1-1.75h3l1 1.75"/>'
              '<circle cx="8" cy="9" r="2.25"/>',
    "check": '<path d="M3 8.5l3 3 7-7"/>',
    # A trash can with lines down it, for emptying a whole list rather than removing some of it.
    "clear": '<path d="M1.5 4.5h9M4.75 4.5V3h2.5v1.5"/><path d="M2.6 4.5l.6 8.6a1 1 0 0 0 1 .9h3.6a1 1 0 0 0 1-.9l.6-8.6"/>'
             '<path d="M12.75 6.5h2.5M11.75 9.25h2.5M10.75 12h2.5"/>',
    "collapse": '<path d="M2.5 6H6V2.5M10 2.5V6h3.5M13.5 10H10v3.5M6 13.5V10H2.5"/>',
    "down": '<path d="M8 3v10M4 9l4 4 4-4"/>',
    "edit": '<path d="M10.5 2.75l2.75 2.75-7.25 7.25-3.25.5.5-3.25z"/><path d="M9 4.25l2.75 2.75"/>',
    "expand": '<path d="M6 2.5H2.5V6M13.5 6V2.5H10M10 13.5h3.5V10M2.5 10v3.5H6"/>',
    "export": '<path d="M2.75 10v2.25a1 1 0 0 0 1 1h8.5a1 1 0 0 0 1-1V10"/><path d="M8 10V2.75M5 5.75l3-3 3 3"/>',
    "power": '<path d="M8 2.5v5"/><path d="M4.75 4.5a4.75 4.75 0 1 0 6.5 0"/>',
    "file": '<path d="M4 2.25h4.75l3.25 3.25v8.25H4z"/><path d="M8.75 2.25v3.25H12"/>',
    "server": '<rect x="2.5" y="2.75" width="11" height="4.5" rx="1"/><rect x="2.5" y="8.75" width="11" height="4.5" rx="1"/>'
              '<path d="M5 5h.01M5 11h.01M8.5 5h2.5M8.5 11h2.5"/>',
    # A pushpin, for giving a plugin its own header button.
    "pin": '<path d="M6 2.25h4M7 2.25v3.5L4.75 8.5h6.5L9 5.75v-3.5M8 8.5v5.25"/>',
    # A disc going into a drive, for a disc drive in AutomationFlo.
    "disc": '<path d="M3.75 9a4.25 4.25 0 0 1 8.5 0M6.75 9a1.25 1.25 0 0 1 2.5 0"/>'
            '<rect x="1.75" y="9" width="12.5" height="4.5" rx="1"/><path d="M4 11.25h4.5M11.5 11.25h.01"/>',
    # A screen with waves coming off its corner: another computer, reached over the network.
    # Three tiles joined by arrows, for AutomationFlo and the Flow menu.
    "flow": '<rect x="1.5" y="6" width="4" height="4" rx="1"/><rect x="10.5" y="2" width="4" height="4" rx="1"/><rect x="10.5" y="10" width="4" height="4" rx="1"/><path d="M5.5 8h2c1 0 1.5-.5 1.5-1.5V5c0-.6.4-1 1-1M7.5 8h1c.3 0 .5.2.5.5v2.5c0 .6.4 1 1 1"/>',
    "remote": '<rect x="2.25" y="5.25" width="8.5" height="6" rx="1"/><path d="M4.5 13.75h4"/>'
              '<path d="M10.5 2.25a3.25 3.25 0 0 1 3.25 3.25M10.5 4.25a1.25 1.25 0 0 1 1.25 1.25"/>',
    "folder": '<path d="M2.25 4.25a1 1 0 0 1 1-1h2.75l1.5 1.5h5.25a1 1 0 0 1 1 1v6.5a1 1 0 0 1-1 1h-9.5a1 1 0 0 1-1-1z"/>',
    "history": '<path d="M2.75 8a5.25 5.25 0 1 0 1.55-3.7"/><path d="M2.5 2.75v2.5h2.5"/><path d="M8 5.25V8l2 1.5"/>',
    "image": '<rect x="2.25" y="3" width="11.5" height="10" rx="1.5"/><circle cx="5.75" cy="6.5" r="1.25"/>'
             '<path d="M2.5 12l3.75-3.75 2.75 2.75 1.5-1.5 3 3"/>',
    "import": '<path d="M2.75 10v2.25a1 1 0 0 0 1 1h8.5a1 1 0 0 0 1-1V10"/><path d="M8 2.75V10M5 7l3 3 3-3"/>',
    "info": '<circle cx="8" cy="8" r="5.75"/><path d="M8 7.5v3.5M8 5.1v.05"/>',
    "pause": '<path d="M6 3.5v9M10 3.5v9"/>',
    "play": '<path d="M5 3.25v9.5l7.5-4.75z"/>',
    "question": '<path d="M5.2 5.5a2.85 2.85 0 1 1 4.7 2.15c-1 .82-1.9 1.15-1.9 2.6"/>'
                '<path d="M8 12.5v.05"/>',
    "remove": '<path d="M4.5 4.5l7 7M11.5 4.5l-7 7"/>',
    "rename": '<rect x="1.75" y="5" width="9.5" height="6" rx="1"/><path d="M13.75 3v10M12.5 3h2.5M12.5 13h2.5"/>',
    "search": '<circle cx="7" cy="7" r="4.25"/><path d="M10.25 10.25l3.25 3.25"/>',
    # Two thirds of a circle with an arrowhead, for asking again.
    "refresh": '<path d="M13 8a5 5 0 1 1-1.46-3.54"/><path d="M11.54 1.5v2.96H8.58"/>',
    "settings": _gear(),
    "sort": '<path d="M5 13V3M2.75 5.25L5 3l2.25 2.25"/><path d="M11 3v10M8.75 10.75L11 13l2.25-2.25"/>',
    "stop": '<rect x="4" y="4" width="8" height="8" rx="1"/>',
    "tag": '<path d="M2.25 3.25v4.25l6.5 6.5 5.25-5.25-6.5-6.5H3.25a1 1 0 0 0-1 1z"/><circle cx="5.25" cy="5.25" r=".9"/>',
    "trash": '<path d="M3 4.5h10M6.5 4.5V3h3v1.5"/><path d="M4.25 4.5l.65 8.6a1 1 0 0 0 1 .9h4.2a1 1 0 0 0 1-.9l.65-8.6"/>',
    "tv": '<rect x="2" y="4.75" width="12" height="8.5" rx="1.25"/><path d="M5.75 2l2.25 2.5L10.25 2"/>',
    "undo": '<path d="M5.5 2.75L2.75 5.5l2.75 2.75"/><path d="M2.75 5.5h6.5a3.75 3.75 0 0 1 0 7.5H6.5"/>',
    "unlink": '<g transform="rotate(-45 8 8)"><path d="M6.25 5.5H4a2.5 2.5 0 0 0 0 5h2.25M9.75 5.5H12a2.5 2.5 0 0 1 0 5H9.75"/>'
              '<path d="M8 2.5v1.5M8 12v1.5"/></g>',
    "up": '<path d="M8 13V3M4 7l4-4 4 4"/>',
    "video": '<rect x="1.75" y="3" width="12.5" height="10" rx="1.5"/><path d="M6.5 5.5v5L10.5 8z"/>',
    "wand": '<path d="M2.75 13.25l7.5-7.5"/><path d="M11.75 2v3M10.25 3.5h3M13.5 7.25v2M12.5 8.25h2M6 2.5v2M5 3.5h2"/>',
    "warning": '<path d="M7.1 2.5a1 1 0 0 1 1.8 0l5.5 10a1 1 0 0 1-.9 1.5h-11a1 1 0 0 1-.9-1.5z"/>'
               '<path d="M8 5.5v3.25M8 11v.05"/>',
}

# The drawings as whole SVG documents, with COLOR standing for the colour to draw in.
ICONS = {name: ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" fill="none" stroke="COLOR" '
                f'stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">{drawing}</svg>')
         for name, drawing in DRAWINGS.items()}


def svg(name, color):
    return ICONS[name].replace("COLOR", color.name() if hasattr(color, "name") else str(color))


# Widget buttons leave almost no room between an icon and its text, so their icons carry this much space after them.
GAP = 4


def pixmap(name, color, size=16, scale=1.0, gap=0):
    image = QPixmap(round((size + gap) * scale), round(size * scale))
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(QByteArray(svg(name, color).encode())).render(painter, QRectF(0, 0, image.height(), image.height()))
    painter.end()
    image.setDevicePixelRatio(scale)
    return image


def icon(name, color, disabled=None, gap=0):
    """`name` drawn in `color`, sharp at 1×, 2×, and 3×, and in `disabled` when its button is off."""
    result = QIcon()
    for scale in (1, 2, 3):
        result.addPixmap(pixmap(name, color, scale=scale, gap=gap), QIcon.Mode.Normal)
        if disabled is not None:
            result.addPixmap(pixmap(name, disabled, scale=scale, gap=gap), QIcon.Mode.Disabled)
    return result


class _Tint(QObject):
    """Redraws the buttons' icons when the theme changes, in the colour the style sheet gives that kind of button. It
    listens for the application's palette signal; a filter on each button would send all of that button's events, hovers
    and paints included, through Python."""

    def __init__(self, app):
        super().__init__(app)
        app.paletteChanged.connect(self.retint)

    def retint(self, _palette=None):
        for button in list(_buttons):
            try:
                _apply(button)
            except RuntimeError:
                _buttons.discard(button)


_tint = None
_buttons = weakref.WeakSet()


def _apply(button):
    from .quick import theme_colors
    colors = theme_colors()
    role = button.objectName()
    color = colors["accentText"] if role == "primary" else colors["accent"] if role == "emphasis" else colors["text"]
    drawn = f'{button.property("mediafloIcon")} {color.name()} {colors["muted"].name()}'
    # A button with only an icon keeps it centred, with no space after it for text.
    gap = GAP if button.text() else 0
    drawn = f"{drawn} {gap}"
    if button.property("mediafloIconDrawn") == drawn:
        return
    button.setProperty("mediafloIconDrawn", drawn)
    button.setIcon(icon(button.property("mediafloIcon"), color, colors["muted"], gap))
    button.setIconSize(QSize(16 + gap, 16))


def set_icon(button, name):
    """Give a QPushButton the icon `name`, kept in step with the theme."""
    global _tint
    if _tint is None:
        _tint = _Tint(QApplication.instance())
    button.setProperty("mediafloIcon", name)
    if button not in _buttons:
        _buttons.add(button)
    _apply(button)
    return button
