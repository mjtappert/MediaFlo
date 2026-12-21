import QtQuick
import QtQuick.Layouts

// The image already beside the videos and the one just chosen, side by side, each with its size below.
DialogPage {
    title: words.title
    summary: words.summary

    RowLayout {
        anchors.fill: parent
        spacing: 16

        Repeater {
            model: pictures
            delegate: Rectangle {
                id: card
                required property string key
                required property string title
                required property string source
                required property string facts
                objectName: "replaceArtwork_" + key
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.maximumWidth: 320
                Layout.alignment: Qt.AlignTop | Qt.AlignHCenter
                radius: 14 * theme.corner
                color: theme.panel
                border.color: theme.border

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 14
                    spacing: 8
                    Text {
                        Layout.fillWidth: true
                        text: card.title
                        color: theme.text
                        font.pixelSize: 16
                        font.weight: Font.DemiBold
                        elide: Text.ElideRight
                    }
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        Layout.maximumHeight: 260
                        radius: 8 * theme.corner
                        color: theme.sunken
                        Image {
                            objectName: "replaceArtworkImage_" + card.key
                            anchors.fill: parent
                            anchors.margins: 6
                            source: card.source
                            fillMode: Image.PreserveAspectFit
                            cache: false
                            smooth: true
                            mipmap: true
                            Accessible.name: card.title
                        }
                        Text {
                            anchors.centerIn: parent
                            visible: card.source === ""
                            text: words.unreadable
                            color: theme.muted
                            font.pixelSize: 12
                        }
                    }
                    Text {
                        Layout.fillWidth: true
                        text: card.facts
                        color: theme.muted
                        font.pixelSize: 12
                        elide: Text.ElideRight
                    }
                }
            }
        }
    }

    footer: [
        DialogButton {
            objectName: "replaceArtworkReplace"
            text: words.replace
            onClicked: dialog.accept_dialog()
        },
        DialogButton {
            objectName: "replaceArtworkKeep"
            text: words.keep
            primary: true
            focus: true
            onClicked: dialog.close_dialog()
        }
    ]
}
