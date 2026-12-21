import QtQuick
import QtQuick.Layouts

DialogPage {
    id: page
    title: words.title
    summary: words.summary

    Component.onCompleted: fields.itemAt(0).focusField()

    Connections {
        target: dialog
        function onFocusRequested(name) {
            for (let i = 0; i < fields.count; ++i)
                if (fields.itemAt(i).name === name)
                    fields.itemAt(i).focusField()
        }
    }

    Rectangle {
        anchors { left: parent.left; right: parent.right; top: parent.top }
        implicitHeight: form.implicitHeight + 28
        height: implicitHeight
        radius: 14 * theme.corner
        color: theme.panel
        border.color: theme.border

        ColumnLayout {
            id: form
            anchors { fill: parent; margins: 14 }
            spacing: 8
            Repeater {
                id: fields
                model: editFields
                RowLayout {
                    id: field
                    required property var modelData
                    readonly property string name: modelData.name
                    function focusField() { input.forceActiveFocus(); input.selectAll() }
                    Layout.fillWidth: true
                    spacing: 14
                    Text {
                        Layout.preferredWidth: 110
                        text: field.modelData.label
                        color: theme.muted
                        font.pixelSize: 13
                        elide: Text.ElideRight
                    }
                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: 36
                        radius: 8 * theme.corner
                        color: theme.window
                        border.width: input.activeFocus ? 1 : 0
                        border.color: theme.accent
                        TextInput {
                            id: input
                            objectName: "batchEdit_" + field.name
                            anchors { fill: parent; leftMargin: 10; rightMargin: 10 }
                            color: theme.text
                            selectionColor: theme.accent
                            selectedTextColor: theme.accentText
                            font.pixelSize: 13
                            verticalAlignment: TextInput.AlignVCenter
                            selectByMouse: true
                            activeFocusOnTab: true
                            clip: true
                            Accessible.name: field.modelData.label
                            onTextEdited: dialog.set_value(field.name, text)
                            onAccepted: dialog.accept_dialog()
                        }
                        Text {
                            anchors { left: parent.left; leftMargin: 10; right: parent.right; rightMargin: 10; verticalCenter: parent.verticalCenter }
                            visible: input.text === ""
                            text: words.placeholder
                            color: theme.muted
                            font.pixelSize: 13
                            elide: Text.ElideRight
                        }
                    }
                }
            }
        }
    }

    footer: [
        DialogButton {
            objectName: "batchEditCancel"
            text: words.cancel
            onClicked: dialog.close_dialog()
        },
        DialogButton {
            objectName: "batchEditApply"
            primary: true
            text: words.apply
            onClicked: dialog.accept_dialog()
        }
    ]
}
