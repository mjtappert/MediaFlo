import QtQuick
import QtQuick.Controls

ScrollBar {
    id: root
    implicitWidth: 14
    implicitHeight: 14
    padding: 2
    policy: ScrollBar.AsNeeded
    visible: size < 1
    interactive: true
    hoverEnabled: true
    minimumSize: availableHeight > 0 ? Math.min(1, 36 / availableHeight) : 0

    background: Rectangle {
        radius: width / 2
        color: theme.border
    }
    contentItem: Rectangle {
        radius: width / 2
        color: root.pressed || root.hovered ? theme.text : theme.muted
    }
}
