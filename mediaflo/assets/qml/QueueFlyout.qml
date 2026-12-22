import QtQuick
import QtQuick.Controls

Button {
    id: card
    objectName: "queueFlyoutCard"
    property var s: jobsFlyout.state
    implicitWidth: 360
    implicitHeight: content.implicitHeight + topPadding + bottomPadding
    leftPadding: 16
    rightPadding: 16
    topPadding: 14
    bottomPadding: 12
    padding: 0
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    Accessible.name: s.title || ""
    Accessible.description: s.waitingVisible ? (s.waiting || "") : (s.optionsText || "")
    background: Rectangle {
        color: card.hovered ? theme.raised : theme.panel
        border.color: theme.border
        border.width: 1
        radius: theme.corner > 0 ? 10 : 2
        Behavior on color { ColorAnimation { duration: 120 } }
    }
    onClicked: jobsFlyout.openMenu()

    contentItem: Column {
        id: content
        spacing: 6

        Text {
            objectName: "flyoutTitle"
            width: parent.width
            text: card.s.title || ""
            color: theme.text
            font.pixelSize: 14
            font.weight: Font.DemiBold
            wrapMode: Text.Wrap
        }
        Text {
            objectName: "flyoutFile"
            visible: !!card.s.fileVisible
            width: parent.width
            text: card.s.file || ""
            color: theme.text
            font.weight: Font.DemiBold
            elide: Text.ElideMiddle
            ToolTip.visible: fileHover.hovered && !!card.s.fileTooltip
            ToolTip.text: card.s.fileTooltip || ""
            ToolTip.delay: 500
            HoverHandler { id: fileHover }
        }
        Row {
            visible: !!card.s.fileVisible
            width: parent.width
            spacing: 12
            Text {
                objectName: "flyoutFileCount"
                width: parent.width - fileState.implicitWidth - parent.spacing
                text: card.s.fileCount || ""
                color: theme.muted
                font.pixelSize: 11
                elide: Text.ElideRight
            }
            Text {
                id: fileState
                objectName: "flyoutFileState"
                text: card.s.fileState || ""
                color: theme.muted
                font.pixelSize: 11
            }
        }
        Text {
            objectName: "flyoutTransfer"
            visible: !!card.s.transferVisible
            width: parent.width
            text: card.s.transfer || ""
            color: theme.muted
            font.pixelSize: 11
            elide: Text.ElideRight
            ToolTip.visible: transferHover.hovered && text !== ""
            ToolTip.text: text
            ToolTip.delay: 500
            HoverHandler { id: transferHover }
        }
        ProgressLine {
            objectName: "flyoutFileProgress"
            visible: !!card.s.fileProgressVisible
            value: card.s.fileProgress || 0
        }
        Row {
            visible: !!card.s.hasJob
            width: parent.width
            spacing: 12
            Text {
                text: card.s.jobName || ""
                color: theme.muted
                font.pixelSize: 11
            }
            Text {
                objectName: "flyoutJobPercent"
                text: card.s.jobPercent || ""
                color: theme.muted
                font.pixelSize: 11
            }
        }
        ProgressLine {
            objectName: "flyoutJobProgress"
            visible: !!card.s.hasJob
            value: card.s.jobProgress || 0
            busy: !!card.s.jobBusy
        }
        Row {
            visible: !!card.s.hasJob
            width: parent.width
            spacing: 12
            Text {
                objectName: "flyoutElapsed"
                width: parent.width - flyoutLeft.implicitWidth - parent.spacing
                text: card.s.elapsed || ""
                color: theme.muted
                font.pixelSize: 11
                elide: Text.ElideRight
            }
            Text {
                id: flyoutLeft
                objectName: "flyoutLeft"
                text: card.s.left || ""
                color: theme.muted
                font.pixelSize: 11
            }
        }
        Text {
            objectName: "flyoutStopping"
            visible: !!card.s.stopping
            width: parent.width
            text: card.s.stoppingText || ""
            color: theme.orange
            font.pixelSize: 11
            wrapMode: Text.Wrap
        }
        Rectangle {
            visible: !!card.s.waitingVisible
            width: parent.width
            height: 1
            color: theme.border
        }
        Text {
            objectName: "flyoutWaitingTitle"
            visible: !!card.s.waitingVisible
            text: card.s.waitingTitle || ""
            color: theme.muted
            font.pixelSize: 10
            font.weight: Font.DemiBold
            font.letterSpacing: 1
        }
        Text {
            objectName: "flyoutWaiting"
            visible: !!card.s.waitingVisible
            width: parent.width
            text: card.s.waiting || ""
            color: theme.text
            font.pixelSize: 11
            wrapMode: Text.Wrap
        }
        Rectangle {
            width: parent.width
            height: 1
            color: theme.border
        }
        Text {
            text: card.s.optionsText || ""
            color: theme.muted
            font.pixelSize: 10
        }
    }

    component ProgressLine: Rectangle {
        id: line
        property real value: 0
        property bool busy: false
        implicitHeight: 6
        height: 6
        radius: 3
        color: Qt.rgba(theme.muted.r, theme.muted.g, theme.muted.b, 0.25)
        clip: true

        Rectangle {
            id: fill
            width: line.busy ? line.width * 0.3 : line.width * Math.max(0, Math.min(1, line.value))
            height: parent.height
            radius: 3
            color: theme.accent
            Behavior on width { enabled: !line.busy; NumberAnimation { duration: 180 } }
            SequentialAnimation on x {
                running: line.busy && line.visible
                loops: Animation.Infinite
                NumberAnimation { from: 0; to: line.width * 0.7; duration: 900; easing.type: Easing.InOutQuad }
                NumberAnimation { from: line.width * 0.7; to: 0; duration: 900; easing.type: Easing.InOutQuad }
            }
        }
    }
}
