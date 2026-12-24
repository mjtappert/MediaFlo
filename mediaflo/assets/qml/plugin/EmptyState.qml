import QtQuick
import QtQuick.Layouts
import ".."

// What a list or pane shows with nothing in it yet: an icon, a title, a one-line hint, and any buttons placed inside.
// `busy` shows a moving bar instead of the icon while the contents load.
Item {
    id: empty
    property string iconName: ""
    property string title: ""
    property string hint: ""
    property bool busy: false
    default property alias actions: actionRow.data
    implicitWidth: column.implicitWidth
    implicitHeight: column.implicitHeight + 32
    Accessible.role: Accessible.StaticText
    Accessible.name: [title, hint].filter(Boolean).join(". ")

    ColumnLayout {
        id: column
        anchors.centerIn: parent
        width: Math.min(parent.width - 32, 360)
        spacing: 8
        Glyph {
            Layout.alignment: Qt.AlignHCenter
            visible: !empty.busy && drawing !== ""
            iconName: empty.iconName
            ink: theme.muted
            width: 28
            height: 28
        }
        MediaProgressBar {
            Layout.alignment: Qt.AlignHCenter
            Layout.preferredWidth: 140
            visible: empty.busy
            indeterminate: true
            Accessible.name: empty.title
        }
        Text {
            Layout.fillWidth: true
            visible: empty.title !== ""
            text: empty.title
            horizontalAlignment: Text.AlignHCenter
            color: theme.text
            font.pixelSize: 14
            font.weight: Font.DemiBold
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
        }
        Text {
            Layout.fillWidth: true
            visible: empty.hint !== ""
            text: empty.hint
            horizontalAlignment: Text.AlignHCenter
            color: theme.muted
            font.pixelSize: 12
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
        }
        RowLayout {
            id: actionRow
            Layout.alignment: Qt.AlignHCenter
            Layout.topMargin: children.length ? 4 : 0
            visible: children.length > 0
            spacing: 8
        }
    }
}
