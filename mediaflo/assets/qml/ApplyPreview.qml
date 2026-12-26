import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "plugin"

DialogPage {
    id: page
    objectName: "applyPreviewPage"
    title: words.title
    summary: words.summary
    bannerLevel: dialog.state.bannerLevel !== undefined ? dialog.state.bannerLevel : words.bannerLevel
    bannerHeadline: dialog.state.bannerHeadline !== undefined ? dialog.state.bannerHeadline : words.bannerHeadline
    bannerDetails: dialog.state.bannerDetails !== undefined ? dialog.state.bannerDetails : words.bannerDetails

    component PaneHeading: Text {
        color: theme.muted
        font.pixelSize: 11
        font.weight: Font.DemiBold
        font.letterSpacing: 0.6
        elide: Text.ElideRight
    }

    SplitView {
        anchors.fill: parent
        orientation: Qt.Vertical
        handle: Item {
            implicitHeight: 12
            Rectangle {
                anchors.centerIn: parent
                width: 44
                height: 4
                radius: 2
                color: SplitHandle.hovered || SplitHandle.pressed ? theme.muted : theme.border
            }
        }

        Rectangle {
            SplitView.fillHeight: true
            SplitView.minimumHeight: 140
            SplitView.preferredHeight: 360
            color: theme.sunken
            radius: 10 * theme.corner
            border.color: theme.border

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 1
                spacing: 0
                RowLayout {
                    Layout.fillWidth: true
                    Layout.leftMargin: 12
                    Layout.rightMargin: 12 + fileBar.implicitWidth
                    Layout.topMargin: 9
                    Layout.bottomMargin: 7
                    spacing: 12
                    PaneHeading { Layout.fillWidth: true; text: words.file.toUpperCase() }
                    PaneHeading { Layout.preferredWidth: fileList.summaryWidth; text: words.changes.toUpperCase() }
                }
                Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: theme.border }
                ListView {
                    id: fileList
                    objectName: "applyFiles"
                    readonly property real summaryWidth: Math.min(330, Math.max(180, width * 0.36))
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    focus: true
                    model: files
                    currentIndex: dialog.state.current === undefined ? -1 : dialog.state.current
                    boundsBehavior: Flickable.StopAtBounds
                    keyNavigationEnabled: true
                    highlightMoveDuration: 0
                    onCurrentIndexChanged: if (currentIndex !== dialog.state.current) dialog.show_steps(currentIndex)
                    Keys.onReturnPressed: dialog.apply()
                    Keys.onEnterPressed: dialog.apply()
                    Component.onCompleted: forceActiveFocus()
                    ScrollBar.vertical: MediaScrollBar { id: fileBar }
                    FastWheel { flickable: fileList }

                    delegate: Rectangle {
                        id: row
                        required property var model
                        required property int index
                        readonly property bool current: ListView.isCurrentItem
                        readonly property color tint: theme[model.level] || theme.muted
                        width: fileList.width - fileBar.implicitWidth
                        implicitHeight: Math.max(48, cells.implicitHeight + 14)
                        color: current ? theme.selected : rowHover.hovered ? theme.panel : "transparent"
                        border.width: current ? 1 : 0
                        border.color: theme.accent
                        radius: 6 * theme.corner
                        HoverHandler { id: rowHover }
                        TapHandler {
                            onTapped: { fileList.currentIndex = row.index; fileList.forceActiveFocus() }
                        }
                        RowLayout {
                            id: cells
                            x: 12
                            width: parent.width - 24
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 12
                            Column {
                                Layout.fillWidth: true
                                Layout.alignment: Qt.AlignVCenter
                                spacing: 2
                                Text {
                                    id: nameText
                                    width: parent.width
                                    text: row.model.name
                                    textFormat: Text.PlainText
                                    color: theme.text
                                    font.pixelSize: 13
                                    font.weight: Font.DemiBold
                                    elide: Text.ElideMiddle
                                    HoverHandler { id: nameHover }
                                    ToolTip.visible: nameHover.hovered
                                    ToolTip.text: row.model.tip
                                    ToolTip.delay: 500
                                }
                                Text {
                                    width: parent.width
                                    visible: text !== ""
                                    text: row.model.detail
                                    textFormat: Text.PlainText
                                    color: theme.muted
                                    font.pixelSize: 12
                                    elide: Text.ElideMiddle
                                }
                            }
                            Rectangle {
                                Layout.alignment: Qt.AlignVCenter
                                implicitWidth: pillText.implicitWidth + 18
                                implicitHeight: pillText.implicitHeight + 6
                                radius: theme.corner > 0 ? height / 2 : 2
                                color: Qt.rgba(row.tint.r, row.tint.g, row.tint.b, 0.18)
                                border.color: Qt.rgba(row.tint.r, row.tint.g, row.tint.b, 0.5)
                                Text {
                                    id: pillText
                                    anchors.centerIn: parent
                                    text: row.model.pill
                                    textFormat: Text.PlainText
                                    color: theme.text
                                    font.pixelSize: 12
                                    font.weight: Font.DemiBold
                                }
                            }
                            Text {
                                id: summaryText
                                Layout.preferredWidth: fileList.summaryWidth
                                Layout.alignment: Qt.AlignVCenter
                                text: row.model.summary
                                textFormat: Text.PlainText
                                color: row.model.alert ? theme.red : theme.muted
                                font.pixelSize: 13
                                font.weight: row.model.alert ? Font.DemiBold : Font.Normal
                                wrapMode: Text.Wrap
                                maximumLineCount: 2
                                elide: Text.ElideRight
                                HoverHandler { id: summaryHover }
                                ToolTip.visible: summaryHover.hovered && summaryText.truncated
                                ToolTip.text: row.model.summary
                                ToolTip.delay: 500
                            }
                        }
                    }
                }
            }
        }

        Rectangle {
            SplitView.minimumHeight: 110
            SplitView.preferredHeight: 230
            color: theme.panel
            radius: 10 * theme.corner
            border.color: theme.border

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 1
                spacing: 0
                Text {
                    objectName: "applyDetailsTitle"
                    Layout.fillWidth: true
                    Layout.leftMargin: 14
                    Layout.rightMargin: 14
                    Layout.topMargin: 10
                    Layout.bottomMargin: 8
                    text: dialog.state.detailsTitle || ""
                    textFormat: Text.PlainText
                    color: theme.text
                    font.pixelSize: 16
                    font.weight: Font.DemiBold
                    elide: Text.ElideMiddle
                }
                Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: theme.border }
                ListView {
                    id: stepList
                    objectName: "applySteps"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.topMargin: 4
                    Layout.bottomMargin: 4
                    clip: true
                    model: steps
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: MediaScrollBar { id: stepBar }
                    FastWheel { flickable: stepList }
                    // Each change with a dot in its color, as MediaFlo Remote lists them: blue for a change, orange
                    // for a warning, red for what replaces a file already there.
                    delegate: RowLayout {
                        required property var model
                        objectName: "applyStep"
                        width: stepList.width - stepBar.implicitWidth
                        spacing: 10
                        StatusDot {
                            objectName: "applyStepDot"
                            Layout.leftMargin: 14
                            Layout.alignment: Qt.AlignTop
                            Layout.topMargin: 10
                            level: model.level || "info"
                        }
                        Text {
                            Layout.fillWidth: true
                            rightPadding: 14
                            topPadding: 4
                            bottomPadding: 4
                            text: model.text
                            textFormat: Text.PlainText
                            color: model.level === "red" ? theme.red : theme.text
                            font.pixelSize: 13
                            font.weight: model.bold ? Font.Bold : Font.Normal
                            lineHeight: 1.2
                            wrapMode: Text.Wrap
                        }
                    }
                }
            }
        }
    }

    footerStart: [
        DialogButton {
            objectName: "applyExport"
            text: words.export
            iconName: "export"
            onClicked: dialog.export()
        },
        SettingsToggle {
            objectName: "applyTrash"
            visible: words.showTrash === true
            height: 34
            label: words.trash
            checked: dialog.state.trash === true
            onToggled: checked => dialog.set_trash(checked)
            HoverHandler { id: trashHover }
            ToolTip.visible: trashHover.hovered
            ToolTip.text: words.trashTip
            ToolTip.delay: 500
        }
    ]
    footer: [
        DialogButton {
            objectName: "applyCancel"
            text: words.cancel
            onClicked: dialog.close_dialog()
        },
        DialogButton {
            objectName: "applyConfirm"
            text: words.apply
            primary: true
            enabled: words.canApply
            onClicked: dialog.apply()
        }
    ]
}
