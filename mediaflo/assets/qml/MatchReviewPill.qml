import QtQuick

// A small rounded label with a coloured dot, for how closely a match fits.
Rectangle {
    property string label
    property string level: "muted"
    readonly property color tone: theme[level] !== undefined ? theme[level] : theme.muted
    implicitWidth: pillText.implicitWidth + 30
    implicitHeight: 22
    radius: theme.corner > 0 ? height / 2 : 2
    color: Qt.rgba(tone.r, tone.g, tone.b, 0.16)
    border.width: 1
    border.color: Qt.rgba(tone.r, tone.g, tone.b, 0.4)
    Rectangle {
        x: 10; anchors.verticalCenter: parent.verticalCenter
        width: 6; height: 6; radius: 3
        color: parent.tone
    }
    Text {
        id: pillText
        x: 21; anchors.verticalCenter: parent.verticalCenter
        width: Math.max(0, parent.width - 30)
        elide: Text.ElideRight
        text: parent.label
        textFormat: Text.PlainText
        color: theme.text
        font.pixelSize: 12
        font.weight: Font.DemiBold
    }
}
