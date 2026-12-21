import QtQuick
import QtQuick.Templates as T

// Every tooltip in the QML panels: a soft rounded card in the panel's theme, like the window's own tooltips.
T.ToolTip {
    id: control
    readonly property bool themed: typeof theme !== "undefined"

    x: parent ? (parent.width - implicitWidth) / 2 : 0
    y: -implicitHeight - 6
    implicitWidth: Math.min(implicitContentWidth + leftPadding + rightPadding, 420)
    implicitHeight: implicitContentHeight + topPadding + bottomPadding
    margins: 8
    leftPadding: 10; rightPadding: 10; topPadding: 6; bottomPadding: 6
    closePolicy: T.Popup.CloseOnEscape | T.Popup.CloseOnPressOutsideParent | T.Popup.CloseOnReleaseOutsideParent

    enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 120 } }
    exit: Transition { NumberAnimation { property: "opacity"; from: 1; to: 0; duration: 90 } }

    contentItem: Text {
        text: control.text
        font.pixelSize: 12
        wrapMode: Text.Wrap
        color: control.themed ? theme.text : control.palette.toolTipText
    }

    background: Rectangle {
        radius: 8 * theme.corner
        color: control.themed ? Qt.tint(theme.raised, Qt.rgba(theme.text.r, theme.text.g, theme.text.b, 0.03)) : control.palette.toolTipBase
        border.width: 1
        border.color: control.themed ? theme.border : control.palette.mid
    }
}
