import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Ctrl+K: a search field over the commands. Up and Down move through the list while typing, Enter runs the
// command picked, and Escape closes.
Rectangle {
    id: palette
    color: theme.window
    border.color: theme.border
    border.width: 1

    Shortcut {
        sequences: [StandardKey.Cancel]
        onActivated: dialog.close_dialog()
    }

    function move(step) {
        if (list.count > 0)
            list.currentIndex = Math.max(0, Math.min(list.count - 1, list.currentIndex + step))
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 10
        spacing: 8

        Rectangle {
            Layout.fillWidth: true
            implicitHeight: 40
            radius: 8 * theme.corner
            color: theme.sunken
            border.width: 1
            border.color: search.activeFocus ? theme.accent : theme.border
            TextInput {
                id: search
                objectName: "paletteSearch"
                anchors { fill: parent; leftMargin: 12; rightMargin: 12 }
                focus: true
                color: theme.text
                selectionColor: theme.accent
                selectedTextColor: theme.accentText
                font.pixelSize: 14
                verticalAlignment: TextInput.AlignVCenter
                selectByMouse: true
                clip: true
                Accessible.role: Accessible.EditableText
                Accessible.name: words.search
                onTextChanged: { dialog.fill(text); list.currentIndex = 0 }
                Keys.onUpPressed: palette.move(-1)
                Keys.onDownPressed: palette.move(1)
                Keys.onReturnPressed: dialog.run(list.currentIndex)
                Keys.onEnterPressed: dialog.run(list.currentIndex)
            }
            Text {
                anchors { left: parent.left; leftMargin: 12; verticalCenter: parent.verticalCenter }
                visible: search.text === ""
                text: words.placeholder
                color: theme.muted
                font.pixelSize: 14
            }
        }
        ListView {
            id: list
            objectName: "paletteList"
            Layout.fillWidth: true
            Layout.fillHeight: true
            model: commands
            clip: true
            currentIndex: 0
            boundsBehavior: Flickable.StopAtBounds
            highlightMoveDuration: 0
            ScrollBar.vertical: MediaScrollBar { id: bar }
            FastWheel { flickable: list }

            delegate: Rectangle {
                id: entry
                required property string name
                required property string shortcut
                required property int index
                width: list.width - bar.implicitWidth
                implicitHeight: 34
                radius: 6 * theme.corner
                color: ListView.isCurrentItem ? theme.selected : hover.hovered ? theme.panel : "transparent"
                HoverHandler { id: hover }
                TapHandler {
                    onTapped: list.currentIndex = entry.index
                    onDoubleTapped: dialog.run(entry.index)
                }
                RowLayout {
                    anchors { fill: parent; leftMargin: 10; rightMargin: 10 }
                    spacing: 12
                    Text {
                        Layout.fillWidth: true
                        text: entry.name
                        textFormat: Text.PlainText
                        color: theme.text
                        font.pixelSize: 13
                        elide: Text.ElideRight
                    }
                    Text {
                        visible: entry.shortcut !== ""
                        text: entry.shortcut
                        textFormat: Text.PlainText
                        color: theme.muted
                        font.pixelSize: 12
                    }
                }
            }
        }
    }
}
