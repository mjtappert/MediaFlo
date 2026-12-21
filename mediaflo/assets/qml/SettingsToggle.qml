import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: root
    property string label: ""
    property string accessibleName: label
    property string tip: ""
    property bool checked: false
    signal toggled(bool checked)
    implicitHeight: Math.max(track.implicitHeight, description.implicitHeight)
    implicitWidth: label === "" ? track.implicitWidth : row.implicitWidth
    opacity: enabled ? 1 : 0.48
    activeFocusOnTab: true
    Accessible.role: Accessible.CheckBox
    Accessible.name: accessibleName
    Accessible.checkable: true
    Accessible.checked: checked
    Keys.onSpacePressed: root.toggled(!root.checked)

    RowLayout {
        id: row
        anchors.fill: parent
        spacing: root.label === "" ? 0 : 9

        Rectangle {
            id: track
            implicitWidth: 38
            implicitHeight: 22
            Layout.alignment: Qt.AlignHCenter
            radius: theme.corner > 0 ? 11 : 2
            color: root.checked ? theme.accent : theme.border
            border.width: root.activeFocus ? 1 : 0
            border.color: theme.text
            Behavior on color { ColorAnimation { duration: 140 } }
            Rectangle {
                width: 18
                height: 18
                radius: theme.corner > 0 ? 9 : 2
                y: 2
                x: root.checked ? track.width - width - 2 : 2
                color: "#ffffff"
                Behavior on x { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
            }
        }
        Text {
            id: description
            visible: root.label !== ""
            Layout.fillWidth: true
            text: root.label
            color: theme.text
            font.pixelSize: 12
            wrapMode: Text.WordWrap
        }
    }

    MouseArea {
        id: pointer
        anchors.fill: parent
        enabled: root.enabled
        hoverEnabled: root.tip !== ""
        cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: root.toggled(!root.checked)
    }
    ToolTip.visible: pointer.containsMouse && root.tip !== ""
    ToolTip.text: root.tip
    ToolTip.delay: 500
}
