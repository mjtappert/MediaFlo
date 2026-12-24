import QtQuick

// A small dot in a status colour: good, warning, bad, info, remote, or muted. `pulse` breathes it while work runs.
Rectangle {
    id: dot
    property string level: "muted"
    property bool pulse: false
    readonly property color tone: theme[level] !== undefined ? theme[level] : theme.muted
    implicitWidth: 8
    implicitHeight: 8
    width: implicitWidth
    height: implicitHeight
    radius: width / 2
    color: tone
    Accessible.ignored: true
    Behavior on color { ColorAnimation { duration: 180 } }
    SequentialAnimation on opacity {
        running: dot.pulse && dot.visible
        loops: Animation.Infinite
        onRunningChanged: if (!running) dot.opacity = 1
        NumberAnimation { to: 0.35; duration: 700; easing.type: Easing.InOutSine }
        NumberAnimation { to: 1; duration: 700; easing.type: Easing.InOutSine }
    }
}
