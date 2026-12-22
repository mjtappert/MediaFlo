import QtQuick

// The move switch, the collection, and Apply; beneath them the status line: the latest message, the progress of a
// task, automation, the write queue, and a summary of the list. `footerBridge.state` mirrors the window's own widgets.
Item {
    id: root
    implicitHeight: 70
    readonly property var s: footerBridge.state

    // A small rounded button in the status line.
    component Chip: Rectangle {
        id: chip
        property var info: ({})
        property string label: info.text || ""
        signal clicked()
        signal hovered(bool inside)
        visible: !!info.visible
        enabled: info.enabled !== false
        implicitWidth: Math.min(chipText.implicitWidth + 20, 360)
        implicitHeight: 22
        radius: theme.corner > 0 ? 11 : 2
        color: chipMouse.containsMouse && enabled ? theme.raised : theme.panel
        border.width: 1
        border.color: theme.border
        opacity: enabled ? 1 : 0.55
        Accessible.role: Accessible.Button
        Accessible.name: label
        Accessible.description: info.tip || ""
        Behavior on color { ColorAnimation { duration: 120 } }
        Text {
            id: chipText
            anchors { fill: parent; leftMargin: 10; rightMargin: 10 }
            verticalAlignment: Text.AlignVCenter
            text: chip.label
            elide: Text.ElideRight
            color: theme.text
            font.pixelSize: 11
        }
        MouseArea {
            id: chipMouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: chip.clicked()
            onContainsMouseChanged: chip.hovered(containsMouse)
        }
        property bool tipped: true
        onHovered: (inside) => { if (tipped) root.hoverTip(chip, inside, info.tip || "") }
    }

    // A slim bar; one with no known length runs a highlight back and forth.
    component Bar: Rectangle {
        id: bar
        property var info: ({})
        signal hovered(bool inside)
        signal clicked()
        visible: !!info.visible
        implicitHeight: 6
        radius: 3
        color: Qt.rgba(theme.muted.r, theme.muted.g, theme.muted.b, 0.25)
        Rectangle {
            id: fill
            height: parent.height
            radius: 3 * theme.corner
            color: theme.accent
            width: bar.info.busy ? parent.width * 0.3 : parent.width * (bar.info.value || 0)
            Behavior on width { enabled: !bar.info.busy; NumberAnimation { duration: 180 } }
            SequentialAnimation on x {
                running: !!bar.info.busy && bar.visible
                loops: Animation.Infinite
                onRunningChanged: if (!running) fill.x = 0
                NumberAnimation { from: 0; to: bar.width * 0.7; duration: 900; easing.type: Easing.InOutQuad }
                NumberAnimation { from: bar.width * 0.7; to: 0; duration: 900; easing.type: Easing.InOutQuad }
            }
        }
        MouseArea {
            id: barMouse
            // A taller target than the bar itself.
            anchors { fill: parent; topMargin: -8; bottomMargin: -8 }
            hoverEnabled: true
            onContainsMouseChanged: bar.hovered(containsMouse)
            onClicked: bar.clicked()
        }
        property bool tipped: true
        onHovered: (inside) => { if (tipped) root.hoverTip(bar, inside, info.tip || "") }
    }

    // Tooltips are the window's own, as a tooltip drawn in QML could not rise above this short panel.
    property Item tipItem: null
    property string tipText: ""
    function hoverTip(item, inside, text) {
        if (inside && text !== "") {
            tipItem = item; tipText = text; tipTimer.restart()
        } else if (tipItem === item || !inside) {
            tipTimer.stop(); tipItem = null; footerBridge.hideTip()
        }
    }
    Timer {
        id: tipTimer
        interval: 500
        onTriggered: if (root.tipItem) { var r = root.rect(root.tipItem); footerBridge.showTip(root.tipText, r[0], r[1], r[2], r[3]) }
    }

    function rect(item) {
        var p = item.mapToItem(null, 0, 0)
        return [p.x, p.y, item.width, item.height]
    }
    function hoverJobs(inside, item) {
        var r = rect(item)
        footerBridge.hoverJobs(inside, r[0], r[1], r[2], r[3])
    }

    Row {
        id: actions
        anchors { left: parent.left; right: parent.right; top: parent.top }
        height: 38
        spacing: 12

        InspectorSwitch {
            id: moveSwitch
            objectName: "moveSwitch"
            visible: !!root.s.move && root.s.move.visible
            anchors.verticalCenter: parent.verticalCenter
            label: root.s.move ? root.s.move.text : ""
            checked: !!root.s.move && root.s.move.checked
            onToggled: (checked) => footerBridge.setMoveFiles(checked)
            HoverHandler { onHoveredChanged: root.hoverTip(parent, hovered, root.s.move ? root.s.move.tip : "") }
        }
        InspectorButton {
            id: collection
            objectName: "collectionButton"
            visible: !!root.s.collection && root.s.collection.visible
            enabled: !!root.s.collection && root.s.collection.enabled
            anchors.verticalCenter: parent.verticalCenter
            implicitHeight: 30
            label: root.s.collection ? root.s.collection.text : ""
            onClicked: { var r = root.rect(collection); footerBridge.openCollections(r[0], r[1], r[2], r[3]) }
            HoverHandler { onHoveredChanged: root.hoverTip(parent, hovered, root.s.collection ? root.s.collection.tip : "") }
        }
    }

    Row {
        anchors { right: parent.right; verticalCenter: actions.verticalCenter }
        spacing: 12
        Text {
            objectName: "applyWarning"
            visible: text !== ""
            text: root.s.warning || ""
            color: theme.red
            font.pixelSize: 12
            anchors.verticalCenter: parent.verticalCenter
        }
        Text {
            objectName: "applyCount"
            visible: text !== ""
            text: root.s.count || ""
            color: theme.muted
            font.pixelSize: 12
            anchors.verticalCenter: parent.verticalCenter
        }
        InspectorButton {
            objectName: "applyButton"
            primary: true
            iconName: "export"
            anchors.verticalCenter: parent.verticalCenter
            label: root.s.apply ? root.s.apply.text : ""
            enabled: !!root.s.apply && root.s.apply.enabled
            onClicked: footerBridge.apply()
            HoverHandler { onHoveredChanged: root.hoverTip(parent, hovered, root.s.apply ? root.s.apply.tip : "") }
        }
    }

    Rectangle {
        id: rule
        anchors { left: parent.left; right: parent.right; top: actions.bottom; topMargin: 6 }
        height: 1
        color: theme.border
        opacity: 0.6
    }

    Item {
        anchors { left: parent.left; right: parent.right; top: rule.bottom; bottom: parent.bottom }

        Text {
            objectName: "statusMessage"
            anchors { left: parent.left; right: status.left; rightMargin: 16; verticalCenter: parent.verticalCenter }
            text: root.s.message || ""
            elide: Text.ElideRight
            color: theme.muted
            font.pixelSize: 12
        }

        Row {
            id: status
            anchors { right: parent.right; verticalCenter: parent.verticalCenter }
            spacing: 10
            Bar {
                objectName: "taskProgress"
                width: 160
                anchors.verticalCenter: parent.verticalCenter
                info: root.s.progress || ({})
            }
            Chip {
                objectName: "cancelChip"
                anchors.verticalCenter: parent.verticalCenter
                info: root.s.cancel || ({})
                onClicked: footerBridge.cancel()
            }
            Chip {
                objectName: "automationChip"
                anchors.verticalCenter: parent.verticalCenter
                info: root.s.automation || ({})
                onClicked: footerBridge.showAutomation()
            }
            Bar {
                id: jobsBar
                objectName: "jobsProgress"
                width: 120
                anchors.verticalCenter: parent.verticalCenter
                info: root.s.jobsProgress || ({})
                // The queue's card shows the details, so no tooltip here.
                tipped: false
                onHovered: (inside) => root.hoverJobs(inside, jobsChip)
                onClicked: { var r = root.rect(jobsChip); footerBridge.openJobs(r[0], r[1], r[2], r[3]) }
            }
            Chip {
                id: jobsChip
                objectName: "jobsChip"
                anchors.verticalCenter: parent.verticalCenter
                info: root.s.jobs || ({})
                tipped: false
                onHovered: (inside) => root.hoverJobs(inside, jobsChip)
                onClicked: { var r = root.rect(jobsChip); footerBridge.openJobs(r[0], r[1], r[2], r[3]) }
            }
            Text {
                objectName: "summary"
                text: root.s.summary || ""
                color: theme.muted
                font.pixelSize: 12
                anchors.verticalCenter: parent.verticalCenter
            }
        }
    }
}
