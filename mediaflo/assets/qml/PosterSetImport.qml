import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

DialogPage {
    id: page
    title: words.title
    summary: words.summary

    ColumnLayout {
        anchors.fill: parent
        spacing: 10

        Text {
            Layout.fillWidth: true
            text: words.mapTip
            color: theme.muted
            font.pixelSize: 12
            wrapMode: Text.Wrap
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            radius: 10 * theme.corner
            color: theme.panel
            border.color: theme.border

            ListView {
                id: posterList
                anchors.fill: parent
                anchors.margins: 8
                clip: true
                spacing: 8
                model: posterRows
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: MediaScrollBar {}
                delegate: Rectangle {
                    required property int index
                    required property string name
                    required property string thumb
                    required property string details
                    required property string target
                    required property var choices
                    required property string destination
                    required property string existing
                    width: posterList.width - 12
                    height: 132
                    radius: 8 * theme.corner
                    color: index % 2 ? theme.raised : theme.window
                    border.color: theme.border

                    RowLayout {
                        anchors.fill: parent
                        anchors.margins: 10
                        spacing: 12

                        Rectangle {
                            Layout.preferredWidth: 76
                            Layout.preferredHeight: 112
                            radius: 5 * theme.corner
                            color: theme.sunken
                            clip: true
                            Image {
                                anchors.fill: parent
                                source: thumb
                                fillMode: Image.PreserveAspectFit
                                asynchronous: true
                                smooth: true
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 6
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                Text {
                                    Layout.fillWidth: true
                                    text: name
                                    color: theme.text
                                    font.pixelSize: 13
                                    font.weight: Font.DemiBold
                                    elide: Text.ElideMiddle
                                }
                                Text {
                                    objectName: "posterDetails"
                                    visible: details !== ""
                                    text: details
                                    color: theme.muted
                                    font.pixelSize: 11
                                }
                            }
                            InspectorSelect {
                                Layout.fillWidth: true
                                preferredWidth: 260
                                options: choices
                                selected: target
                                onChosen: value => dialog.assign_row(index, value)
                            }
                            Text {
                                Layout.fillWidth: true
                                text: destination
                                color: theme.muted
                                font.pixelSize: 11
                                wrapMode: Text.WrapAnywhere
                                maximumLineCount: 2
                                elide: Text.ElideMiddle
                            }
                            Text {
                                Layout.fillWidth: true
                                visible: existing !== ""
                                text: existing === "" ? "" : words.existing + "\n" + existing
                                color: theme.orange
                                font.pixelSize: 11
                                wrapMode: Text.Wrap
                                maximumLineCount: 2
                                elide: Text.ElideMiddle
                            }
                        }
                    }
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Text {
                Layout.fillWidth: true
                text: dialog.state.duplicate ? words.duplicate : dialog.state.assigned
                color: dialog.state.duplicate ? theme.red : theme.muted
                font.pixelSize: 12
                wrapMode: Text.Wrap
            }
        }
    }

    footerStart: DialogButton {
        text: words.addSeason
        iconName: "add"
        onClicked: dialog.add_season()
    }
    footer: [
        DialogButton {
            text: words.cancel
            onClicked: dialog.close_dialog()
        },
        DialogButton {
            objectName: "queuePosterSet"
            text: words.queue
            enabled: dialog.state.canApply
            tip: words.queueTip
            onClicked: dialog.apply_set(true)
        },
        DialogButton {
            objectName: "applyPosterSet"
            text: words.apply
            primary: true
            enabled: dialog.state.canApply
            tip: words.applyTip
            onClicked: dialog.apply_set(false)
        }
    ]
}
