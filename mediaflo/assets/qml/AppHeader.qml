import QtQuick
import QtQuick.Controls

// The logo, the name, and the step trail. `stepTrail.steps` gives each step's key, label, count, and state
// ("done", "current", or ""); clicking one calls stepTrail.activate(key).
Item {
    id: root
    implicitHeight: 44

    // Each step is its circle and label, then a separator; when they will not all fit, only the current step keeps
    // its label, and when even that is too wide the name goes too, leaving the logo.
    function trailWidth(labels) {
        var width = 0
        for (var i = 0; i < stepTrail.steps.length; ++i) {
            var step = stepTrail.steps[i]
            width += 20 + (labels || step.state === "current" ? 7 + step.labelWidth : 0)
            if (i < stepTrail.steps.length - 1)
                width += 6 + separatorWidth + 6
        }
        return width
    }
    readonly property real separatorWidth: 14
    readonly property real compactWidth: logo.width + 18 + trailWidth(false)
    readonly property bool compact: width < logo.width + 12 + title.implicitWidth + 30 + trailWidth(true)
    readonly property bool tight: compact && width < logo.width + 12 + title.implicitWidth + 30 + trailWidth(false)

    Row {
        id: brand
        anchors.verticalCenter: parent.verticalCenter
        spacing: 12
        Image {
            id: logo
            source: stepTrail.logo
            sourceSize: Qt.size(68, 68)
            width: 34; height: 34
            smooth: true
            anchors.verticalCenter: parent.verticalCenter
        }
        Column {
            visible: !root.tight
            anchors.verticalCenter: parent.verticalCenter

            Text {
                id: title
                text: stepTrail.title
                color: theme.text
                font.pixelSize: 24
                font.weight: Font.Bold
                font.letterSpacing: -0.3
            }

            Text {
                objectName: "appTagline"
                visible: root.width >= logo.width + 12 + Math.max(title.implicitWidth, implicitWidth) + 30
                         + root.trailWidth(!root.compact)
                text: stepTrail.tagline
                color: theme.muted
                font.pixelSize: 12
            }
        }
    }

    Row {
        objectName: "steps"
        anchors { left: brand.right; leftMargin: root.tight ? 18 : 30; verticalCenter: parent.verticalCenter }
        spacing: 6
        Repeater {
            model: stepTrail.steps
            delegate: Row {
                id: step
                required property var modelData
                required property int index
                readonly property bool current: modelData.state === "current"
                readonly property bool done: modelData.state === "done"
                readonly property bool labelled: !root.compact || current
                spacing: 6

                Item {
                    width: circle.width + (step.labelled ? label.implicitWidth + 7 : 0)
                    height: 28
                    Rectangle {
                        id: circle
                        width: 20; height: 20; radius: 10
                        anchors.verticalCenter: parent.verticalCenter
                        color: step.current ? theme.accent
                                            : (step.done ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.22) : "transparent")
                        border.width: step.current || step.done ? 0 : 1
                        border.color: theme.muted
                        scale: click.pressed ? 0.9 : 1
                        Behavior on color { ColorAnimation { duration: 220 } }
                        Behavior on scale { NumberAnimation { duration: 90 } }
                        Text {
                            // Moved so the digit's ink, not its line of text, is centred in the circle.
                            anchors.centerIn: parent
                            anchors.horizontalCenterOffset: step.modelData.nudge[0]
                            anchors.verticalCenterOffset: step.modelData.nudge[1]
                            text: step.index + 1
                            font.pixelSize: 11
                            font.weight: Font.Bold
                            color: step.current ? theme.accentText : (step.done ? theme.accent : theme.muted)
                        }
                    }
                    Text {
                        id: label
                        visible: step.labelled
                        anchors { left: circle.right; leftMargin: 7; verticalCenter: parent.verticalCenter }
                        textFormat: Text.StyledText
                        text: step.modelData.label + (step.modelData.count > 0 && step.index > 0
                                                       ? "&nbsp;<font color='" + theme.muted + "'>· " + step.modelData.count + "</font>" : "")
                        font.pixelSize: 13
                        font.weight: step.current ? Font.DemiBold : Font.Normal
                        font.underline: click.hovered && click.enabled
                        color: step.current || (click.hovered && click.enabled) ? theme.text : theme.muted
                        Behavior on color { ColorAnimation { duration: 140 } }
                    }
                    Button {
                        id: click
                        anchors.fill: parent
                        enabled: step.modelData.enabled
                        text: ""
                        padding: 0
                        hoverEnabled: true
                        focusPolicy: Qt.TabFocus
                        objectName: "headerStep_" + step.modelData.key
                        Accessible.name: (step.index + 1) + ". " + step.modelData.label
                                      + (step.modelData.count > 0 && step.index > 0 ? ", " + step.modelData.count : "")
                        Accessible.description: step.modelData.accessibleDescription
                        background: Item {}
                        onClicked: stepTrail.activate(step.modelData.key)
                    }
                }
                Text {
                    visible: step.index < stepTrail.steps.length - 1
                    text: "›"
                    anchors.verticalCenter: parent.verticalCenter
                    width: root.separatorWidth
                    horizontalAlignment: Text.AlignHCenter
                    font.pixelSize: 16
                    color: theme.muted
                }
            }
        }
    }
}
