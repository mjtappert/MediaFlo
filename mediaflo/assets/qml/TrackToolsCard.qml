import QtQuick
import QtQuick.Layouts

// A card with a title and description whose contents fill the rest of its height, for the track dialogs' lists.
Rectangle {
    id: root
    property string title: ""
    property string description: ""
    default property alias contentData: body.data
    radius: 14 * theme.corner
    color: theme.panel
    border.width: 1
    border.color: theme.border
    ColumnLayout {
        anchors { fill: parent; margins: 16 }
        spacing: 10
        Text {
            Layout.fillWidth: true
            visible: root.title !== ""
            text: root.title
            textFormat: Text.PlainText
            color: theme.text
            font.pixelSize: 16
            font.weight: Font.DemiBold
            elide: Text.ElideRight
        }
        Text {
            Layout.fillWidth: true
            visible: root.description !== ""
            text: root.description
            textFormat: Text.PlainText
            color: theme.muted
            font.pixelSize: 12
            wrapMode: Text.WordWrap
        }
        Item {
            id: body
            Layout.fillWidth: true
            Layout.fillHeight: true
        }
    }
}
