import QtQuick
import QtQuick.Controls

// An on/off switch with its label, as MediaFlo draws them.
Switch {
    id: toggle
    implicitHeight: 26
    padding: 0
    spacing: 9
    opacity: enabled ? 1 : 0.48
    indicator: Rectangle {
        width: 38
        height: 22
        y: (toggle.height - height) / 2
        radius: theme.corner > 0 ? 11 : 2
        color: toggle.checked ? theme.accent : theme.border
        border.width: toggle.visualFocus ? 1 : 0
        border.color: theme.text
        Behavior on color { ColorAnimation { duration: 140 } }
        Rectangle {
            width: 18
            height: 18
            x: toggle.checked ? parent.width - width - 2 : 2
            y: 2
            radius: theme.corner > 0 ? 9 : 2
            color: "white"
            Behavior on x { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
        }
    }
    contentItem: Text {
        leftPadding: toggle.indicator.width + toggle.spacing
        text: toggle.text
        color: theme.text
        font.pixelSize: 12
        verticalAlignment: Text.AlignVCenter
        wrapMode: Text.WordWrap
    }
}
