import QtQuick
import QtQuick.Controls

// The card over a busy plugin's status-line pill: for each plugin, its current file, progress, time spent,
// time left, and frames per second.
Button {
    id: card
    objectName: "pluginFlyoutCard"
    property var s: pluginFlyout.state
    readonly property var plugins: s.plugins || []
    implicitWidth: 360
    implicitHeight: content.implicitHeight + topPadding + bottomPadding
    leftPadding: 16
    rightPadding: 16
    topPadding: 14
    bottomPadding: 12
    padding: 0
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    Accessible.name: plugins.length ? plugins[0].title : ""
    Accessible.description: s.optionsText || ""
    background: Rectangle {
        color: card.hovered ? theme.raised : theme.panel
        border.color: theme.border
        border.width: 1
        radius: theme.corner > 0 ? 10 : 2
        Behavior on color { ColorAnimation { duration: 120 } }
    }
    onClicked: pluginFlyout.openControls()

    contentItem: Column {
        id: content
        spacing: 10

        Repeater {
            model: card.plugins
            Column {
                id: job
                required property var modelData
                required property int index
                width: content.width
                spacing: 6

                Rectangle {
                    visible: job.index > 0
                    width: parent.width
                    height: 1
                    color: theme.border
                }
                Row {
                    width: parent.width
                    spacing: 8
                    ButtonIcon {
                        id: pluginIcon
                        objectName: "pluginFlyoutIcon"
                        name: job.modelData.icon || ""
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    Text {
                        objectName: "pluginFlyoutTitle"
                        width: parent.width - (pluginIcon.visible ? pluginIcon.width + parent.spacing : 0)
                        anchors.verticalCenter: parent.verticalCenter
                        text: job.modelData.title || ""
                        color: theme.text
                        font.pixelSize: 14
                        font.weight: Font.DemiBold
                        elide: Text.ElideRight
                    }
                }
                Text {
                    objectName: "pluginFlyoutFile"
                    visible: text !== ""
                    width: parent.width
                    text: job.modelData.file || ""
                    color: theme.text
                    font.weight: Font.DemiBold
                    elide: Text.ElideMiddle
                    ToolTip.visible: fileHover.hovered && truncated
                    ToolTip.text: text
                    ToolTip.delay: 500
                    HoverHandler { id: fileHover }
                }
                Text {
                    objectName: "pluginFlyoutStatus"
                    visible: !job.modelData.file && text !== ""
                    width: parent.width
                    text: job.modelData.status || ""
                    color: theme.muted
                    font.pixelSize: 11
                    wrapMode: Text.Wrap
                }
                Row {
                    visible: !!job.modelData.file
                    width: parent.width
                    spacing: 12
                    Text {
                        objectName: "pluginFlyoutFileCount"
                        width: parent.width - percent.implicitWidth - parent.spacing
                        text: job.modelData.fileCount || ""
                        color: theme.muted
                        font.pixelSize: 11
                        elide: Text.ElideRight
                    }
                    Text {
                        id: percent
                        objectName: "pluginFlyoutPercent"
                        text: job.modelData.filePercent || ""
                        color: theme.muted
                        font.pixelSize: 11
                    }
                }
                ProgressLine {
                    objectName: "pluginFlyoutProgress"
                    width: parent.width
                    value: job.modelData.fileProgress || 0
                    busy: !!job.modelData.busy
                }
                Row {
                    visible: !!job.modelData.elapsed
                    width: parent.width
                    spacing: 12
                    Text {
                        objectName: "pluginFlyoutElapsed"
                        width: parent.width - left.implicitWidth - parent.spacing
                        text: job.modelData.elapsed || ""
                        color: theme.muted
                        font.pixelSize: 11
                        elide: Text.ElideRight
                    }
                    Text {
                        id: left
                        objectName: "pluginFlyoutLeft"
                        text: job.modelData.left || ""
                        color: job.modelData.paused ? theme.orange : theme.muted
                        font.pixelSize: 11
                    }
                }
                Text {
                    objectName: "pluginFlyoutFps"
                    visible: text !== ""
                    text: job.modelData.fps || ""
                    color: theme.muted
                    font.pixelSize: 11
                }
            }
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
