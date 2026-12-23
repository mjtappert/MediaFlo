import QtQuick
import QtQuick.Controls

Item {
    id: root
    property string selected: ""
    property var options: []
    property int preferredWidth: 180
    signal chosen(string value)
    readonly property string selectedLabel: {
        for (var i = 0; i < options.length; ++i)
            if (options[i].value === selected) return options[i].label
        return ""
    }
    implicitWidth: preferredWidth
    implicitHeight: 36

    Rectangle {
        anchors { left: parent.left; right: parent.right; top: parent.top }
        height: 36
        radius: 8 * theme.corner
        color: theme.window
        border.width: menu.visible ? 1 : 0
        border.color: theme.accent
        Text {
            anchors { left: parent.left; leftMargin: 10; right: chevron.left; rightMargin: 6; verticalCenter: parent.verticalCenter }
            text: root.selectedLabel
            color: theme.text
            font.pixelSize: 12
            elide: Text.ElideRight
        }
        Text {
            id: chevron
            anchors { right: parent.right; rightMargin: 10; verticalCenter: parent.verticalCenter }
            text: menu.visible ? "⌃" : "⌄"
            color: theme.muted
            font.pixelSize: 12
        }
        MouseArea {
            anchors.fill: parent
            enabled: root.enabled
            cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
            onClicked: menu.toggle()
        }
    }
    Popup {
        id: menu
        parent: Overlay.overlay
        width: Math.min(Overlay.overlay ? Overlay.overlay.width : 0, Math.max(root.width, 220,
            Math.min(420, root.options.reduce((largest, option) => Math.max(largest, String(option.label).length * 7 + 24), 0))))
        height: optionsColumn.implicitHeight + topPadding + bottomPadding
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
        contentItem: Column {
            id: optionsColumn
            Repeater {
                model: root.options
                delegate: Item {
                    required property var modelData
                    objectName: "selectOption_" + modelData.value
                    width: optionsColumn.width
                    height: 32
                    Rectangle {
                        anchors.fill: parent
                        radius: 6 * theme.corner
                        color: modelData.value === root.selected ? theme.selected : (mouse.containsMouse ? theme.panel : "transparent")
                    }
                    Text {
                        anchors { left: parent.left; leftMargin: 8; right: parent.right; rightMargin: 8; verticalCenter: parent.verticalCenter }
                        text: modelData.label
                        color: theme.text
                        font.pixelSize: 12
                        elide: Text.ElideRight
                    }
                    MouseArea {
                        id: mouse
                        anchors.fill: parent
                        hoverEnabled: true
                        onClicked: {
                            menu.close()
                            root.chosen(modelData.value)
                        }
                    }
                }
            }
        }
    }
}
