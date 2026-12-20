import QtQuick

// The logo, the name, and the step trail. `header.steps` gives each step's key, label, count, and state
// ("done", "current", or ""); clicking one calls header.activate(key).
Item {
    id: root
    implicitHeight: 44

    Row {
        id: brand
        anchors.verticalCenter: parent.verticalCenter
        spacing: 12
        Image {
            source: header.logo
            sourceSize: Qt.size(68, 68)
            width: 34; height: 34
            smooth: true
            anchors.verticalCenter: parent.verticalCenter
        }
        Text {
            text: header.title
            color: theme.text
            font.pixelSize: 24
            font.weight: Font.Bold
            font.letterSpacing: -0.3
            anchors.verticalCenter: parent.verticalCenter
        }
    }

    Row {
        objectName: "steps"
        anchors { left: brand.right; leftMargin: 30; verticalCenter: parent.verticalCenter }
        spacing: 6
        Repeater {
            model: header.steps
            delegate: Row {
                id: step
                required property var modelData
                required property int index
                readonly property bool current: modelData.state === "current"
                readonly property bool done: modelData.state === "done"
                spacing: 6

                Item {
                    width: circle.width + label.implicitWidth + 7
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
                        anchors { left: circle.right; leftMargin: 7; verticalCenter: parent.verticalCenter }
                        textFormat: Text.StyledText
                        text: step.modelData.label + (step.modelData.count > 0 && step.index > 0
                                                       ? "&nbsp;<font color='" + theme.muted + "'>· " + step.modelData.count + "</font>" : "")
                        font.pixelSize: 13
                        font.weight: step.current ? Font.DemiBold : Font.Normal
                        font.underline: click.containsMouse && click.enabled
                        color: step.current || (click.containsMouse && click.enabled) ? theme.text : theme.muted
                        Behavior on color { ColorAnimation { duration: 140 } }
                    }
                    MouseArea {
                        id: click
                        anchors.fill: parent
                        // A step with no files has nothing to show.
                        enabled: step.modelData.enabled
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: header.activate(step.modelData.key)
                    }
                }
                Text {
                    visible: step.index < header.steps.length - 1
                    text: "›"
                    anchors.verticalCenter: parent.verticalCenter
                    leftPadding: 4; rightPadding: 4
                    font.pixelSize: 16
                    color: theme.muted
                }
            }
        }
    }
}
