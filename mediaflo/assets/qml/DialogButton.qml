import QtQuick
import QtQuick.Controls

// The push button every QML dialog uses: outlined, or filled with the accent when `primary`.
Button {
    id: button
    property string tip: ""
    property bool primary: false
    property bool danger: false
    // A line icon from mediaflo/icons.py shown before the text, such as "export" or "edit".
    property string iconName: ""
    padding: 8
    leftPadding: 14
    rightPadding: 14
    implicitHeight: 34
    opacity: enabled ? 1 : 0.48
    Accessible.name: text
    ToolTip.visible: hovered && tip !== ""
    ToolTip.text: tip
    ToolTip.delay: 500
    Keys.onReturnPressed: clicked()
    Keys.onEnterPressed: clicked()
    contentItem: Item {
        implicitWidth: label.implicitWidth + (button.iconName !== "" ? 22 : 0)
        implicitHeight: label.implicitHeight
        Row {
            id: content
            anchors.centerIn: parent
            spacing: 6
            ButtonIcon {
                anchors.verticalCenter: parent.verticalCenter
                name: button.iconName
                color: label.color
            }
            Text {
                id: label
                anchors.verticalCenter: parent.verticalCenter
                width: Math.min(implicitWidth, button.availableWidth - (button.iconName !== "" ? 22 : 0))
                text: button.text
                color: button.primary ? theme.accentText : button.danger ? theme.red : theme.text
                font.pixelSize: 13
                font.weight: Font.DemiBold
                elide: Text.ElideRight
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
