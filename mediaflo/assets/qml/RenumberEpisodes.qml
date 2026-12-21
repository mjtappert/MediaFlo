import QtQuick
import QtQuick.Layouts

DialogPage {
    id: page
    title: words.title
    summary: words.summary

    Component.onCompleted: focusInput(startAt)

    function focusInput(item) {
        const pending = [item]
        while (pending.length) {
            const next = pending.pop()
            if (next.objectName === "numberInput")
                return next.forceActiveFocus()
            for (let i = 0; i < next.children.length; ++i)
                pending.push(next.children[i])
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 12

        Rectangle {
            Layout.fillWidth: true
            implicitHeight: form.implicitHeight + 28
            radius: 14 * theme.corner
            color: theme.panel
            border.color: theme.border

            GridLayout {
                id: form
                anchors { fill: parent; margins: 14 }
                columns: 3
                columnSpacing: 14
                rowSpacing: 8

                FormLabel { text: words.startAt }
                InspectorNumber {
                    id: startAt
                    objectName: "renumberStart"
                    Layout.preferredWidth: 150
                    Layout.fillWidth: false
                    Layout.alignment: Qt.AlignLeft
                    accessibleName: words.startAt
                    minimum: 0
                    maximum: 9999
                    value: dialog.state.start
                    onAccepted: value => dialog.set_start(value)
                    Keys.onReturnPressed: dialog.accept_dialog()
                    Keys.onEnterPressed: dialog.accept_dialog()
                }
                Item { Layout.fillWidth: true }
                FormLabel { text: words.countBy }
                InspectorNumber {
                    objectName: "renumberStep"
                    Layout.preferredWidth: 150
                    Layout.fillWidth: false
                    Layout.alignment: Qt.AlignLeft
                    accessibleName: words.countBy
                    minimum: 1
                    maximum: 99
                    value: dialog.state.step
                    onAccepted: value => dialog.set_step(value)
                    Keys.onReturnPressed: dialog.accept_dialog()
                    Keys.onEnterPressed: dialog.accept_dialog()
                }
                Item { Layout.fillWidth: true }
            }
        }

        DataTable {
            objectName: "renumberTable"
            Layout.fillWidth: true
            Layout.fillHeight: true
            selectable: false
            model: renumberRows
            columns: [{title: words.file, role: "file"},
                      {title: words.now, role: "now", width: 90},
                      {title: words.new, role: "new", width: 90}]
        }
    }

    footer: [
        DialogButton {
            objectName: "renumberCancel"
            text: words.cancel
            onClicked: dialog.close_dialog()
        },
        DialogButton {
            objectName: "renumberAccept"
            primary: true
            text: words.renumber
            onClicked: dialog.accept_dialog()
        }
    ]

    component FormLabel: Text {
        Layout.preferredWidth: 110
        Layout.maximumWidth: 110
        color: theme.muted
        font.pixelSize: 13
        elide: Text.ElideRight
    }
}
