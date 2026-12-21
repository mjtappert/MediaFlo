import QtQuick

// A status badge: a dot and label on a faint wash of the level's colour. `level` names a theme colour.
Rectangle {
    property string label
    property string level: "muted"
    readonly property color tone: theme[level] !== undefined ? theme[level] : theme.muted
    implicitHeight: 24
    implicitWidth: pillText.implicitWidth + 33
    height: implicitHeight
    width: implicitWidth
    radius: theme.corner > 0 ? height / 2 : 2
    color: Qt.rgba(tone.r, tone.g, tone.b, 0.16)
    border.width: 1
    border.color: Qt.rgba(tone.r, tone.g, tone.b, 0.32)
    Behavior on color { ColorAnimation { duration: 180 } }
    Rectangle {
        x: 10; anchors.verticalCenter: parent.verticalCenter
        width: 7; height: 7; radius: 3.5
        color: parent.tone
    }
    Text {
        id: pillText
        x: 23; anchors.verticalCenter: parent.verticalCenter
        width: Math.max(0, parent.width - 33)
        elide: Text.ElideRight
        text: parent.label
        color: theme.text
        font.pixelSize: 12
        font.weight: Font.DemiBold
    }
}
