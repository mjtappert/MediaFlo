import QtQuick

Item {
    id: root
    property string label: ""
    property bool checked: false
    property bool enabled: true
    signal toggled(bool checked)
    implicitWidth: box.width + 8 + text.implicitWidth
    implicitHeight: 24
    opacity: enabled ? 1 : 0.48
    Rectangle {
        id: box
        width: 18; height: 18; radius: 5
        anchors.verticalCenter: parent.verticalCenter
        color: root.checked ? theme.accent : theme.window
        border.width: root.checked ? 0 : 1
        border.color: theme.border
        Text { anchors.centerIn: parent; text: "✓"; color: theme.accentText; visible: root.checked; font.pixelSize: 12; font.weight: Font.Bold }
    }
    Text {
        id: text
        anchors { left: box.right; leftMargin: 8; verticalCenter: parent.verticalCenter }
        text: root.label
        color: theme.text
        font.pixelSize: 12
    }
    MouseArea {
        anchors.fill: parent
        enabled: root.enabled
        cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: root.toggled(!root.checked)
    }
}
