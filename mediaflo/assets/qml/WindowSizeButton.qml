import QtQuick
import QtQuick.Controls

// The window size button plugin windows have, at the top right: a menu of Small, Standard, Large, Maximize, and Full
// screen. The dialog provides setWindowSize and state.windowSize and state.windowSizes (window_sizes.WindowSizes).
Rectangle {
    id: root
    objectName: "windowSizeButton"
    property string tip: ""
    readonly property bool filled: dialog.state.fullScreen === true || dialog.state.maximized === true
    implicitWidth: 30
    implicitHeight: 30
    radius: 7 * theme.corner
    color: mouse.containsMouse || sizes.visible ? theme.raised : "transparent"
    border.color: theme.border
    Accessible.role: Accessible.ButtonMenu
    Accessible.name: tip
    Accessible.onPressAction: sizes.visible ? sizes.close() : sizes.open()

    ButtonIcon {
        anchors.centerIn: parent
        width: 14
        height: 14
        sourceSize: Qt.size(14, 14)
        name: root.filled ? "collapse" : "expand"
        color: mouse.containsMouse || sizes.visible ? theme.text : theme.muted
    }
    MouseArea {
        id: mouse
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: sizes.visible ? sizes.close() : sizes.open()
    }
    ToolTip.visible: mouse.containsMouse && !sizes.visible && tip !== ""
    ToolTip.text: tip
    ToolTip.delay: 500

    Menu {
        id: sizes
        objectName: "windowSizeMenu"
        y: root.height + 4
        x: root.width - width
        Repeater {
            model: dialog.state.windowSizes || []
            delegate: MenuItem {
                required property var modelData
                objectName: "windowSize_" + modelData.value
                text: modelData.label
                shortcutText: modelData.shortcut || ""
                checkable: true
                checked: dialog.state.windowSize === modelData.value
                onTriggered: dialog.setWindowSize(modelData.value)
            }
        }
    }
}
