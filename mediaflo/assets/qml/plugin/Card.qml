import QtQuick
import QtQuick.Layouts

// A panel with a title, an optional description, and the controls inside it, as Settings cards are drawn.
Rectangle {
    id: card
    property string title: ""
    property string description: ""
    default property alias content: body.data
    Layout.fillWidth: true
    implicitWidth: cardContent.implicitWidth + 30
    implicitHeight: cardContent.implicitHeight + 30
    radius: 14 * theme.corner
    color: theme.panel
    border.color: theme.border
    ColumnLayout {
        id: cardContent
        anchors { left: parent.left; right: parent.right; top: parent.top; margins: 15 }
        spacing: 11
        Text {
            Layout.fillWidth: true
            visible: card.title !== ""
            text: card.title
            color: theme.text
            font.pixelSize: 15
            font.weight: Font.DemiBold
            textFormat: Text.PlainText
            Accessible.role: Accessible.Heading
            Accessible.name: text
        }
        Text {
            Layout.fillWidth: true
            visible: card.description !== ""
            text: card.description
            color: theme.muted
            font.pixelSize: 12
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
        }
        ColumnLayout {
            id: body
            Layout.fillWidth: true
            spacing: 12
        }
    }
}
