import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

DialogPage {
    id: page
    title: words.title
    summary: words.summary

    ColumnLayout {
        anchors.fill: parent
        spacing: 12
        InspectorCard {
            Layout.fillWidth: true
            title: words.tracks
            description: words.tracksHint
            ListView {
                id: kinds
                objectName: "audioTrackKinds"
                width: parent.width
                height: Math.min(contentHeight, 170)
                clip: true
                interactive: contentHeight > height
                boundsBehavior: Flickable.StopAtBounds
                model: kindRows
                ScrollBar.vertical: MediaScrollBar { id: kindsBar }
                FastWheel { flickable: kinds }
                delegate: RowLayout {
                    id: kind
                    required property var model
                    required property int index
                    width: kinds.width - (kindsBar.visible ? kindsBar.implicitWidth + 6 : 0)
                    height: 34
                    spacing: 18
                    TrackToolsCheck {
                        id: keep
                        objectName: "audioKeep" + kind.index
                        label: words.keep
                        accessibleName: kind.model.keepName
                        checked: kind.model.keep
                        onToggled: checked => dialog.set_keep(kind.index, checked)
                        Component.onCompleted: if (kind.index === 0) Qt.callLater(() => keep.forceActiveFocus())
                    }
                    TrackToolsCheck {
                        objectName: "audioDefault" + kind.index
                        round: true
                        label: words.default
                        accessibleName: kind.model.defaultName
                        checked: kind.model.isDefault
                        enabled: kind.model.keep
                        onToggled: dialog.set_default(kind.index)
                    }
                    Text {
                        Layout.fillWidth: true
                        text: kind.model.text
                        textFormat: Text.PlainText
                        color: theme.text
                        font.pixelSize: 13
                        elide: Text.ElideRight
                    }
                }
            }
        }

        Rectangle {
            id: table
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: 140
            color: theme.sunken
            radius: 10 * theme.corner
            border.color: theme.border
            readonly property int gap: 12
            readonly property int kindCount: headers.length - 2
            readonly property real rowWidth: width - 26 - filesBar.implicitWidth
            readonly property real fileWidth: Math.min(240, rowWidth * 0.28)
            readonly property real kindWidth: kindCount > 0
                ? Math.max(96, Math.min(150, (rowWidth - fileWidth - 200 - gap * (kindCount + 1)) / kindCount)) : 0
            readonly property real afterWidth: Math.max(120, rowWidth - fileWidth - kindCount * (kindWidth + gap) - gap)
            function columnWidth(column) {
                return column === 0 ? fileWidth : column === headers.length - 1 ? afterWidth : kindWidth
            }

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 1
                spacing: 0
                Row {
                    Layout.leftMargin: 12
                    Layout.topMargin: 9
                    Layout.bottomMargin: 7
                    spacing: table.gap
                    Repeater {
                        model: headers
                        Text {
                            required property var modelData
                            required property int index
                            readonly property bool kindColumn: index > 0 && index < headers.length - 1
                            width: table.columnWidth(index)
                            anchors.bottom: parent.bottom
                            text: kindColumn ? modelData : modelData.toUpperCase()
                            textFormat: Text.PlainText
                            color: theme.muted
                            font.pixelSize: 11
                            font.weight: Font.DemiBold
                            font.letterSpacing: kindColumn ? 0 : 0.6
                            horizontalAlignment: kindColumn ? Text.AlignHCenter : Text.AlignLeft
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
                    id: files
                    objectName: "audioTrackTable"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    model: fileRows
                    ScrollBar.vertical: MediaScrollBar { id: filesBar }
                    FastWheel { flickable: files }
                    delegate: Item {
                        id: file
                        required property var model
                        required property int index
                        width: files.width - filesBar.implicitWidth
                        height: Math.max(36, afterText.implicitHeight + 14)
                        Row {
                            x: 12
                            height: parent.height
                            spacing: table.gap
                            Text {
                                id: fileName
                                width: table.fileWidth
                                anchors.verticalCenter: parent.verticalCenter
                                text: file.model.file
                                textFormat: Text.PlainText
                                color: theme.text
                                font.pixelSize: 13
                                elide: Text.ElideMiddle
                                HoverHandler { id: fileHover }
                                ToolTip.visible: fileHover.hovered && fileName.truncated
                                ToolTip.text: file.model.file
                                ToolTip.delay: 500
                            }
                            Repeater {
                                model: file.model.cells
                                Rectangle {
                                    required property var modelData
                                    readonly property color tint: modelData.tint ? theme[modelData.tint] : "transparent"
                                    width: table.kindWidth
                                    height: 28
                                    anchors.verticalCenter: parent.verticalCenter
                                    radius: 6 * theme.corner
                                    color: modelData.tint ? Qt.rgba(tint.r, tint.g, tint.b, 0.22) : "transparent"
                                    Text {
                                        anchors.fill: parent
                                        anchors.margins: 4
                                        text: modelData.text
                                        textFormat: Text.PlainText
                                        color: modelData.present ? theme.text : theme.muted
                                        font.pixelSize: 12
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                        elide: Text.ElideRight
                                    }
                                }
                            }
                            Text {
                                id: afterText
                                width: table.afterWidth
                                anchors.verticalCenter: parent.verticalCenter
                                text: file.model.after
                                textFormat: Text.PlainText
                                color: file.model.leftAlone ? theme.muted : theme.text
                                font.pixelSize: 12
                                wrapMode: Text.Wrap
                            }
                        }
                    }
                }
            }
        }

        InspectorCard {
            Layout.fillWidth: true
            title: words.options
            SettingsToggle {
                id: trash
                objectName: "audioTrash"
                width: parent.width
                label: words.trash
                checked: dialog.state.trash === true
                activeFocusOnTab: true
                Accessible.role: Accessible.CheckBox
                Accessible.name: words.trash
                Accessible.checked: checked
                Keys.onSpacePressed: dialog.set_trash(!checked)
                onToggled: checked => dialog.set_trash(checked)
                HoverHandler { id: trashHover }
                ToolTip.visible: trashHover.hovered
                ToolTip.text: words.trashTip
                ToolTip.delay: 500
            }
            Text {
                width: parent.width
                text: words.copyHint
                textFormat: Text.PlainText
                color: theme.muted
                font.pixelSize: 12
                wrapMode: Text.Wrap
            }
        }
        Text {
            objectName: "audioTracksSummary"
            Layout.fillWidth: true
            text: dialog.state.summary || ""
            textFormat: Text.PlainText
            color: theme.text
            font.pixelSize: 13
            wrapMode: Text.Wrap
        }
    }
    footer: [
        DialogButton {
            objectName: "audioTracksCancel"
            text: words.cancel
            onClicked: dialog.close_dialog()
        },
        DialogButton {
            objectName: "audioTracksRemove"
            danger: true
            enabled: dialog.state.canChange === true
            text: dialog.state.action || ""
            iconName: dialog.state.actionIcon || ""
            onClicked: dialog.confirm()
        }
    ]
}
