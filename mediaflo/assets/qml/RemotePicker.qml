import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "plugin"

// Choosing files or a folder on the other computer for a plugin.
Rectangle {
    id: remotePicker
    property var ui: ({})
    objectName: "remotePicker"
    anchors.fill: parent
    visible: remotePicker.ui.picker.open
    color: Qt.rgba(0, 0, 0, 0.45)
    MouseArea { anchors.fill: parent; onClicked: {} }
    Rectangle {
        anchors.centerIn: parent
        width: Math.min(parent.width - 48, 780)
        height: Math.min(parent.height - 48, 640)
        color: theme.window
        radius: 14 * theme.corner
        border.color: theme.border
        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 18
            spacing: 12
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                Glyph { iconName: remotePicker.ui.picker.folder ? "folder" : "file"; ink: theme.accent; width: 20; height: 20 }
                Text {
                    Layout.fillWidth: true
                    text: remotePicker.ui.picker.title + (remotePicker.ui.picker.action ? "  ·  " + remotePicker.ui.picker.action : "")
                    color: theme.text
                    font.pixelSize: 16
                    font.weight: Font.DemiBold
                    elide: Text.ElideRight
                }
            }
            Flow {
                Layout.fillWidth: true
                visible: remotePicker.ui.picker.places.length > 0
                spacing: 6
                Repeater {
                    model: remotePicker.ui.picker.places
                    DialogButton {
                        required property var modelData
                        chip: true
                        text: modelData.name
                        tip: modelData.path
                        checked: modelData.path === remotePicker.ui.picker.path
                        onClicked: remote.browseTo(modelData.path)
                    }
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                DialogButton {
                    objectName: "remotePickerUp"
                    iconName: "up"
                    text: words.up
                    enabled: remotePicker.ui.picker.parent !== "" && !remotePicker.ui.picker.loading
                    onClicked: remote.browseTo(remotePicker.ui.picker.parent)
                }
                InspectorTextField {
                    id: pickerPath
                    objectName: "remotePickerPath"
                    Layout.fillWidth: true
                    text: remotePicker.ui.picker.path
                    accessibleName: remotePicker.ui.picker.title
                    onSubmitted: value => remote.browseTo(value)
                }
            }
            InspectorBanner {
                Layout.fillWidth: true
                visible: remotePicker.ui.picker.problem !== ""
                level: "orange"
                headline: remotePicker.ui.picker.problem
            }
            ListPanel {
                Layout.fillWidth: true
                Layout.fillHeight: true
                ListView {
                    id: pickerList
                    objectName: "remotePickerList"
                    anchors.fill: parent
                    anchors.margins: 6
                    clip: true
                    model: pickerRows
                    spacing: 1
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: MediaScrollBar { id: pickerBar }
                    FastWheel { flickable: pickerList }
                    delegate: Rectangle {
                        id: pickRow
                        required property string path
                        required property string name
                        required property bool folder
                        required property string size
                        required property bool chosen
                        // Folders open when clicked; choosing a folder ticks it with its box.
                        readonly property bool choosable: folder === remotePicker.ui.picker.folder
                        width: pickerList.width - pickerBar.implicitWidth - 2
                        implicitHeight: 36
                        radius: 8 * theme.corner
                        color: chosen ? theme.selected : pickHover.hovered ? theme.raised : "transparent"
                        HoverHandler { id: pickHover }
                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: pickRow.folder ? remote.browseTo(pickRow.path) : remote.togglePick(pickRow.path)
                        }
                        RowLayout {
                            anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 10; rightMargin: 10 }
                            spacing: 10
                            InspectorCheck {
                                visible: pickRow.choosable
                                checked: pickRow.chosen
                                onToggled: remote.togglePick(pickRow.path)
                            }
                            Glyph { iconName: pickRow.folder ? "folder" : "video"; ink: pickRow.folder ? theme.accent : theme.muted }
                            Text {
                                Layout.fillWidth: true
                                text: pickRow.name
                                textFormat: Text.PlainText
                                color: theme.text
                                font.pixelSize: 13
                                elide: Text.ElideMiddle
                            }
                            Text { text: pickRow.size; color: theme.muted; font.pixelSize: 12 }
                        }
                    }
                }
                EmptyState {
                    anchors.fill: parent
                    visible: pickerList.count === 0
                    busy: remotePicker.ui.picker.loading
                    iconName: "folder"
                    title: remotePicker.ui.picker.loading ? words.loading : words.emptyFolder
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Text {
                    Layout.fillWidth: true
                    text: remotePicker.ui.picker.more ? words.moreFiles : remotePicker.ui.picker.chosenCount > 0 ? remotePicker.ui.picker.chosenText : ""
                    color: theme.muted
                    font.pixelSize: 12
                    elide: Text.ElideRight
                }
                DialogButton { text: words.cancel; onClicked: remote.closePicker() }
                DialogButton {
                    objectName: "remotePickerUse"
                    primary: true
                    text: remotePicker.ui.picker.folder && remotePicker.ui.picker.chosenCount === 0 ? words.useFolder : words.useChosen
                    enabled: !remotePicker.ui.picker.loading && (remotePicker.ui.picker.chosenCount > 0 || (remotePicker.ui.picker.folder && remotePicker.ui.picker.path !== ""))
                    onClicked: remote.usePicked()
                }
            }
        }
    }
}
