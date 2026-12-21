import QtQuick
import QtQuick.Controls

// The Keep toggle beside a metadata field: a quiet text chip that fills with the accent while the file's own value is
// kept, so only the fields that are kept stand out.
Rectangle {
    id: root
    property string label: ""
    property string tip: ""
    property bool checked: false
    signal toggled(bool checked)
    implicitWidth: text.implicitWidth + 20
    implicitHeight: 24
    radius: theme.corner > 0 ? 12 : 2
    color: checked ? theme.selected : mouse.containsMouse && enabled ? theme.raised : "transparent"
    border.width: checked || (mouse.containsMouse && enabled) ? 1 : 0
    border.color: checked ? theme.accent : theme.border
    opacity: enabled ? 1 : 0.4
    Behavior on color { ColorAnimation { duration: 120 } }
    Accessible.role: Accessible.CheckBox
    Accessible.name: tip || label
    Accessible.checked: checked
    Text {
        id: text
        anchors.centerIn: parent
        text: root.label
        color: root.checked ? theme.text : theme.muted
        font.pixelSize: 12
        font.weight: root.checked ? Font.DemiBold : Font.Normal
    }
    MouseArea {
        id: mouse
        anchors.fill: parent
        enabled: root.enabled
        hoverEnabled: true
        cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: root.toggled(!root.checked)
    }
    ToolTip.visible: mouse.containsMouse && root.tip !== ""
    ToolTip.text: root.tip
    ToolTip.delay: 500
}
