import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// A text field as MediaFlo draws them; react to changes with onTextEdited.
TextField {
    id: field
    Layout.fillWidth: true
    implicitHeight: 36
    leftPadding: 10
    rightPadding: 10
    font.pixelSize: 13
    verticalAlignment: TextInput.AlignVCenter
    color: theme.text
    placeholderTextColor: theme.muted
    selectionColor: theme.accent
    selectedTextColor: theme.accentText
    opacity: enabled ? 1 : 0.48
    selectByMouse: true
    Accessible.role: Accessible.EditableText
    background: Rectangle {
        radius: 8 * theme.corner
        color: theme.window
        border.width: field.activeFocus ? 1 : 0
        border.color: theme.accent
    }
}
