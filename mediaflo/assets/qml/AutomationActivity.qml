import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: root
    readonly property var ui: activity.state

    component ActivityButton: Button {
        id: button
        property string tip: ""
        property bool primary: false
        property bool heading: false
        padding: 8
        leftPadding: 12
        rightPadding: 12
        opacity: enabled ? 1 : 0.48
        ToolTip.visible: hovered && tip !== ""
        ToolTip.text: tip
        ToolTip.delay: 500
        contentItem: Text {
            text: button.text
            color: button.primary ? theme.accentText : theme.text
            font.pixelSize: 13
            font.weight: Font.DemiBold
            verticalAlignment: Text.AlignVCenter
            horizontalAlignment: button.heading ? Text.AlignLeft : Text.AlignHCenter
            elide: Text.ElideRight
        }
        background: Rectangle {
            radius: 8 * theme.corner
            color: button.primary ? theme.accent : button.down || button.hovered ? theme.raised
                : button.heading ? theme.panel : "transparent"
            border.color: button.activeFocus ? theme.accent : theme.border
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 18
        spacing: 12

        Text {
            Layout.fillWidth: true
            text: words.title
            color: theme.text
            font.pixelSize: 21
            font.weight: Font.Bold
        }
        Text {
            Layout.fillWidth: true
            text: words.intro
            color: theme.muted
            font.pixelSize: 12
            wrapMode: Text.WordWrap
        }
        InspectorBanner {
            Layout.fillWidth: true
            level: root.ui.level
            headline: root.ui.headline
            details: root.ui.details
            detailsLink: root.ui.detailsLink || ""
            onLinkActivated: link => activity.openLink(link)
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: theme.sunken
            radius: 10 * theme.corner
            border.color: theme.border

            ListView {
                id: history
                objectName: "automationActivity"
                anchors.fill: parent
                anchors.margins: 8
                clip: true
                model: activityRows
                spacing: 4
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: MediaScrollBar { id: historyBar }
                property real savedOffset: 0
                Connections {
                    target: activityRows
                    function onModelAboutToBeReset() {
                        history.savedOffset = history.contentY - history.originY
                    }
                    function onModelReset() {
                        history.forceLayout()
                        history.contentY = history.originY + Math.max(0, Math.min(history.savedOffset,
                            history.contentHeight - history.height))
                    }
                }

                delegate: Loader {
                    id: row
                    required property bool heading
                    required property string key
                    required property string label
                    required property bool expanded
                    required property string level
                    required property string status
                    required property string details
                    required property string path
                    required property bool canOverride
                    width: history.width - historyBar.implicitWidth - 4
                    sourceComponent: heading ? lookHeading : fileRow

                    Component {
                        id: lookHeading
                        ActivityButton {
                            objectName: "automationLook"
                            heading: true
                            text: (row.expanded ? "▾  " : "▸  ") + row.label
                            tip: row.label
                            onClicked: activity.toggleLook(row.key)
                        }
                    }
                    Component {
                        id: fileRow
                        RowLayout {
                            spacing: 8
                            Item { Layout.preferredWidth: 12 }
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 3
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 10
                                    Text {
                                        Layout.fillWidth: true
                                        text: row.label
                                        textFormat: Text.PlainText
                                        color: theme.text
                                        font.pixelSize: 13
                                        elide: Text.ElideMiddle
                                        HoverHandler { id: fileHover }
                                        ToolTip.visible: fileHover.hovered
                                        ToolTip.text: row.path
                                        ToolTip.delay: 500
                                    }
                                    StatusPill {
                                        objectName: "automationStatus"
                                        visible: row.status !== ""
                                        label: row.status
                                        level: row.level
                                    }
                                }
                                Text {
                                    Layout.fillWidth: true
                                    visible: text !== ""
                                    text: row.details
                                    textFormat: Text.PlainText
                                    color: theme.muted
                                    font.pixelSize: 12
                                    wrapMode: Text.Wrap
                                }
                            }
                            ActivityButton {
                                objectName: "automationTryNow"
                                visible: row.canOverride
                                enabled: root.ui.canRun
                                text: words.override
                                tip: words.overrideTip
                                onClicked: activity.tryNow(row.path)
                            }
                            // Keeps the status pill and Try now clear of the list's right edge and scroll bar.
                            Item { Layout.preferredWidth: 6 }
                        }
                    }
                }
            }
            Text {
                anchors.fill: parent
                anchors.margins: 16
                visible: history.count === 0
                text: words.empty
                color: theme.muted
                wrapMode: Text.WordWrap
            }
        }
        Flow {
            Layout.fillWidth: true
            spacing: 8
            ActivityButton {
                objectName: "automationRun"
                text: words.run
                tip: words.runTip
                enabled: root.ui.canRun
                primary: true
                onClicked: activity.runNow()
            }
            ActivityButton {
                text: root.ui.pause
                enabled: root.ui.canPause
                onClicked: activity.togglePause()
            }
            ActivityButton {
                text: words.retry
                tip: words.retryTip
                enabled: root.ui.canRun
                onClicked: activity.lookAgain()
            }
            ActivityButton {
                text: words.clear
                tip: words.clearTip
                enabled: root.ui.canClear
                onClicked: activity.clearHistory()
            }
            ActivityButton {
                text: words.close
                onClicked: activity.close()
            }
        }
    }
}
