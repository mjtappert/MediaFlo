import QtQuick

DialogPage {
    title: words.title
    bannerLevel: words.level
    bannerHeadline: words.summary

    DataTable {
        objectName: "previewTable"
        anchors.fill: parent
        model: resultRows
        selectable: false
        columns: [{title: words.file, role: "file", width: 240},
                  {title: words.match, role: "match", width: 200},
                  {title: words.score, role: "score", width: 56},
                  {title: words.result, role: "result", width: 210, pill: true},
                  {title: words.details, role: "details", wrap: true}]
    }
    footerStart: [
        DialogButton {
            objectName: "previewCopy"
            text: words.copy
            onClicked: dialog.copy_report()
        },
        DialogButton {
            objectName: "previewSave"
            text: words.save
            onClicked: dialog.save_report()
        }
    ]
    footer: DialogButton {
        objectName: "previewClose"
        text: words.close
        primary: true
        focus: true
        onClicked: dialog.accept_dialog()
    }
}
