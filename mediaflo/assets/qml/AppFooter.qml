import QtQuick
import QtQuick.Layouts

// The move switch, the collection, and Apply; beneath them the status line: the latest message, the progress of a
// task, automation, the write queue, and a summary of the list. `footerBridge.state` mirrors the window's own widgets.
Item {
    id: root
    implicitHeight: 70 + activity.height
    readonly property var s: footerBridge.state

    // A small rounded button in the status line.
    component Chip: Rectangle {
        id: chip
        property var info: ({})
        property var progress: ({})
        property string label: info.text || ""
        readonly property real barWidth: progress.visible ? Math.min(64, Math.max(0, width - 95)) : 0
        signal clicked()
        signal hovered(bool inside)
        visible: !!info.visible
        enabled: info.enabled !== false
        implicitWidth: Math.min(chipText.implicitWidth + (progress.visible ? 92 : 20), 360)
        implicitHeight: 22
        radius: theme.corner > 0 ? 11 : 2
        color: chipMouse.containsMouse && enabled ? theme.raised : theme.panel
        border.width: 1
        border.color: activeFocus ? theme.accent : theme.border
        opacity: enabled ? 1 : 0.55
        Accessible.role: Accessible.Button
        Accessible.name: label
        Accessible.description: info.tip || ""
        Accessible.onPressAction: clicked()
        Keys.onSpacePressed: clicked()
        Keys.onReturnPressed: clicked()
        Behavior on color { ColorAnimation { duration: 120 } }
        Text {
            id: chipText
            anchors { fill: parent; leftMargin: 10; rightMargin: chip.barWidth > 0 ? chip.barWidth + 18 : 10 }
            verticalAlignment: Text.AlignVCenter
            text: chip.label
            elide: Text.ElideRight
            color: theme.text
            font.pixelSize: 11
        }
        MediaProgressBar {
            objectName: chip.progress.objectName || ""
            anchors { right: parent.right; rightMargin: 10; verticalCenter: parent.verticalCenter }
            width: chip.barWidth
            visible: width > 0
            value: chip.progress.value || 0
            indeterminate: !!chip.progress.busy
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
    component Bar: MediaProgressBar {
        id: bar
        property var info: ({})
        signal pointed(bool inside)
        signal clicked()
        visible: !!info.visible
        value: bar.info.value || 0
        indeterminate: !!bar.info.busy
        MouseArea {
            id: barMouse
            // A taller target than the bar itself.
            anchors { fill: parent; topMargin: -8; bottomMargin: -8 }
            hoverEnabled: true
            onContainsMouseChanged: bar.pointed(containsMouse)
            onClicked: bar.clicked()
        }
        property bool tipped: true
        onPointed: (inside) => { if (tipped) root.hoverTip(bar, inside, info.tip || "") }
    }

    component ActivityRow: Rectangle {
        default property alias controls: row.data
        width: activity.width
        height: 28
        radius: 6 * theme.corner
        color: theme.panel
        border.color: theme.border
        RowLayout {
            id: row
            anchors { fill: parent; leftMargin: 8; rightMargin: 8 }
            spacing: 8
        }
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

    RowLayout {
        id: status
        anchors { left: parent.left; right: parent.right; top: rule.bottom }
        height: 25
        spacing: 8

        Repeater {
            model: (root.s.plugins || []).length
            Chip {
                id: pluginPill
                objectName: "pluginProgressPill"
                activeFocusOnTab: true
                required property int index
                readonly property var job: (root.s.plugins || [])[index] || ({})
                Layout.minimumWidth: 0
                Layout.maximumWidth: status.width * 0.45 / Math.max(1, (root.s.plugins || []).length)
                info: ({visible: job.visible, text: job.title ? job.title + " · " + job.detail : "", tip: job.tip})
                progress: job
                tipped: false
                onHovered: (inside) => { var r = root.rect(pluginPill); footerBridge.hoverPlugins(inside, r[0], r[1], r[2], r[3]) }
                onClicked: {
                    var r = root.rect(pluginPill)
                    footerBridge.openPlugins(r[0], r[1], r[2], r[3])
                }
            }
        }

        Text {
            objectName: "statusMessage"
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            text: root.s.message || ""
            elide: Text.ElideRight
            color: theme.muted
            font.pixelSize: 12
        }

        Chip {
            objectName: "automationChip"
            Layout.minimumWidth: 0
            Layout.maximumWidth: status.width * 0.36
            info: root.s.automation || ({})
            progress: Object.assign({objectName: "automationProgress"}, root.s.automationProgress)
            onClicked: footerBridge.showAutomation()
        }
        Text {
            objectName: "summary"
            Layout.minimumWidth: 0
            Layout.maximumWidth: status.width * 0.30
            visible: text !== ""
            text: root.s.summary || ""
            elide: Text.ElideRight
            color: theme.muted
            font.pixelSize: 12
        }
    }

    Flickable {
        id: activity
        anchors { left: parent.left; right: parent.right; top: status.bottom }
        height: Math.min(lanes.implicitHeight, 128)
        contentWidth: width
        contentHeight: lanes.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        FastWheel { flickable: activity; enabled: activity.contentHeight > activity.height }

        Column {
            id: lanes
            spacing: 4

            ActivityRow {
                visible: !!root.s.progress?.visible || !!root.s.cancel?.visible
                Text {
                    Layout.fillWidth: true
                    text: root.s.taskLabel || ""
                    color: theme.text
                    elide: Text.ElideRight
                    font.pixelSize: 12
                }
                Bar {
                    objectName: "taskProgress"
                    Layout.preferredWidth: 120
                    info: root.s.progress || ({})
                }
                Chip {
                    objectName: "cancelChip"
                    info: root.s.cancel || ({})
                    onClicked: footerBridge.cancel()
                }
            }

            ActivityRow {
                visible: !!root.s.jobs && root.s.jobs.visible
                Chip {
                    id: jobsChip
                    objectName: "jobsChip"
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    info: root.s.jobs || ({})
                    tipped: false
                    onHovered: (inside) => root.hoverJobs(inside, jobsChip)
                    onClicked: { var r = root.rect(jobsChip); footerBridge.openJobs(r[0], r[1], r[2], r[3]) }
                }
                Bar {
                    objectName: "jobsProgress"
                    Layout.preferredWidth: 120
                    info: root.s.jobsProgress || ({})
                    tipped: false
                    onPointed: (inside) => root.hoverJobs(inside, jobsChip)
                    onClicked: { var r = root.rect(jobsChip); footerBridge.openJobs(r[0], r[1], r[2], r[3]) }
                }
            }
        }
    }
}
