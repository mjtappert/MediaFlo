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
    // Plugins' icons shown in place of the icon and label, slightly overlapping, with a count of any more: the
    // header's button for the plugins without one of their own. Each is {icon, color, busy}.
    property var stack: []
    property int extra: 0
    readonly property bool stacked: stack.length > 0
    readonly property real stackWidth: stacked ? 22 + (stack.length - 1) * 15 + (extra > 0 ? extraLabel.implicitWidth + 4 : 0) + 14 : 0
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
    readonly property real labelledWidth: stacked ? stackWidth + 18
        : alwaysIcon && iconName !== "" && text !== "" && !chip ? 34 + caretSpace
        : label.implicitWidth + (iconName !== "" ? 22 : 0) + (chip ? 24 : 28)
    // Its width with the label hidden, for layouts that work out ahead whether labels fit.
    readonly property real iconWidth: stacked ? labelledWidth : iconName !== "" && text !== "" && !chip ? 34 + caretSpace : labelledWidth
    hoverEnabled: true
    padding: 8
    leftPadding: stacked ? 8 : labelHidden ? 9 : chip ? 12 : 14
    rightPadding: stacked ? 10 : labelHidden ? 9 : chip ? 12 : 14
    implicitHeight: chip ? 28 : 34
    opacity: enabled ? 1 : 0.48
    Accessible.name: text
    ToolTip.visible: hovered && (tip !== "" || labelHidden)
    ToolTip.text: labelHidden && !stacked ? name : tip
    ToolTip.delay: 500
    Keys.onReturnPressed: clicked()
    Keys.onEnterPressed: clicked()
    contentItem: Item {
        implicitWidth: button.stacked ? button.stackWidth
            : button.labelHidden ? 16 + button.caretSpace : label.implicitWidth + (button.iconName !== "" ? 22 : 0)
        implicitHeight: label.implicitHeight
        Item {
            objectName: "buttonStack"
            visible: button.stacked
            anchors.fill: parent
            Repeater {
                model: button.stack
                Rectangle {
                    required property var modelData
                    required property int index
                    readonly property color brand: (modelData.color || "") !== "" ? modelData.color : theme.accent
                    x: index * 15
                    anchors.verticalCenter: parent.verticalCenter
                    z: button.stack.length - index
                    width: 22
                    height: 22
                    radius: 6 * theme.corner
                    color: Qt.tint(theme.window, Qt.rgba(brand.r, brand.g, brand.b, theme.dark ? 0.3 : 0.18))
                    border.width: 1.5
                    border.color: theme.panel
                    ButtonIcon {
                        anchors.centerIn: parent
                        width: 13
                        height: 13
                        sourceSize: Qt.size(13, 13)
                        name: modelData.icon || "apps"
                        color: theme.dark ? Qt.lighter(parent.brand, 1.35) : Qt.darker(parent.brand, 1.15)
                    }
                    Rectangle {
                        visible: modelData.busy === true
                        anchors { top: parent.top; right: parent.right; margins: -2 }
                        width: 7
                        height: 7
                        radius: 3.5
                        color: theme.accent
                        border.color: theme.panel
                        SequentialAnimation on opacity {
                            running: parent.visible
                            loops: Animation.Infinite
                            NumberAnimation { from: 1; to: 0.35; duration: 900 }
                            NumberAnimation { from: 0.35; to: 1; duration: 900 }
                        }
                    }
                }
            }
            Text {
                id: extraLabel
                visible: button.extra > 0
                x: 22 + (button.stack.length - 1) * 15 + 4
                anchors.verticalCenter: parent.verticalCenter
                text: "+" + button.extra
                color: theme.muted
                font.pixelSize: 12
                font.weight: Font.DemiBold
            }
            Text {
                anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                text: "▾"
                color: theme.text
                font.pixelSize: 11
            }
        }
        Row {
            id: content
            visible: !button.stacked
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
