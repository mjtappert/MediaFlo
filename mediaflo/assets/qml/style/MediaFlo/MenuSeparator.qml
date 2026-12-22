import QtQuick
import QtQuick.Templates as T

T.MenuSeparator {
    id: control
    readonly property bool themed: typeof theme !== "undefined"
    implicitWidth: Math.max(implicitBackgroundWidth + leftInset + rightInset,
                            implicitContentWidth + leftPadding + rightPadding)
    implicitHeight: Math.max(implicitBackgroundHeight + topInset + bottomInset,
                             implicitContentHeight + topPadding + bottomPadding)
    horizontalPadding: 8
    verticalPadding: 4
    contentItem: Rectangle {
        implicitWidth: 188
        implicitHeight: 1
        color: control.themed ? theme.border : control.palette.mid
    }
}
