import QtQuick

Rectangle {
    id: root
    property int value: 0
    property int minimum: 0
    property int maximum: 999
    property string prefix: ""
    property bool enabled: true
    signal accepted(int value)
    implicitWidth: 132
    implicitHeight: 36
    radius: 8
    color: theme.window
    border.width: input.activeFocus ? 1 : 0
    border.color: theme.accent
    opacity: enabled ? 1 : 0.48
    Text {
        anchors { left: parent.left; leftMargin: 9; verticalCenter: parent.verticalCenter }
        text: root.prefix
        color: theme.muted
        font.pixelSize: 11
    }
    TextInput {
        id: input
        anchors { left: parent.left; leftMargin: 53; right: stepper.left; verticalCenter: parent.verticalCenter }
        text: String(root.value)
        color: theme.text
        font.pixelSize: 13
        horizontalAlignment: TextInput.AlignHCenter
        selectByMouse: true
        enabled: root.enabled
        validator: IntValidator { bottom: root.minimum; top: root.maximum }
        onEditingFinished: root.accepted(Number(text))
    }
    Column {
        id: stepper
        anchors { right: parent.right; rightMargin: 5; verticalCenter: parent.verticalCenter }
        Text {
            width: 18; height: 14
            text: "⌃"
            color: theme.muted
            horizontalAlignment: Text.AlignHCenter
            MouseArea {
                anchors.fill: parent
                enabled: root.enabled && root.value < root.maximum
                onClicked: root.accepted(root.value + 1)
            }
        }
        Text {
            width: 18; height: 14
            text: "⌄"
            color: theme.muted
            horizontalAlignment: Text.AlignHCenter
            MouseArea {
                anchors.fill: parent
                enabled: root.enabled && root.value > root.minimum
                onClicked: root.accepted(root.value - 1)
            }
        }
    }
}
