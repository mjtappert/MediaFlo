import QtQuick

// A list on a sunken panel, as the main window's lists are drawn.
Rectangle {
    color: theme.sunken
    radius: 12 * theme.corner
    border.color: theme.border
    clip: true
}
