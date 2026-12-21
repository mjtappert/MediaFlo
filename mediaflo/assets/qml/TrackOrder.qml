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

        Text {
            Layout.fillWidth: true
            text: words.filename
            textFormat: Text.PlainText
            color: theme.text
            font.pixelSize: 14
            font.weight: Font.DemiBold
            elide: Text.ElideMiddle
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: 140
            color: theme.sunken
            radius: 10 * theme.corner
            border.color: theme.border

            ListView {
                id: list
                objectName: "trackOrderList"
                anchors.fill: parent
                anchors.margins: 6
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                model: orderRows
                ScrollBar.vertical: MediaScrollBar {}
                FastWheel { flickable: list }

                delegate: Rectangle {
                    required property var model
                    required property int index
                    width: list.width
                    height: 48
                    color: index % 2 === 0 ? theme.panel : theme.sunken
                    radius: 6 * theme.corner

                    RowLayout {
                        anchors { fill: parent; leftMargin: 12; rightMargin: 8 }
                        spacing: 8
                        Text {
                            Layout.fillWidth: true
                            text: model.label
                            textFormat: Text.PlainText
                            color: theme.text
                            font.pixelSize: 13
                            elide: Text.ElideRight
                        }
                        DialogButton {
                            objectName: "trackOrderUp" + index
                            text: words.up
                            enabled: index > 0
                            onClicked: dialog.move_track(index, -1)
                        }
                        DialogButton {
                            objectName: "trackOrderDown" + index
                            text: words.down
                            enabled: index < list.count - 1
                            onClicked: dialog.move_track(index, 1)
                        }
                    }
                }
            }

            Text {
                anchors.centerIn: parent
                width: parent.width - 40
                visible: list.count < 2
                text: words.empty
                color: theme.muted
                font.pixelSize: 13
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.Wrap
            }
        }
    }

    footer: [
        DialogButton {
            objectName: "trackOrderCancel"
            text: words.cancel
            onClicked: dialog.close_dialog()
        },
        DialogButton {
            objectName: "trackOrderApply"
            primary: true
            enabled: dialog.state.canChange === true
            text: words.apply
            onClicked: dialog.change()
        }
    ]
}
