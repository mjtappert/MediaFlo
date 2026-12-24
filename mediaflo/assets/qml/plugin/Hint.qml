import QtQuick
import QtQuick.Layouts

// A short muted note under or beside a control.
Text {
    Layout.fillWidth: true
    color: theme.muted
    font.pixelSize: 11
    wrapMode: Text.WordWrap
    textFormat: Text.PlainText
}
