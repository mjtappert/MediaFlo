import QtQuick

DialogPage {
    title: words.title
    bannerLevel: words.level
    bannerHeadline: words.summary

    DataTable {
        objectName: "resultsTable"
        anchors.fill: parent
        model: resultRows
        selectable: false
        columns: [{title: words.file, role: "file", width: 280},
                  {title: words.result, role: "result", width: 190, pill: true},
                  {title: words.details, role: "details", wrap: true}]
    }
    footer: DialogButton {
        objectName: "resultsClose"
        text: words.close
        primary: true
        focus: true
        onClicked: dialog.accept_dialog()
    }
}
