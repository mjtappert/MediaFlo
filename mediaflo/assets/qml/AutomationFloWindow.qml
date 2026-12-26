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
            WindowSizeButton { tip: words.windowSize }
        }

        AutomationFlo {
            Layout.fillWidth: true
            Layout.fillHeight: true
            flow: root.flow
            controller: dialog
            labels: words
        }
    }
}
