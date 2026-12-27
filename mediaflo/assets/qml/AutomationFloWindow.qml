import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "plugin"

// AutomationFlo's own window: what it is, a key to its arrows, the window size button, and the schematic.
Rectangle {
    id: root
    objectName: "automationFloWindow"
    color: theme.window
    readonly property var flow: dialog.state.flow || ({ nodes: [], edges: [], lanes: [] })

    // One entry in the key: a short line as an arrow draws it, and what it means.
    component Key: RowLayout {
        property string label: ""
        property color tint: theme.accent
        property bool dashed: false
        spacing: 6
        Canvas {
            implicitWidth: 26
            implicitHeight: 10
            onPaint: {
                const g = getContext("2d")
                g.clearRect(0, 0, width, height)
                g.strokeStyle = parent.tint
                g.lineWidth = 2
                g.setLineDash(parent.dashed ? [4, 3] : [])
                g.beginPath(); g.moveTo(0, 5); g.lineTo(26, 5); g.stroke()
            }
        }
        Text { text: parent.label; color: theme.muted; font.pixelSize: 11 }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 18
        spacing: 12

        RowLayout {
            Layout.fillWidth: true
            spacing: 12
            Image {
                source: words.logo
                sourceSize: Qt.size(56, 56)
                Layout.preferredWidth: 28
                Layout.preferredHeight: 28
                Accessible.ignored: true
            }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 1
                Text {
                    text: words.title
                    color: theme.text
                    font.pixelSize: 20
                    font.weight: Font.Bold
                    Accessible.role: Accessible.Heading
                    Accessible.name: text
                }
                Text {
                    Layout.fillWidth: true
                    text: words.summary + "  ·  " + (root.flow.summary || "")
                    color: (root.flow.problems || 0) > 0 ? theme.orange : theme.muted
                    font.pixelSize: 12
                    elide: Text.ElideRight
                }
            }
            Key { label: words.automatic; tint: theme.accent }
            Key { label: words.byHand; tint: theme.muted; dashed: true }
            Key { label: words.metadata; tint: theme.rename; dashed: true }
            Key { label: words.problem; tint: theme.orange }
            FormSwitch {
                objectName: "automationFloSimplify"
                text: words.simplify
                checked: dialog.state.simplify === true
                onToggled: dialog.setSimplify(checked)
                ToolTip.visible: hovered
                ToolTip.text: words.simplifyTip
                ToolTip.delay: 400
            }
            ActionButton {
                objectName: "automationFloHelp"
                iconName: "question"
                tip: words.help
                primary: dialog.state.helpShown === true
                onClicked: dialog.showHelp()
            }
            WindowSizeButton { tip: words.windowSize }
        }

        // The first time it opens, and when asked for again: how to read it.
        Rectangle {
            objectName: "automationFloHelpCard"
            Layout.fillWidth: true
            visible: dialog.state.helpShown === true
            implicitHeight: helpRow.implicitHeight + 24
            radius: 10 * theme.corner
            color: Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.1)
            border.color: Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.35)
            RowLayout {
                id: helpRow
                anchors.fill: parent
                anchors.margins: 12
                spacing: 12
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 3
                    Text { text: words.helpTitle; color: theme.text; font.pixelSize: 13; font.weight: Font.DemiBold }
                    Text { Layout.fillWidth: true; text: words.helpText; color: theme.muted; font.pixelSize: 12; wrapMode: Text.WordWrap }
                }
                ActionButton { objectName: "automationFloGotIt"; text: words.gotIt; onClicked: dialog.dismissHelp() }
            }
        }

        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true
            AutomationFlo {
                anchors.fill: parent
                flow: root.flow
                controller: dialog
                labels: words
            }
            Text {
                anchors { right: parent.right; bottom: parent.bottom; margins: 12 }
                visible: !!root.flow.hiddenText
                text: root.flow.hiddenText || ""
                color: theme.muted
                font.pixelSize: 11
            }
            // Next to nothing set up yet: what would fill it in, and the way to each.
            Rectangle {
                objectName: "automationFloEmpty"
                visible: root.flow.empty === true
                anchors.horizontalCenter: parent.horizontalCenter
                anchors.bottom: parent.bottom
                anchors.bottomMargin: 18
                width: Math.min(parent.width - 40, 560)
                implicitHeight: emptyColumn.implicitHeight + 28
                radius: 12 * theme.corner
                color: theme.raised
                border.color: theme.border
                ColumnLayout {
                    id: emptyColumn
                    anchors.fill: parent
                    anchors.margins: 14
                    spacing: 6
                    Text { text: words.emptyTitle; color: theme.text; font.pixelSize: 14; font.weight: Font.DemiBold }
                    Text { Layout.fillWidth: true; text: words.emptyText; color: theme.muted; font.pixelSize: 12; wrapMode: Text.WordWrap }
                    RowLayout {
                        spacing: 8
                        ActionButton { objectName: "automationFloSetUpAutomation"; text: words.setUpAutomation; iconName: "folder"; primary: true
                                       onClicked: dialog.openFlowSettings("automation") }
                        ActionButton { objectName: "automationFloAddPlugins"; text: words.addPlugins; iconName: "add"
                                       onClicked: dialog.openFlowSettings("plugins") }
                    }
                }
            }
        }
    }
}
