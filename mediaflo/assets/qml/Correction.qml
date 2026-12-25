import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// One subtitle typed by hand: what it said when read, for reference, above the text it should have.
DialogPage {
    title: words.title

    Shortcut {
        sequences: ["Ctrl+Return", "Ctrl+Enter"]
        onActivated: dialog.accept_dialog()
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 8

        Text {
            visible: pictureView.visible
            text: words.picture
            color: theme.muted
            font.pixelSize: 12
            font.weight: Font.DemiBold
        }
        SubtitlePictures {
            id: pictureView
            objectName: "correctionPictures"
            visible: pictures.length > 0
            Layout.fillWidth: true
            surfaceHeight: 136
            pictures: (dialog ? dialog.state.pictures : null) || []
            mode: (dialog ? dialog.state.pictureMode : "") || "source"
            onModeChosen: mode => dialog.set_picture_mode(mode)
        }
        Text {
            text: words.before
            color: theme.muted
            font.pixelSize: 12
            font.weight: Font.DemiBold
        }
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: Math.min(original.implicitHeight + 20, 110)
            radius: 8 * theme.corner
            color: theme.sunken
            border.color: theme.border
            clip: true
            TextEdit {
                id: original
                objectName: "correctionOriginal"
                anchors { fill: parent; margins: 10 }
                text: words.original
                textFormat: TextEdit.PlainText
                readOnly: true
                selectByMouse: true
                activeFocusOnTab: false
                wrapMode: TextEdit.Wrap
                color: theme.muted
                font.pixelSize: 13
            }
        }
        Text {
            Layout.topMargin: 6
            Layout.fillWidth: true
            text: words.after
            color: theme.muted
            font.pixelSize: 12
            font.weight: Font.DemiBold
            wrapMode: Text.Wrap
        }
        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            radius: 8 * theme.corner
            color: theme.window
            border.width: 1
            border.color: input.activeFocus ? theme.accent : theme.border
            ScrollView {
                id: scroll
                anchors { fill: parent; margins: 4 }
                clip: true
                rightPadding: bar.implicitWidth
                ScrollBar.vertical: MediaScrollBar {
                    id: bar
                    parent: scroll
                    x: scroll.mirrored ? 0 : scroll.width - width
                    y: scroll.topPadding
                    height: scroll.availableHeight
                }
                TextArea {
                    id: input
                    objectName: "correctionText"
                    width: scroll.availableWidth
                    textFormat: TextEdit.PlainText
                    color: theme.text
                    selectionColor: theme.accent
                    selectedTextColor: theme.accentText
                    font.pixelSize: 15
                    wrapMode: TextEdit.Wrap
                    selectByMouse: true
                    background: null
                    Accessible.name: words.accessible
                    onTextChanged: dialog.set_text(text)
                    Component.onCompleted: {
                        text = words.current
                        // Ready to correct a word or two, rather than replace the lot by mistake.
                        cursorPosition = length
                        forceActiveFocus()
                    }
                }
            }
        }
    }
    footer: [
        DialogButton {
            objectName: "correctionCancel"
            text: words.cancel
            onClicked: dialog.close_dialog()
        },
        DialogButton {
            objectName: "correctionSave"
            text: words.save
            tip: words.saveTip
            primary: true
            onClicked: dialog.accept_dialog()
        }
    ]
}
