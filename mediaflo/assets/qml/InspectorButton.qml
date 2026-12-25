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
    // As DialogButton: whether there is room for the label in the adaptive label mode, and whether it is left out.
    property bool roomy: Window.width <= 0 || Window.width >= theme.compactWidth
    readonly property bool labelHidden: iconName !== "" && label !== ""
        && (theme.buttonLabels === "icons" || (theme.buttonLabels === "adaptive" && !roomy))
    // A button whose text ends in ▾ opens a menu; with its label hidden, a small ▾ after the icon still says so.
    readonly property bool opensMenu: label.endsWith("▾")
    readonly property string name: opensMenu ? label.slice(0, -1).trim() : label
    readonly property real labelledWidth: Math.max(72, text.implicitWidth + iconSpace + 26)
    signal clicked()
    implicitWidth: iconOnly ? 22 : labelHidden ? 34 + (opensMenu ? caret.implicitWidth + 3 : 0) : labelledWidth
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
        spacing: root.labelHidden ? 3 : 6
        ButtonIcon {
            anchors.verticalCenter: parent.verticalCenter
            name: root.iconName
            color: text.color
        }
        Text {
            id: text
            visible: !root.iconOnly && !root.labelHidden
            anchors.verticalCenter: parent.verticalCenter
            width: Math.min(implicitWidth, root.width - 16 - root.iconSpace)
            text: root.label
            color: root.primary && root.enabled ? theme.accentText : theme.text
            font.pixelSize: 13
            font.weight: Font.DemiBold
            elide: Text.ElideRight
        }
        Text {
            id: caret
            objectName: "menuCaret"
            visible: root.labelHidden && root.opensMenu
            anchors.verticalCenter: parent.verticalCenter
            text: "▾"
            color: text.color
            font.pixelSize: 11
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
    ToolTip.visible: mouse.containsMouse && (tip !== "" || labelHidden)
    ToolTip.text: labelHidden ? name : tip
    ToolTip.delay: 500
}
