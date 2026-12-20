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
        TrackToolsCard {
            Layout.fillWidth: true
            Layout.fillHeight: true
            title: words.tracks
            description: words.tracksHint
            ListView {
                id: list
                objectName: "subtitleTrackList"
                anchors.fill: parent
                clip: true
                spacing: 8
                boundsBehavior: Flickable.StopAtBounds
                model: trackRows
                ScrollBar.vertical: MediaScrollBar { id: listBar }
                FastWheel { flickable: list }
                delegate: RowLayout {
                    id: row
                    required property var model
                    required property int index
                    width: list.width - (listBar.visible ? listBar.implicitWidth + 6 : 0)
                    spacing: 14
                    TrackToolsLanguage {
                        id: picker
                        objectName: "subtitleLanguage" + row.index
                        Layout.preferredWidth: Math.min(220, Math.max(170, list.width * 0.3))
                        text: row.model.language
                        invalid: row.model.invalid
                        options: languageOptions
                        accessibleName: row.model.accessibleName
                        noMatchText: words.noMatch
                        showText: words.showLanguages
                        onEdited: text => dialog.set_language(row.index, text)
                        onSubmitted: dialog.change()
                        Component.onCompleted: if (row.index === 0) Qt.callLater(() => picker.field.forceActiveFocus())
                    }
                    Repeater {
                        model: flags
                        TrackToolsCheck {
                            required property var modelData
                            objectName: "subtitleFlag" + row.index + "_" + modelData.field
                            label: modelData.label
                            tip: modelData.tip
                            checked: row.model[modelData.field] === true
                            onToggled: checked => dialog.set_flag(row.index, modelData.field, checked)
                        }
                    }
                    Text {
                        Layout.fillWidth: true
                        text: row.model.text
                        textFormat: Text.PlainText
                        color: theme.text
                        font.pixelSize: 13
                        wrapMode: Text.Wrap
                    }
                }
            }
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
            objectName: "subtitleTracksSummary"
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
            objectName: "subtitleTracksCancel"
            text: words.cancel
            onClicked: dialog.close_dialog()
        },
        DialogButton {
            objectName: "subtitleTracksChange"
            primary: true
            enabled: dialog.state.canChange === true
            text: words.change
            onClicked: dialog.change()
        }
    ]
}
