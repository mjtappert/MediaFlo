import QtQuick

Rectangle {
    id: root
    property string text: ""
    property string placeholder: ""
    property string accessibleName: placeholder
    property bool echoMode: false
    property int preferredHeight: 36
    property int rightInset: 0
    signal accepted(string value)
    signal submitted(string value)
    implicitHeight: preferredHeight
    radius: 8 * theme.corner
    color: theme.window
    border.width: input.activeFocus ? 1 : 0
    border.color: theme.accent
    opacity: enabled ? 1 : 0.48
    TextInput {
        id: input
        anchors { fill: parent; leftMargin: 10; rightMargin: 10 + root.rightInset }
        text: root.text
        color: theme.text
        font.pixelSize: 13
        verticalAlignment: TextInput.AlignVCenter
        selectByMouse: true
        enabled: root.enabled
        clip: true
        echoMode: root.echoMode ? TextInput.Password : TextInput.Normal
        Accessible.name: root.accessibleName
        onEditingFinished: root.accepted(text)
        onAccepted: root.submitted(text)
    }
    Text {
        anchors { left: parent.left; leftMargin: 10; verticalCenter: parent.verticalCenter }
        visible: input.text === "" && !input.activeFocus
        text: root.placeholder
        color: theme.muted
        font.pixelSize: 13
    }
}
