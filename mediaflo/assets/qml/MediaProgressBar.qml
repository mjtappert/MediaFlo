import QtQuick
import QtQuick.Controls

ProgressBar {
    id: bar
    padding: 0
    background: Rectangle {
        implicitHeight: 6
        radius: height / 2 * theme.corner
        color: Qt.rgba(theme.muted.r, theme.muted.g, theme.muted.b, 0.25)
    }

    contentItem: Item {
        implicitHeight: 6

        Rectangle {
            id: fill
            property real sweep: 0
            height: parent.height
            radius: height / 2 * theme.corner
            color: theme.accent
            width: parent.width * (bar.indeterminate ? 0.3 : bar.position)
            x: bar.indeterminate ? parent.width * 0.7 * sweep : bar.mirrored ? parent.width - width : 0
            Behavior on width { enabled: !bar.indeterminate; NumberAnimation { duration: 180 } }
            SequentialAnimation on sweep {
                running: bar.indeterminate && bar.visible
                loops: Animation.Infinite
                NumberAnimation { from: 0; to: 1; duration: 900; easing.type: Easing.InOutQuad }
                NumberAnimation { from: 1; to: 0; duration: 900; easing.type: Easing.InOutQuad }
            }
        }
    }
}
