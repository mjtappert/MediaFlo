import QtQuick
import QtQuick.Layouts

ColumnLayout {
    id: root
    property int value: 0
    property int minimum: 0
    property int maximum: 999
    property string label: ""
    property string accessibleName: label
    property string suffix: ""
    signal accepted(int value)
    spacing: 4
    opacity: enabled ? 1 : 0.48

    function step(delta) {
        const next = (input.acceptableInput ? Number(input.text) : root.value) + delta
        if (next >= root.minimum && next <= root.maximum)
            commit(next)
    }

    function commit(next) {
        root.accepted(next)
        input.text = Qt.binding(() => String(root.value))
    }

    Text {
        visible: root.label !== ""
        text: root.label
        color: theme.muted
        font.pixelSize: 12
    }

    Rectangle {
        Layout.fillWidth: true
        implicitWidth: 112
        implicitHeight: 36
        radius: 8 * theme.corner
        color: theme.window
        border.width: input.activeFocus ? 1 : 0
        border.color: theme.accent

        RowLayout {
            anchors.fill: parent
            anchors.margins: 3
            spacing: 2

            StepButton { glyph: "−"; delta: -1 }
            TextInput {
                id: input
                objectName: "numberInput"
                Layout.fillWidth: true
                Layout.fillHeight: true
                text: String(root.value)
                color: theme.text
                font.pixelSize: 13
                horizontalAlignment: TextInput.AlignHCenter
                verticalAlignment: TextInput.AlignVCenter
                selectByMouse: true
                activeFocusOnTab: true
                clip: true
                Accessible.name: root.accessibleName
                validator: IntValidator { bottom: root.minimum; top: root.maximum }
                onEditingFinished: {
                    if (acceptableInput)
                        root.commit(Number(text))
                    else
                        text = Qt.binding(() => String(root.value))
                }
                Keys.onUpPressed: root.step(1)
                Keys.onDownPressed: root.step(-1)
            }
            Text {
                visible: root.suffix !== ""
                text: root.suffix
                color: theme.muted
                font.pixelSize: 11
            }
            StepButton { glyph: "+"; delta: 1 }
        }
    }

    component StepButton: Rectangle {
        required property string glyph
        required property int delta
        readonly property int current: input.acceptableInput ? Number(input.text) : root.value
        Layout.preferredWidth: 28
        Layout.fillHeight: true
        enabled: current + delta >= root.minimum && current + delta <= root.maximum
        radius: 5 * theme.corner
        color: pointer.containsMouse && enabled ? theme.raised : "transparent"
        Text {
            anchors.centerIn: parent
            text: parent.glyph
            color: parent.enabled ? theme.text : theme.muted
            opacity: parent.enabled ? 1 : 0.5
            font.pixelSize: 16
        }
        MouseArea {
            id: pointer
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: root.step(parent.delta)
        }
    }
}
