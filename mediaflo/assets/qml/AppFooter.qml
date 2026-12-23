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
        // Where applied files go, beside the switch, when an upload plugin is installed. Drawn like the collection
        // button beside it; a server gets a small badge naming the protocol in its own color, so it is never mistaken
        // for a folder on this computer.
        Rectangle {
            id: target
            objectName: "moveTarget"
            readonly property var info: root.s.target || ({})
            readonly property bool remote: !!info.remote
            readonly property color tone: remote ? theme.remote : theme.text
            readonly property bool active: !!root.s.move && root.s.move.checked
            visible: !!info.visible && moveSwitch.visible && room >= 96
            anchors.verticalCenter: parent.verticalCenter
            // Its full width, or what is left beside the switch, the collection button, and the Apply group, so a
            // narrow window elides the address instead of overlapping.
            readonly property real natural: Math.min((remote ? badge.width : targetIcon.width) + 6
                                                     + Math.min(targetText.implicitWidth, 360) + 26, 460)
            readonly property real room: applyGroup.x - 16 - (moveSwitch.visible ? moveSwitch.width + actions.spacing : 0)
                                         - (collection.visible ? collection.width + actions.spacing : 0)
            implicitWidth: Math.max(96, Math.min(natural, room))
            implicitHeight: 30
            radius: 8 * theme.corner
            color: targetMouse.containsMouse ? theme.raised : "transparent"
            border.width: 1
            border.color: theme.border
            opacity: active ? 1 : 0.5
            Accessible.role: Accessible.Button
            Accessible.name: (remote ? (info.kind || "") + " " : "") + (info.text || "")
            Accessible.description: info.tip || ""
            Accessible.onPressAction: openMenu()
            function openMenu() { var r = root.rect(target); footerBridge.openTargets(r[0], r[1], r[2], r[3]) }
            Row {
                id: targetRow
                anchors { left: parent.left; leftMargin: 13; verticalCenter: parent.verticalCenter }
                spacing: 6
                ButtonIcon {
                    id: targetIcon
                    visible: !target.remote
                    anchors.verticalCenter: parent.verticalCenter
                    name: "folder"
                    color: theme.text
                }
                Rectangle {
                    id: badge
                    objectName: "moveTargetBadge"
                    visible: target.remote
                    anchors.verticalCenter: parent.verticalCenter
                    width: badgeText.implicitWidth + 12
                    height: 16
                    radius: 4 * theme.corner
                    color: Qt.rgba(target.tone.r, target.tone.g, target.tone.b, 0.16)
                    Text {
                        id: badgeText
                        anchors.centerIn: parent
                        text: target.info.kind || ""
                        color: target.tone
                        font.pixelSize: 9
                        font.weight: Font.Bold
                        font.letterSpacing: 0.6
                    }
                }
                Text {
                    id: targetText
                    objectName: "moveTargetText"
                    anchors.verticalCenter: parent.verticalCenter
                    width: Math.max(0, Math.min(implicitWidth, 360, target.width - 26 - 6
                                                - (target.remote ? badge.width : targetIcon.width)))
                    text: (target.info.text || "") + " \u25be"
                    elide: Text.ElideMiddle
                    color: target.info.ready === false ? theme.orange : theme.text
                    font.pixelSize: 13
                    font.weight: Font.Medium
                }
            }
            MouseArea {
                id: targetMouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: target.openMenu()
                onContainsMouseChanged: root.hoverTip(target, containsMouse, target.info.tip || "")
            }
        }
        InspectorButton {
            id: collection
            objectName: "collectionButton"
            // Left out when it can't fit beside the switch, a readable target, and the Apply group: where files go
            // matters more.
            visible: !!root.s.collection && root.s.collection.visible
                     && applyGroup.x - 16 - (moveSwitch.visible ? moveSwitch.width + actions.spacing : 0)
                        - (target.info.visible && moveSwitch.visible ? 160 + actions.spacing : 0) >= implicitWidth
            enabled: !!root.s.collection && root.s.collection.enabled
            anchors.verticalCenter: parent.verticalCenter
            implicitHeight: 30
            label: root.s.collection ? root.s.collection.text : ""
            onClicked: { var r = root.rect(collection); footerBridge.openCollections(r[0], r[1], r[2], r[3]) }
            HoverHandler { onHoveredChanged: root.hoverTip(parent, hovered, root.s.collection ? root.s.collection.tip : "") }
        }
    }

    Row {
        id: applyGroup
        // The count also shows in the status line below, so it is the first thing to go when the footer is narrow.
        readonly property real leftNeeds: (moveSwitch.visible ? moveSwitch.width + 12 : 0) + (target.visible ? 180 + 12 : 0)
                                          + (collection.visible ? collection.width + 12 : 0) + 16
        readonly property bool roomy: root.width - leftNeeds - applyButton.width - 12
                                      >= (applyWarning.text ? applyWarning.implicitWidth + 12 : 0)
                                         + (applyCount.text ? applyCount.implicitWidth + 12 : 0)
        anchors { right: parent.right; verticalCenter: actions.verticalCenter }
        spacing: 12
        Text {
            id: applyWarning
            objectName: "applyWarning"
            visible: text !== "" && (applyGroup.roomy || root.width - applyGroup.leftNeeds - applyButton.width - 24 >= implicitWidth)
            text: root.s.warning || ""
            color: theme.red
            font.pixelSize: 12
            anchors.verticalCenter: parent.verticalCenter
        }
        Text {
            id: applyCount
            objectName: "applyCount"
            visible: text !== "" && applyGroup.roomy
            text: root.s.count || ""
            color: theme.muted
            font.pixelSize: 12
            anchors.verticalCenter: parent.verticalCenter
        }
        InspectorButton {
            id: applyButton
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
