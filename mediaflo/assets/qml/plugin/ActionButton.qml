import QtQuick
import QtQuick.Controls

// A button as MediaFlo draws them. `primary` fills it with the accent; `danger` draws it in the bad colour. With an
// icon and no text it is a square icon button, named for screen readers and its tooltip by `tip`. Text ending in ▾, or
// `opensMenu`, marks a button that opens a menu; with its text hidden, a small ▾ after the icon still says so.
Button {
    id: button
    property bool primary: false
    property bool danger: false
    property string iconName: ""
    property string tip: ""
    readonly property bool iconOnly: text === "" && iconName !== ""
    // Buttons with an icon and text follow Settings → General → Button labels, as MediaFlo's own do: with the text,
    // as just the icon with the text as its tooltip, or with the text only while `roomy`, which is while the window
    // is wide enough unless the plugin sets it, such as from whether a toolbar fits.
    property bool roomy: Window.width <= 0 || Window.width >= (theme.compactWidth || 760)
    readonly property bool labelHidden: text !== "" && iconName !== ""
        && (theme.buttonLabels === "icons" || (theme.buttonLabels === "adaptive" && !roomy))
    readonly property bool square: iconOnly || labelHidden
    property bool opensMenu: text.endsWith("▾")
    readonly property string name: text.endsWith("▾") ? text.slice(0, -1).trim() : text
    readonly property real caretSpace: opensMenu ? caret.implicitWidth + 3 : 0
    // The width with the text shown.
    readonly property real labelledWidth: Math.max(72, caption.implicitWidth + (iconName !== "" ? 22 : 0) + 28)
    readonly property color ink: primary ? theme.accentText : danger ? theme.bad : theme.text
    hoverEnabled: true
    padding: 8
    leftPadding: square ? 0 : 14
    rightPadding: square ? 0 : 14
    implicitHeight: iconOnly ? 30 : 34
    implicitWidth: iconOnly ? 30 + caretSpace : labelHidden ? 34 + caretSpace : Math.max(72, contentItem.implicitWidth + leftPadding + rightPadding)
    opacity: enabled ? 1 : 0.48
    Accessible.name: text !== "" ? text : tip
    ToolTip.visible: hovered && (tip !== "" || labelHidden)
    ToolTip.text: labelHidden ? name : tip
    ToolTip.delay: 500
    contentItem: Item {
        implicitWidth: button.labelHidden ? 16 + button.caretSpace : caption.implicitWidth + (glyph.visible ? (caption.text !== "" ? 22 : 16) : 0)
        implicitHeight: Math.max(caption.implicitHeight, 16)
        Row {
            anchors.centerIn: parent
            spacing: button.labelHidden ? 3 : 6
            Glyph {
                id: glyph
                anchors.verticalCenter: parent.verticalCenter
                iconName: button.iconName
                ink: button.ink
            }
            Text {
                id: caption
                anchors.verticalCenter: parent.verticalCenter
                visible: text !== "" && !button.labelHidden
                // Elided when a layout makes the button narrower than its text.
                width: Math.min(implicitWidth, Math.max(0, button.availableWidth - (glyph.visible ? 22 : 0)))
                elide: Text.ElideRight
                text: button.text
                color: button.ink
                font.pixelSize: 13
                font.weight: Font.DemiBold
            }
            Text {
                id: caret
                objectName: "menuCaret"
                visible: (button.labelHidden || button.iconOnly) && button.opensMenu
                anchors.verticalCenter: parent.verticalCenter
                text: "▾"
                color: button.ink
                font.pixelSize: 11
            }
        }
    }
    background: Rectangle {
        radius: 8 * theme.corner
        color: button.primary ? (button.down ? Qt.darker(theme.accent, 1.15) : button.hovered ? Qt.lighter(theme.accent, 1.1) : theme.accent)
               : button.down || button.hovered ? theme.raised : "transparent"
        border.width: button.primary && !button.activeFocus ? 0 : 1
        border.color: button.activeFocus ? (button.primary ? theme.text : theme.accent) : theme.border
    }
}
