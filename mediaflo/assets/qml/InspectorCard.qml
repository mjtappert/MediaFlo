import QtQuick

Rectangle {
    id: root
    property string title: ""
    property string description: ""
    default property alias contentData: body.data
    implicitHeight: content.implicitHeight + 28
    radius: 14 * theme.corner
    color: theme.panel
    border.width: 1
    border.color: theme.border
    Column {
        id: content
        anchors { fill: parent; margins: 16 }
        spacing: 10
        Text {
            visible: root.title !== ""
            text: root.title
            color: theme.text
            font.pixelSize: 16
            font.weight: Font.DemiBold
        }
        Text {
            visible: root.description !== ""
            width: parent.width
            text: root.description
            color: theme.muted
            font.pixelSize: 12
            wrapMode: Text.WordWrap
        }
        Column {
            id: body
            width: parent.width
            spacing: 10
        }
    }
}
