import QtQuick
import QtQuick.Controls

Rectangle {
    id: root
    property string label: ""
    property bool primary: false
    // A line icon from mediaflo/icons.py shown before the label, such as "search" or "folder".
    property string iconName: ""
    property string tip: ""
    // With an icon and no label, just the icon, without a border; `tip` then says what it does.
    readonly property bool iconOnly: label === "" && iconName !== ""
    signal clicked()
    implicitWidth: iconOnly ? 22 : Math.max(72, text.implicitWidth + iconSpace + 26)
    readonly property real iconSpace: iconName !== "" ? 22 : 0
    implicitHeight: 34
    radius: 8 * theme.corner
    color: !enabled ? (iconOnly ? "transparent" : theme.panel) : primary ? theme.accent : (mouse.containsMouse ? theme.raised : "transparent")
    border.width: primary || iconOnly ? 0 : 1
    border.color: theme.border
    opacity: enabled ? 1 : iconOnly ? 0.25 : 0.48
    Row {
        id: content
        anchors.centerIn: parent
        spacing: 6
        ButtonIcon {
            anchors.verticalCenter: parent.verticalCenter
            name: root.iconName
            color: text.color
        }
        Text {
            id: text
            visible: !root.iconOnly
            anchors.verticalCenter: parent.verticalCenter
            width: Math.min(implicitWidth, root.width - 16 - root.iconSpace)
            text: root.label
            color: root.primary && root.enabled ? theme.accentText : theme.text
            font.pixelSize: 13
            font.weight: Font.DemiBold
            elide: Text.ElideRight
        }
    }
    MouseArea {
        id: mouse
        anchors.fill: parent
        enabled: root.enabled
        hoverEnabled: true
        cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: root.clicked()
    }
    Accessible.role: Accessible.Button
    Accessible.name: label || tip
    ToolTip.visible: mouse.containsMouse && tip !== ""
    ToolTip.text: tip
    ToolTip.delay: 500
}
