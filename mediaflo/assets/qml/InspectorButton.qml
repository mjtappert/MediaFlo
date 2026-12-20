import QtQuick

Rectangle {
    id: root
    property string label: ""
    property bool enabled: true
    property bool primary: false
    signal clicked()
    implicitWidth: Math.max(72, text.implicitWidth + 26)
    implicitHeight: 34
    radius: 8
    color: !enabled ? theme.panel : primary ? theme.accent : (mouse.containsMouse ? theme.raised : "transparent")
    border.width: primary ? 0 : 1
    border.color: theme.border
    opacity: enabled ? 1 : 0.48
    Text {
        id: text
        anchors.centerIn: parent
        text: root.label
        color: root.primary ? theme.accentText : theme.text
        font.pixelSize: 13
        font.weight: Font.DemiBold
        elide: Text.ElideRight
    }
    MouseArea {
        id: mouse
        anchors.fill: parent
        enabled: root.enabled
        hoverEnabled: true
        cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: root.clicked()
    }
}
