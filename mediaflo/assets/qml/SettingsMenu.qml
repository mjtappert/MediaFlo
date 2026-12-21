import QtQuick
import QtQuick.Controls

Item {
    id: root
    objectName: "settingsMenuRoot"
    property string label: ""
    property string key: ""
    property var options: []
    readonly property bool popupOpen: menu.visible
    readonly property real popupX: menu.x
    readonly property real popupY: menu.y
    readonly property real popupHeight: menu.height
    readonly property real popupWidth: menu.width
    signal chosen(string key, int index)
    implicitWidth: button.implicitWidth
    implicitHeight: button.implicitHeight
    opacity: enabled ? 1 : 0.48

    Rectangle {
        id: button
        objectName: "settingsMenuButton"
        implicitWidth: Math.max(108, labelText.implicitWidth + 26)
        implicitHeight: 34
        width: implicitWidth
        height: implicitHeight
        radius: 8 * theme.corner
        color: pointer.containsMouse ? theme.raised : "transparent"
        border.width: 1
        border.color: theme.border
        Text {
            id: labelText
            anchors.centerIn: parent
            text: root.label
            color: theme.text
            font.pixelSize: 12
            font.weight: Font.DemiBold
            elide: Text.ElideRight
        }
        MouseArea {
            id: pointer
            anchors.fill: parent
            enabled: root.enabled
            hoverEnabled: true
            cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
            onClicked: menu.toggle()
        }
    }

    Popup {
        id: menu
        objectName: "settingsMenuPopup"
        parent: Overlay.overlay
        width: Math.min(Overlay.overlay.width, Math.max(button.width, 220,
            Math.min(420, root.options.reduce((largest, option) => Math.max(largest, String(option.label).length * 7 + 24), 0))))
        height: Math.min(menuColumn.implicitHeight + 8, 280)
        padding: 4
        margins: 0
        focus: true

        // Close as soon as the page scrolls or resizes, so the list never floats away from its button.
        property point anchorAt
        property double closedAt: 0
        onOpened: anchorAt = root.mapToItem(Overlay.overlay, 0, 0)
        onClosed: closedAt = Date.now()
        Timer {
            interval: 50
            repeat: true
            running: menu.visible
            onTriggered: {
                const now = root.mapToItem(Overlay.overlay, 0, 0)
                if (Math.abs(now.x - menu.anchorAt.x) > 1 || Math.abs(now.y - menu.anchorAt.y) > 1 || !root.visible)
                    menu.close()
            }
        }

        // A press on the button outside the open list closes it first; that same click must not open it again.
        function toggle() {
            if (visible) close()
            else if (Date.now() - closedAt > 250) open()
        }
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        onAboutToShow: {
            const origin = root.mapToItem(Overlay.overlay, 0, root.height)
            x = Math.max(0, Math.min(origin.x, Overlay.overlay.width - width))
            // Open below the button, or above it (clear of the button) when there is no room below.
            const top = origin.y - root.height
            y = origin.y + height + 2 <= Overlay.overlay.height
                ? origin.y + 2 : Math.max(0, top - height - 2)
        }
        background: Rectangle {
            radius: 8 * theme.corner
            color: theme.raised
            border.color: theme.border
        }
        contentItem: ListView {
            id: menuColumn
            implicitHeight: contentHeight
            clip: true
            model: root.options
            ScrollBar.vertical: MediaScrollBar { id: optionsBar }
            delegate: Item {
                required property var modelData
                width: menuColumn.width - (optionsBar.visible ? optionsBar.implicitWidth : 0)
                height: 34
                Rectangle {
                    anchors.fill: parent
                    radius: 6 * theme.corner
                    color: pointer.containsMouse ? theme.panel : "transparent"
                }
                Text {
                    anchors { left: parent.left; leftMargin: 8; right: parent.right; rightMargin: 8; verticalCenter: parent.verticalCenter }
                    text: modelData.label
                    color: theme.text
                    font.pixelSize: 12
                    elide: Text.ElideRight
                }
                MouseArea {
                    id: pointer
                    anchors.fill: parent
                    hoverEnabled: true
                    onClicked: {
                        menu.close()
                        root.chosen(root.key, modelData.index)
                    }
                }
            }
        }
    }
}
