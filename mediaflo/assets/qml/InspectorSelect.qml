import QtQuick

Item {
    id: root
    property string selected: ""
    property var options: []
    property bool enabled: true
    property int preferredWidth: 180
    signal chosen(string value)
    readonly property string selectedLabel: {
        for (var i = 0; i < options.length; ++i)
            if (options[i].value === selected) return options[i].label
        return ""
    }
    implicitWidth: preferredWidth
    implicitHeight: 36
    z: open ? 20 : 0
    property bool open: false

    Rectangle {
        anchors { left: parent.left; right: parent.right; top: parent.top }
        height: 36
        radius: 8
        color: theme.window
        border.width: root.open ? 1 : 0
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
            text: root.open ? "⌃" : "⌄"
            color: theme.muted
            font.pixelSize: 12
        }
        MouseArea {
            anchors.fill: parent
            enabled: root.enabled
            cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
            onClicked: root.open = !root.open
        }
    }
    Rectangle {
        id: menu
        anchors { top: parent.top; topMargin: 38; left: parent.left; right: parent.right }
        height: root.open ? Math.min(optionsColumn.implicitHeight + 8, 220) : 0
        visible: root.open
        z: 30
        radius: 8
        color: theme.raised
        border.color: theme.border
        clip: true
        Behavior on height { NumberAnimation { duration: 120 } }
        Column {
            id: optionsColumn
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 4 }
            Repeater {
                model: root.options
                delegate: Item {
                    required property var modelData
                    width: optionsColumn.width
                    height: 32
                    Rectangle {
                        anchors.fill: parent
                        radius: 6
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
                        onClicked: { root.chosen(modelData.value); root.open = false }
                    }
                }
            }
        }
    }
}
