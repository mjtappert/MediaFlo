import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

DialogPage {
    id: page
    title: words.title
    summary: words.summary
    Keys.onReturnPressed: dialog.change()
    Keys.onEnterPressed: dialog.change()

    ColumnLayout {
        anchors.fill: parent
        spacing: 12
        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: theme.sunken
            radius: 10 * theme.corner
            border.color: theme.border
            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 1
                spacing: 0
                RowLayout {
                    id: header
                    Layout.fillWidth: true
                    Layout.leftMargin: 12
                    Layout.rightMargin: 12 + listBar.implicitWidth
                    Layout.topMargin: 9
                    Layout.bottomMargin: 7
                    spacing: 12
                    Repeater {
                        model: [words.name, words.tracks, words.newName]
                        Text {
                            required property var modelData
                            required property int index
                            Layout.fillWidth: index !== 1
                            Layout.preferredWidth: index === 1 ? 60 : 100
                            text: modelData.toUpperCase()
                            color: theme.muted
                            font.pixelSize: 11
                            font.weight: Font.DemiBold
                            font.letterSpacing: 0.6
                            elide: Text.ElideRight
                        }
                    }
                }
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: 1
                    color: theme.border
                }
                ListView {
                    id: list
                    objectName: "trackNameList"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    model: nameRows
                    ScrollBar.vertical: MediaScrollBar { id: listBar }
                    FastWheel { flickable: list }
                    delegate: Item {
                        id: row
                        required property var model
                        required property int index
                        width: list.width - listBar.implicitWidth
                        height: 46
                        RowLayout {
                            anchors { fill: parent; leftMargin: 12; rightMargin: 12 }
                            spacing: 12
                            Text {
                                id: oldName
                                Layout.fillWidth: true
                                Layout.preferredWidth: 100
                                text: row.model.name
                                textFormat: Text.PlainText
                                color: theme.text
                                font.pixelSize: 13
                                elide: Text.ElideMiddle
                                HoverHandler { id: nameHover }
                                ToolTip.visible: nameHover.hovered && oldName.truncated
                                ToolTip.text: row.model.name
                                ToolTip.delay: 500
                            }
                            Text {
                                Layout.preferredWidth: 60
                                text: row.model.count
                                color: theme.muted
                                font.pixelSize: 13
                            }
                            Rectangle {
                                Layout.fillWidth: true
                                Layout.preferredWidth: 100
                                implicitHeight: 34
                                radius: 8 * theme.corner
                                color: theme.window
                                border.width: 1
                                border.color: input.activeFocus ? theme.accent : theme.border
                                TextInput {
                                    id: input
                                    objectName: "trackName" + row.index
                                    anchors { fill: parent; leftMargin: 10; rightMargin: 10 }
                                    text: row.model.newName
                                    color: theme.text
                                    font.pixelSize: 13
                                    verticalAlignment: TextInput.AlignVCenter
                                    selectByMouse: true
                                    clip: true
                                    activeFocusOnTab: true
                                    Accessible.role: Accessible.EditableText
                                    Accessible.name: row.model.accessibleName
                                    onTextEdited: dialog.set_name(row.index, text)
                                    // Long names show their start until the field is being edited.
                                    autoScroll: activeFocus
                                    Component.onCompleted: {
                                        cursorPosition = 0
                                        if (row.index === 0) Qt.callLater(() => input.forceActiveFocus())
                                    }
                                }
                                Text {
                                    anchors { left: parent.left; leftMargin: 10; verticalCenter: parent.verticalCenter }
                                    visible: input.text === ""
                                    text: words.noName
                                    color: theme.muted
                                    font.pixelSize: 13
                                }
                            }
                        }
                    }
                }
            }
            Text {
                anchors.centerIn: parent
                width: parent.width - 40
                visible: list.count === 0
                text: words.empty
                color: theme.muted
                font.pixelSize: 13
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.Wrap
            }
        }
        Text {
            Layout.fillWidth: true
            visible: words.mp4 !== ""
            text: words.mp4
            textFormat: Text.PlainText
            color: theme.muted
            font.pixelSize: 12
            wrapMode: Text.Wrap
        }
        Text {
            Layout.fillWidth: true
            text: words.hint
            textFormat: Text.PlainText
            color: theme.muted
            font.pixelSize: 12
            wrapMode: Text.Wrap
        }
        Text {
            objectName: "trackNamesSummary"
            Layout.fillWidth: true
            text: dialog.state.summary || ""
            textFormat: Text.PlainText
            color: theme.text
            font.pixelSize: 13
            wrapMode: Text.Wrap
        }
    }
    footerStart: DialogButton {
        objectName: "trackNamesClear"
        enabled: list.count > 0
        text: words.clear
        tip: words.clearTip
        onClicked: dialog.clear_names()
    }
    footer: [
        DialogButton {
            objectName: "trackNamesCancel"
            text: words.cancel
            onClicked: dialog.close_dialog()
        },
        DialogButton {
            objectName: "trackNamesChange"
            primary: true
            enabled: dialog.state.canChange === true
            text: words.change
            onClicked: dialog.change()
        }
    ]
}
