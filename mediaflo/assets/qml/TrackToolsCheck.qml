import QtQuick
import QtQuick.Controls

// A check box (or, with `round`, a radio button) for the track dialogs that Tab reaches and Space toggles.
Item {
    id: root
    property string label: ""
    property string tip: ""
    property string accessibleName: label
    property bool checked: false
    property bool round: false
    signal toggled(bool checked)
    implicitWidth: box.width + (label !== "" ? 8 + text.implicitWidth : 0)
    implicitHeight: 26
    opacity: enabled ? 1 : 0.48
    activeFocusOnTab: true
    Accessible.role: round ? Accessible.RadioButton : Accessible.CheckBox
    Accessible.name: accessibleName
    Accessible.checked: checked
    Accessible.checkable: true
    Keys.onSpacePressed: root.toggled(round ? true : !checked)

    Rectangle {
        id: box
        width: 18; height: 18
        radius: root.round ? 9 : 5 * theme.corner
        anchors.verticalCenter: parent.verticalCenter
        color: root.checked && !root.round ? theme.accent : theme.window
        border.width: root.activeFocus ? 2 : root.checked && !root.round ? 0 : 1
        border.color: root.activeFocus ? theme.text : root.checked ? theme.accent : theme.border
        Text {
            anchors.centerIn: parent
            visible: root.checked && !root.round
            text: "✓"
            color: theme.accentText
            font.pixelSize: 12
            font.weight: Font.Bold
        }
        Rectangle {
            anchors.centerIn: parent
            visible: root.checked && root.round
            width: 8; height: 8; radius: 4
            color: theme.accent
        }
    }
    Text {
        id: text
        anchors { left: box.right; leftMargin: 8; verticalCenter: parent.verticalCenter }
        visible: root.label !== ""
        text: root.label
        color: theme.text
        font.pixelSize: 13
    }
    MouseArea {
        id: pointer
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: {
            root.forceActiveFocus()
            root.toggled(root.round ? true : !root.checked)
        }
    }
    ToolTip.visible: pointer.containsMouse && tip !== ""
    ToolTip.text: tip
    ToolTip.delay: 500
}
