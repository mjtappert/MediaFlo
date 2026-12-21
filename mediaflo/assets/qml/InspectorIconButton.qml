import QtQuick
import QtQuick.Controls

// A small square button showing one glyph, for actions such as Reset. `shown: false` fades it out.
Rectangle {
    id: root
    property string glyph: ""
    property string tip: ""
    property bool shown: true
    signal clicked()
    implicitWidth: 28
    implicitHeight: 28
    radius: 7 * theme.corner
    color: mouse.containsMouse && root.enabled ? theme.raised : "transparent"
    opacity: !shown ? 0 : enabled ? 1 : 0.4
    Behavior on opacity { NumberAnimation { duration: 120 } }
    Accessible.role: Accessible.Button
    Accessible.name: tip
    Text {
        anchors.centerIn: parent
        text: root.glyph
        color: mouse.containsMouse && root.enabled ? theme.text : theme.muted
        font.pixelSize: 15
    }
    MouseArea {
        id: mouse
        anchors.fill: parent
        enabled: root.enabled && root.shown
        hoverEnabled: true
        cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: root.clicked()
    }
    ToolTip.visible: mouse.containsMouse && root.shown && root.tip !== ""
    ToolTip.text: root.tip
    ToolTip.delay: 500
}
