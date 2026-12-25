import QtQuick
import QtQuick.Controls

// The push button every QML dialog and the main window use: outlined, filled with the accent when `primary`, outlined
// in it when `emphasis`, or a small rounded filter chip, filled while checked, when `chip`.
Button {
    id: button
    property string tip: ""
    property bool primary: false
    property bool danger: false
    property bool emphasis: false
    property bool chip: false
    // A brand color, such as a plugin's, washed softly over the button with an outline in it. The text stays in the
    // theme's text color, so it reads on any theme; the wash is stronger on dark themes, where a faint one vanishes.
    property string tint: ""
    readonly property color tintColor: tint !== "" ? tint : "transparent"
    function wash(alpha) { return Qt.rgba(tintColor.r, tintColor.g, tintColor.b, alpha) }
    // A line icon from mediaflo/icons.py shown before the text, such as "export" or "edit".
    property string iconName: ""
    // Whether there is room for the label when buttons are shown with their labels only while there is room
    // (theme.buttonLabels "adaptive"): the window is wide enough unless a toolbar says otherwise.
    property bool roomy: Window.width <= 0 || Window.width >= theme.compactWidth
    // Shows just the icon whatever the Button labels setting, as the plugin buttons do when set to.
    property bool alwaysIcon: false
    // An icon button's label is left out when buttons are shown as icons only, or there is no room for it; its
    // tooltip then names it.
    readonly property bool labelHidden: iconName !== "" && text !== "" && !chip
        && (alwaysIcon || theme.buttonLabels === "icons" || (theme.buttonLabels === "adaptive" && !roomy))
    // A button whose text ends in ▾ opens a menu; with its label hidden, a small ▾ after the icon still says so.
    readonly property bool opensMenu: text.endsWith("▾")
    // The text without the ▾, for the tooltip of a button showing only its icon.
    readonly property string name: opensMenu ? text.slice(0, -1).trim() : text
    readonly property real caretSpace: opensMenu ? caret.implicitWidth + 3 : 0
    // The width with the label shown, for a toolbar to tell whether its buttons fit with their labels.
    readonly property real labelledWidth: alwaysIcon && iconName !== "" && text !== "" && !chip ? 34 + caretSpace
        : label.implicitWidth + (iconName !== "" ? 22 : 0) + (chip ? 24 : 28)
    // Its width with the label hidden, for layouts that work out ahead whether labels fit.
    readonly property real iconWidth: iconName !== "" && text !== "" && !chip ? 34 + caretSpace : labelledWidth
    hoverEnabled: true
    padding: 8
    leftPadding: labelHidden ? 9 : chip ? 12 : 14
    rightPadding: labelHidden ? 9 : chip ? 12 : 14
    implicitHeight: chip ? 28 : 34
    opacity: enabled ? 1 : 0.48
    Accessible.name: text
    ToolTip.visible: hovered && (tip !== "" || labelHidden)
    ToolTip.text: labelHidden ? name : tip
    ToolTip.delay: 500
    Keys.onReturnPressed: clicked()
    Keys.onEnterPressed: clicked()
    contentItem: Item {
        implicitWidth: button.labelHidden ? 16 + button.caretSpace : label.implicitWidth + (button.iconName !== "" ? 22 : 0)
        implicitHeight: label.implicitHeight
        Row {
            id: content
            anchors.centerIn: parent
            spacing: button.labelHidden ? 3 : 6
            ButtonIcon {
                anchors.verticalCenter: parent.verticalCenter
                name: button.iconName
                color: label.color
            }
            Text {
                id: label
                visible: !button.labelHidden
                anchors.verticalCenter: parent.verticalCenter
                width: Math.min(implicitWidth, button.availableWidth - (button.iconName !== "" ? 22 : 0))
                text: button.text
                color: button.primary ? theme.accentText : button.danger ? theme.red : button.emphasis ? theme.accent
                    : button.chip && !button.checked ? theme.muted : theme.text
                font.pixelSize: button.chip ? 12 : 13
                font.weight: button.chip && !button.checked ? Font.Normal : Font.DemiBold
                elide: Text.ElideRight
            }
            Text {
                id: caret
                objectName: "menuCaret"
                visible: button.labelHidden && button.opensMenu
                anchors.verticalCenter: parent.verticalCenter
                text: "▾"
                color: label.color
                font.pixelSize: 11
            }
        }
    }
    background: Rectangle {
        radius: button.chip ? (theme.corner > 0 ? height / 2 : 2) : 8 * theme.corner
        color: button.primary ? (button.down ? Qt.darker(theme.accent, 1.15) : button.hovered ? Qt.lighter(theme.accent, 1.1) : theme.accent)
            : button.chip && button.checked ? theme.selected
            : button.tint !== "" ? wash((theme.dark ? 0.22 : 0.14) + (button.down ? 0.14 : button.hovered ? 0.08 : 0))
            : button.down || button.hovered ? theme.raised : "transparent"
        border.width: button.primary && !button.activeFocus ? 0 : 1
        border.color: button.activeFocus ? (button.primary ? theme.text : theme.accent)
            : button.emphasis || (button.chip && button.checked) ? theme.accent
            : button.tint !== "" ? wash(theme.dark ? 0.6 : 0.5) : theme.border
    }
}
