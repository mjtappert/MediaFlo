import QtQuick
import QtQuick.Layouts

DialogPage {
    title: words.title
    summary: words.summary

    ColumnLayout {
        anchors.fill: parent
        spacing: 12
        DataTable {
            objectName: "healthTable"
            Layout.fillWidth: true
            Layout.fillHeight: true
            model: healthRows
            columns: [{title: words.file, role: "file", width: 280},
                      {title: words.problem, role: "problem", width: 190, pill: true},
                      {title: words.details, role: "details", wrap: true}]
            emptyText: words.empty
        }
        Text {
            Layout.fillWidth: true
            visible: fixes.length > 0
            text: words.hint
            color: theme.muted
            font.pixelSize: 12
            wrapMode: Text.Wrap
        }
    }
    footerStart: Repeater {
        model: fixes
        DialogButton {
            required property var modelData
            objectName: "healthFix_" + modelData.kind
            text: modelData.label
            onClicked: dialog.choose(modelData.kind)
        }
    }
    footer: DialogButton {
        objectName: "healthClose"
        text: words.close
        onClicked: dialog.close_dialog()
    }
}
