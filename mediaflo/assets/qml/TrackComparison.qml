import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Audio and subtitle tracks for each file, with the cells that differ from the most common tracks tinted orange.
DialogPage {
    id: page
    title: words.title
    bannerLevel: dialog.state.level || "ready"
    bannerHeadline: dialog.state.headline || ""
    bannerDetails: dialog.state.common || ""

    // An on/off option: the pill switch, with a focus ring when reached with Tab, so Tab and Space work.
    component Option: Control {
        id: option
        property alias label: box.label
        property alias checked: box.checked
        property string tip: ""
        signal toggled(bool checked)
        implicitWidth: box.implicitWidth + 12
        implicitHeight: box.implicitHeight + 8
        activeFocusOnTab: true
        Accessible.role: Accessible.CheckBox
        Accessible.name: label
        Accessible.checked: checked
        Keys.onSpacePressed: option.toggled(!option.checked)
        Rectangle {
            anchors.fill: parent
            radius: 6 * theme.corner
            color: "transparent"
            border.width: option.visualFocus ? 1 : 0
            border.color: theme.accent
        }
        SettingsToggle {
            id: box
            activeFocusOnTab: false
            anchors { left: parent.left; leftMargin: 6; right: parent.right; rightMargin: 6; verticalCenter: parent.verticalCenter }
            onToggled: checked => { option.forceActiveFocus(Qt.MouseFocusReason); option.toggled(checked) }
        }
        HoverHandler { id: optionHover }
        ToolTip.visible: optionHover.hovered && tip !== ""
        ToolTip.text: tip
        ToolTip.delay: 500
    }

    component Cell: Rectangle {
        property string text: ""
        property string tip: text
        property bool flagged: false
        property bool strong: false
        implicitHeight: label.implicitHeight + 10
        radius: 5 * theme.corner
        color: flagged ? Qt.rgba(theme.orange.r, theme.orange.g, theme.orange.b, 0.22) : "transparent"
        Text {
            id: label
            x: 6
            width: parent.width - 12
            anchors.verticalCenter: parent.verticalCenter
            text: parent.text
            textFormat: Text.PlainText
            color: parent.strong || parent.flagged ? theme.text : theme.muted
            font.pixelSize: 13
            wrapMode: Text.WrapAtWordBoundaryOrAnywhere
        }
        HoverHandler { id: cellHover }
        ToolTip.visible: cellHover.hovered && tip !== ""
        ToolTip.text: tip
        ToolTip.delay: 700
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 10

        RowLayout {
            Layout.fillWidth: true
            spacing: 18
            Option {
                Layout.fillWidth: true
                Layout.maximumWidth: implicitWidth
                objectName: "trackMergeFiles"
                label: words.merge
                tip: words.mergeTip
                checked: dialog.state.merge === true
                focus: true
                onToggled: checked => dialog.set_merge_files(checked)
            }
            Option {
                Layout.fillWidth: true
                Layout.maximumWidth: implicitWidth
                objectName: "trackDetails"
                label: words.details
                tip: words.detailsTip
                checked: dialog.state.details === true
                onToggled: checked => dialog.set_details(checked)
            }
            Item { Layout.fillWidth: true }
        }

        Rectangle {
            id: table
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: theme.sunken
            radius: 10 * theme.corner
            border.color: theme.border
            readonly property int spacing: 6
            readonly property var widths: [0.3, 0.18, 0.2]
            function columnWidth(column, rowWidth) {
                var free = rowWidth - spacing * 3
                if (column < 3)
                    return Math.floor(free * widths[column])
                return free - Math.floor(free * widths[0]) - Math.floor(free * widths[1]) - Math.floor(free * widths[2])
            }

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 1
                spacing: 0

                Row {
                    id: header
                    Layout.fillWidth: true
                    Layout.leftMargin: 8
                    Layout.rightMargin: 8 + bar.implicitWidth
                    Layout.topMargin: 9
                    Layout.bottomMargin: 7
                    spacing: table.spacing
                    Repeater {
                        model: [words.file, words.audio, words.subtitles, words.differences]
                        Text {
                            required property string modelData
                            required property int index
                            width: table.columnWidth(index, header.width)
                            leftPadding: 6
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
                    objectName: "trackTable"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    model: trackRows
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: MediaScrollBar { id: bar }
                    FastWheel { flickable: list }

                    delegate: Rectangle {
                        id: row
                        required property var model
                        required property int index
                        width: list.width - bar.implicitWidth
                        implicitHeight: Math.max(36, cells.height + 10)
                        color: rowHover.hovered ? theme.panel : "transparent"
                        HoverHandler { id: rowHover }
                        Rectangle {
                            visible: row.index > 0
                            width: parent.width
                            height: 1
                            color: Qt.rgba(theme.border.r, theme.border.g, theme.border.b, 0.5)
                        }
                        Row {
                            id: cells
                            x: 8
                            width: parent.width - 16
                            height: Math.max(fileCell.implicitHeight, audioCell.implicitHeight, subtitleCell.implicitHeight, differenceCell.implicitHeight)
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: table.spacing
                            Cell {
                                id: fileCell
                                width: table.columnWidth(0, cells.width)
                                anchors.verticalCenter: parent.verticalCenter
                                text: row.model.file
                                tip: row.model.path
                                strong: true
                            }
                            Cell {
                                id: audioCell
                                width: table.columnWidth(1, cells.width)
                                height: cells.height
                                text: row.model.audio
                                flagged: row.model.flagAudio
                            }
                            Cell {
                                id: subtitleCell
                                width: table.columnWidth(2, cells.width)
                                height: cells.height
                                text: row.model.subtitles
                                flagged: row.model.flagSubtitles
                            }
                            Cell {
                                id: differenceCell
                                width: table.columnWidth(3, cells.width)
                                height: cells.height
                                text: row.model.differences
                                flagged: row.model.flagDifferences
                            }
                        }
                    }
                }
            }
        }
    }
    footer: DialogButton {
        objectName: "trackClose"
        text: words.close
        primary: true
        onClicked: dialog.accept_dialog()
    }
}
