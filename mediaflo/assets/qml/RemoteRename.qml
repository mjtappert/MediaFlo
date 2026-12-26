import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "plugin"

// Batch rename on the other computer, as its More ▾ → Batch rename… does.
Rectangle {
    id: renameSheet
    property var ui: ({})
    objectName: "remoteRename"
    readonly property var rename: renameSheet.ui.rename
    anchors.fill: parent
    visible: rename.open
    color: Qt.rgba(0, 0, 0, 0.45)
    MouseArea { anchors.fill: parent; onClicked: {} }
    Rectangle {
        anchors.centerIn: parent
        width: Math.min(parent.width - 48, 900)
        height: Math.min(parent.height - 48, 700)
        color: theme.window
        radius: 14 * theme.corner
        border.color: theme.border
        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 18
            spacing: 10
            RowLayout {
                spacing: 10
                Glyph { iconName: "rename"; ink: theme.accent; width: 20; height: 20 }
                Text { Layout.fillWidth: true; text: words.renameTitle; color: theme.text; font.pixelSize: 16; font.weight: Font.DemiBold }
            }
            Text { Layout.fillWidth: true; text: words.renameSummary; color: theme.muted; font.pixelSize: 12; wrapMode: Text.Wrap }
            Text { text: words.pattern; color: theme.muted; font.pixelSize: 12; font.weight: Font.DemiBold }
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: 36
                radius: 8 * theme.corner
                color: theme.panel
                border.color: renamePattern.activeFocus ? theme.accent : theme.border
                TextInput {
                    id: renamePattern
                    objectName: "remoteRenamePattern"
                    anchors { fill: parent; leftMargin: 10; rightMargin: 10 }
                    text: renameSheet.rename.pattern
                    color: theme.text
                    selectionColor: theme.accent
                    selectedTextColor: theme.accentText
                    font.pixelSize: 13
                    verticalAlignment: TextInput.AlignVCenter
                    selectByMouse: true
                    clip: true
                    Accessible.name: words.pattern
                    onTextEdited: remote.setRenamePattern(text)
                }
            }
            Flow {
                Layout.fillWidth: true
                spacing: 8
                DialogButton {
                    iconName: "add"
                    text: words.insertCounter
                    onClicked: remote.insertRenameCounter(renamePattern.selectionStart, renamePattern.selectionEnd)
                }
                DialogButton {
                    iconName: "file"
                    text: words.insertOriginal
                    onClicked: remote.insertRenameOriginal(renamePattern.selectionStart, renamePattern.selectionEnd)
                }
                InspectorNumber { label: words.start; minimum: 0; maximum: 99999; value: renameSheet.rename.start; onAccepted: value => remote.setRenameNumber("start", value) }
                InspectorNumber { label: words.digits; minimum: 1; maximum: 6; value: renameSheet.rename.digits; onAccepted: value => remote.setRenameNumber("digits", value) }
                InspectorNumber { label: words.step; minimum: 1; maximum: 1000; value: renameSheet.rename.step; onAccepted: value => remote.setRenameNumber("step", value) }
            }
            InspectorSwitch {
                Layout.fillWidth: true
                label: words.shareNumbers
                checked: renameSheet.rename.share
                onToggled: checked => remote.setRenameShare(checked)
            }
            InspectorBanner {
                Layout.fillWidth: true
                visible: renameSheet.rename.problem !== ""
                level: "orange"
                headline: renameSheet.rename.problem
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                InspectorSelect {
                    Layout.preferredWidth: 240
                    options: renameSheet.rename.sorts
                    selected: ""
                    onChosen: value => remote.sortRename(value)
                    Accessible.name: words.sortFiles
                }
                DialogButton { iconName: "up"; text: words.moveUp; enabled: renameSheet.rename.current > 0; onClicked: remote.moveRename(-1) }
                DialogButton {
                    iconName: "down"
                    text: words.moveDown
                    enabled: renameSheet.rename.current >= 0 && renameSheet.rename.current < renameSheet.rename.rows.length - 1
                    onClicked: remote.moveRename(1)
                }
                Item { Layout.fillWidth: true }
            }
            ListPanel {
                Layout.fillWidth: true
                Layout.fillHeight: true
                ListView {
                    id: renameList
                    objectName: "remoteRenameList"
                    anchors.fill: parent
                    anchors.margins: 6
                    clip: true
                    spacing: 2
                    model: renameSheet.ui.rename.rows
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: MediaScrollBar { id: renameBar }
                    FastWheel { flickable: renameList }
                    delegate: Rectangle {
                        id: renameRow
                        required property var modelData
                        required property int index
                        width: renameList.width - renameBar.implicitWidth - 2
                        implicitHeight: renameColumns.implicitHeight + 14
                        radius: 8 * theme.corner
                        color: index === renameSheet.rename.current ? theme.selected : renameHover.hovered ? theme.raised : "transparent"
                        HoverHandler { id: renameHover }
                        MouseArea { anchors.fill: parent; onClicked: remote.selectRename(renameRow.index) }
                        RowLayout {
                            id: renameColumns
                            anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 10; rightMargin: 10 }
                            spacing: 10
                            Text { text: renameRow.modelData.number; color: theme.muted; font.pixelSize: 12; Layout.preferredWidth: 24 }
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 2
                                Text { Layout.fillWidth: true; text: renameRow.modelData.target || "—"; textFormat: Text.PlainText; color: theme.text; font.pixelSize: 13; font.weight: Font.DemiBold; elide: Text.ElideMiddle }
                                Text { Layout.fillWidth: true; text: renameRow.modelData.original; textFormat: Text.PlainText; color: theme.muted; font.pixelSize: 11; elide: Text.ElideMiddle }
                                Text { Layout.fillWidth: true; visible: text !== ""; text: renameRow.modelData.subtitles; textFormat: Text.PlainText; color: theme.muted; font.pixelSize: 11; wrapMode: Text.Wrap }
                            }
                        }
                    }
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Item { Layout.fillWidth: true }
                DialogButton { text: words.cancel; onClicked: remote.closeRename() }
                DialogButton {
                    objectName: "remoteRenameFiles"
                    primary: true
                    iconName: "rename"
                    text: words.renameFiles
                    enabled: renameSheet.rename.ready && !renameSheet.ui.busy
                    onClicked: remote.renameFiles()
                }
            }
        }
    }
}
