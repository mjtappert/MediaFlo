import QtQuick
import QtQuick.Layouts

Item {
    id: root
    property string label: ""
    property bool checked: false
    signal toggled(bool checked)
    implicitHeight: Math.max(track.height, description.implicitHeight)
    implicitWidth: row.implicitWidth
    opacity: enabled ? 1 : 0.48

    RowLayout {
        id: row
        anchors.fill: parent
        spacing: 9

        Rectangle {
            id: track
            Layout.preferredWidth: 38
            Layout.preferredHeight: 22
            radius: theme.corner > 0 ? 11 : 2
            color: root.checked ? theme.accent : theme.border
            Behavior on color { ColorAnimation { duration: 140 } }
            Rectangle {
                width: 18
                height: 18
                radius: theme.corner > 0 ? 9 : 2
                y: 2
                x: root.checked ? track.width - width - 2 : 2
                color: "#ffffff"
                Behavior on x { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
            }
        }
        Text {
            id: description
            Layout.fillWidth: true
            text: root.label
            color: theme.text
            font.pixelSize: 12
            wrapMode: Text.WordWrap
        }
    }

    MouseArea {
        anchors.fill: parent
        enabled: root.enabled
        cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: root.toggled(!root.checked)
    }
}
