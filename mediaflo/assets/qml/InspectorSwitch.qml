import QtQuick

Item {
    id: root
    property string label: ""
    property bool checked: false
    signal toggled(bool checked)
    implicitWidth: track.width + row.spacing + labelText.implicitWidth
    // A layout narrower than the label wraps it beneath the track's line.
    implicitHeight: Math.max(26, labelText.height)
    opacity: enabled ? 1 : 0.48
    Row {
        id: row
        anchors.verticalCenter: parent.verticalCenter
        spacing: 8
        Rectangle {
            id: track
            width: 38; height: 22; radius: theme.corner > 0 ? 11 : 2
            anchors.verticalCenter: parent.verticalCenter
            color: root.checked ? theme.accent : theme.border
            Behavior on color { ColorAnimation { duration: 140 } }
            Rectangle {
                width: 18; height: 18; radius: theme.corner > 0 ? 9 : 2
                y: 2
                x: root.checked ? track.width - width - 2 : 2
                color: "#ffffff"
                Behavior on x { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
            }
        }
        Text {
            id: labelText
            width: Math.max(0, root.width - track.width - row.spacing)
            text: root.label
            color: theme.text
            font.pixelSize: 12
            wrapMode: Text.Wrap
            anchors.verticalCenter: parent.verticalCenter
        }
    }
    MouseArea {
        anchors.fill: parent
        enabled: root.enabled
        cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: root.toggled(!root.checked)
    }
}
