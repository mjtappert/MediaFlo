import QtQuick
import QtQuick.Controls
import QtQuick.Templates as T

T.MenuItem {
    id: control
    hoverEnabled: true
    readonly property bool themed: typeof theme !== "undefined"
    // The key that runs it, shown on the right, and a longer description shown while the pointer is on it.
    property string shortcutText: ""
    property string tip: ""
    // Small art before the text: one of icons.py's icons, or a logo for light and dark themes, in a column
    // `leadWidth` wide that the menu keeps the same for all its entries.
    property string iconName: ""
    property string logoLight: ""
    property string logoDark: ""
    property real leadWidth: 0
    // Room before the art for the check of a checkable entry, so the two never overlap.
    property real checkWidth: 0
    readonly property string logo: themed && theme.dark ? logoDark : logoLight
    readonly property color ink: !enabled ? (themed ? theme.muted : palette.placeholderText)
                                          : themed ? theme.text : palette.text

    implicitWidth: Math.max(implicitBackgroundWidth + leftInset + rightInset,
                            implicitContentWidth + leftPadding + rightPadding)
    implicitHeight: Math.max(implicitBackgroundHeight + topInset + bottomInset,
                             implicitContentHeight + topPadding + bottomPadding)
    leftPadding: leadWidth > 0 ? 10 + checkWidth + leadWidth + 8 : 30
    rightPadding: subMenu ? 28 : 12
    topPadding: 6
    bottomPadding: 6
    spacing: 24
    opacity: enabled ? 1 : 0.6

    contentItem: Item {
        implicitWidth: label.implicitWidth + (shortcut.visible ? control.spacing + shortcut.implicitWidth : 0)
        implicitHeight: Math.max(label.implicitHeight, 16)
        Text {
            id: label
            anchors.left: parent.left
            anchors.right: shortcut.visible ? shortcut.left : parent.right
            anchors.rightMargin: shortcut.visible ? control.spacing : 0
            anchors.verticalCenter: parent.verticalCenter
            text: control.text
            color: control.ink
            font.pixelSize: 13
            elide: Text.ElideRight
        }
        Text {
            id: shortcut
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            visible: text !== ""
            text: control.shortcutText
            color: control.themed ? theme.muted : control.palette.placeholderText
            font.pixelSize: 12
        }
    }

    Image {
        id: art
        x: 10 + control.checkWidth + (control.leadWidth - width) / 2
        y: (control.height - height) / 2
        visible: source != ""
        opacity: control.enabled ? 1 : 0.6
        source: control.logo !== "" ? control.logo
                : control.iconName !== "" && typeof icons !== "undefined" && icons[control.iconName]
                  ? "data:image/svg+xml;utf8," + encodeURIComponent(icons[control.iconName].replace("COLOR", String(control.ink)))
                  : ""
        // `control` is null for a moment while a closed menu is taken down.
        readonly property real fit: control && implicitHeight > 0 ? Math.min(control.leadWidth / implicitWidth, (control.logo !== "" ? 9 : 12) / implicitHeight) : 0
        width: control.logo !== "" ? implicitWidth * fit : 12
        height: control.logo !== "" ? implicitHeight * fit : 12
        sourceSize: control.logo !== "" ? Qt.size(0, 40) : Qt.size(24, 24)
        fillMode: Image.PreserveAspectFit
        smooth: true
        mipmap: true
    }

    indicator: Text {
        x: 10
        y: control.topPadding + (control.availableHeight - height) / 2
        visible: control.checkable && control.checked
        text: "\u2713"
        color: control.themed ? theme.accent : control.palette.highlight
        font.pixelSize: 13
        font.bold: true
    }

    arrow: Text {
        x: control.width - width - 10
        y: control.topPadding + (control.availableHeight - height) / 2
        visible: control.subMenu
        text: "\u203a"
        color: control.ink
        font.pixelSize: 16
    }

    background: Rectangle {
        implicitWidth: 200
        implicitHeight: 28
        radius: 6 * (control.themed ? theme.corner : 1)
        color: control.themed ? theme.selected : control.palette.highlight
        visible: control.enabled && (control.down || control.highlighted)
    }

    ToolTip {
        popupType: T.Popup.Item
        visible: control.tip !== "" && control.hovered
        delay: 600
        text: control.tip
        x: control.width + 6
        y: 0
    }
}
