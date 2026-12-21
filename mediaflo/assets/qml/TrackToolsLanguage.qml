import QtQuick
import QtQuick.Controls

// A language picker for the track dialogs: type a three-letter code or part of a name to narrow the list that
// opens under the field, or pick from the list. `options` holds {code, label}; `edited` reports the new text.
Item {
    id: root
    property string text: ""
    property var options: []
    property bool invalid: false
    property string accessibleName: ""
    property string noMatchText: ""
    property string showText: ""
    property string filter: ""
    readonly property alias popupOpen: menu.visible
    readonly property alias field: input
    readonly property var matches: {
        const typed = filter.trim().toLowerCase()
        if (typed === "")
            return options
        return options.filter(option => option.label.toLowerCase().indexOf(typed) >= 0 || option.code.indexOf(typed) === 0)
    }
    signal edited(string text)
    signal submitted()
    implicitWidth: 240
    implicitHeight: 34
    activeFocusOnTab: false

    function choose(label) {
        menu.close()
        filter = ""
        root.edited(label)
    }
    function openList() {
        if (menu.visible)
            return
        menu.open()
    }

    Rectangle {
        anchors.fill: parent
        radius: 8 * theme.corner
        color: theme.window
        border.width: 1
        border.color: root.invalid ? theme.red : input.activeFocus || menu.visible ? theme.accent : theme.border
        TextInput {
            id: input
            objectName: "languageInput"
            anchors { left: parent.left; leftMargin: 10; right: chevron.left; rightMargin: 4; top: parent.top; bottom: parent.bottom }
            text: root.text
            color: theme.text
            font.pixelSize: 13
            verticalAlignment: TextInput.AlignVCenter
            selectByMouse: true
            clip: true
            activeFocusOnTab: true
            Accessible.role: Accessible.ComboBox
            Accessible.name: root.accessibleName
            onActiveFocusChanged: if (activeFocus) selectAll()
            onTextEdited: {
                root.filter = text
                root.edited(text)
                root.openList()
                list.currentIndex = root.matches.length > 0 ? 0 : -1
            }
            Keys.onShortcutOverride: event => event.accepted = event.key === Qt.Key_Escape && menu.visible
            Keys.onEscapePressed: menu.close()
            Keys.onDownPressed: {
                if (!menu.visible) root.openList()
                else list.currentIndex = Math.min(list.count - 1, list.currentIndex + 1)
            }
            Keys.onUpPressed: if (menu.visible) list.currentIndex = Math.max(0, list.currentIndex - 1)
            Keys.onReturnPressed: event => {
                if (menu.visible && list.currentIndex >= 0) root.choose(root.matches[list.currentIndex].label)
                else root.submitted()
            }
            Keys.onEnterPressed: event => {
                if (menu.visible && list.currentIndex >= 0) root.choose(root.matches[list.currentIndex].label)
                else root.submitted()
            }
        }
        Text {
            id: chevron
            anchors { right: parent.right; top: parent.top; bottom: parent.bottom }
            width: 30
            text: menu.visible ? "⌃" : "⌄"
            color: theme.muted
            font.pixelSize: 13
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            Accessible.role: Accessible.Button
            Accessible.name: root.showText
            MouseArea {
                anchors.fill: parent
                cursorShape: Qt.PointingHandCursor
                onClicked: {
                    input.forceActiveFocus()
                    menu.toggle()
                }
            }
        }
    }

    Popup {
        id: menu
        objectName: "languagePopup"
        parent: Overlay.overlay
        width: Math.min(Overlay.overlay.width, Math.max(root.width, 260,
            Math.min(420, root.options.reduce((largest, option) => Math.max(largest, String(option.label).length * 7 + 24), 0))))
        readonly property real naturalHeight: Math.min(Math.max(list.contentHeight, 32) + 8, 300)
        property real room: 300
        height: Math.min(naturalHeight, room)
        padding: 4
        margins: 0
        // The typing stays in the field, so the list never takes the keyboard focus.
        focus: false
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside

        // Close as soon as the page scrolls or resizes, so the list never floats away from its field.
        property point anchorAt
        property double closedAt: 0
        onOpened: anchorAt = root.mapToItem(Overlay.overlay, 0, 0)
        onClosed: { closedAt = Date.now(); root.filter = "" }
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
        // A press on the chevron outside the open list closes it first; that same click must not open it again.
        function toggle() {
            if (visible) close()
            else if (Date.now() - closedAt > 250) open()
        }
        onAboutToShow: {
            const origin = root.mapToItem(Overlay.overlay, 0, root.height)
            x = Math.max(0, Math.min(origin.x, Overlay.overlay.width - width))
            // Open below the field, or above it (clear of the field) when there is more room there; never over it.
            const top = origin.y - root.height
            const below = Overlay.overlay.height - origin.y - 8
            const above = top - 8
            const downward = naturalHeight <= below || below >= above
            room = Math.max(80, downward ? below : above)
            y = downward ? origin.y + 2 : top - Math.min(naturalHeight, room) - 2
            if (root.filter === "") {
                list.currentIndex = root.options.findIndex(option => option.label === root.text)
                list.positionViewAtIndex(Math.max(0, list.currentIndex), ListView.Center)
            }
        }
        background: Rectangle {
            radius: 8 * theme.corner
            color: theme.raised
            border.color: theme.border
        }
        contentItem: ListView {
            id: list
            objectName: "languageList"
            clip: true
            model: root.matches
            boundsBehavior: Flickable.StopAtBounds
            highlightMoveDuration: 0
            ScrollBar.vertical: MediaScrollBar { id: listBar }
            FastWheel { flickable: list }
            delegate: Item {
                id: option
                required property var modelData
                required property int index
                width: list.width - (listBar.visible ? listBar.implicitWidth : 0)
                height: 32
                Rectangle {
                    anchors.fill: parent
                    radius: 6 * theme.corner
                    color: option.index === list.currentIndex ? theme.selected : pointer.containsMouse ? theme.panel : "transparent"
                }
                Text {
                    anchors { left: parent.left; leftMargin: 8; right: parent.right; rightMargin: 8; verticalCenter: parent.verticalCenter }
                    text: option.modelData.label
                    color: theme.text
                    font.pixelSize: 13
                    elide: Text.ElideRight
                }
                MouseArea {
                    id: pointer
                    anchors.fill: parent
                    hoverEnabled: true
                    onClicked: root.choose(option.modelData.label)
                }
            }
            Text {
                anchors.centerIn: parent
                visible: list.count === 0
                text: root.noMatchText
                color: theme.muted
                font.pixelSize: 12
            }
        }
    }
}
