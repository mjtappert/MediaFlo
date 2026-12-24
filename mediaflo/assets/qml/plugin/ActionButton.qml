import QtQuick
import QtQuick.Controls

// A button as MediaFlo draws them. `primary` fills it with the accent; `danger` draws it in the bad colour. With an
// icon and no text it is a square icon button, named for screen readers and its tooltip by `tip`.
Button {
    id: button
    property bool primary: false
    property bool danger: false
    property string iconName: ""
    property string tip: ""
    readonly property bool iconOnly: text === "" && iconName !== ""
    readonly property color ink: primary ? theme.accentText : danger ? theme.bad : theme.text
    padding: 8
    leftPadding: iconOnly ? 0 : 14
    rightPadding: iconOnly ? 0 : 14
    implicitHeight: iconOnly ? 30 : 34
    implicitWidth: iconOnly ? 30 : Math.max(72, contentItem.implicitWidth + leftPadding + rightPadding)
    opacity: enabled ? 1 : 0.48
    Accessible.name: text !== "" ? text : tip
    ToolTip.visible: hovered && tip !== ""
    ToolTip.text: tip
    ToolTip.delay: 500
    contentItem: Item {
        implicitWidth: caption.implicitWidth + (glyph.visible ? (caption.text !== "" ? 22 : 16) : 0)
        implicitHeight: Math.max(caption.implicitHeight, 16)
        Row {
            anchors.centerIn: parent
            spacing: 6
            Glyph {
                id: glyph
                anchors.verticalCenter: parent.verticalCenter
                iconName: button.iconName
                ink: button.ink
            }
            Text {
                id: caption
                anchors.verticalCenter: parent.verticalCenter
                visible: text !== ""
                text: button.text
                color: button.ink
                font.pixelSize: 13
                font.weight: Font.DemiBold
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
