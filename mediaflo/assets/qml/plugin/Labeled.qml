import QtQuick
import QtQuick.Layouts

// A muted label over the control or controls inside it, as in MediaFlo's Settings.
ColumnLayout {
    id: labeled
    property string label: ""
    Layout.fillWidth: true
    spacing: 5
    Text {
        text: labeled.label
        color: theme.muted
        font.pixelSize: 12
        textFormat: Text.PlainText
    }
}
