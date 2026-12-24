import QtQuick
import QtQuick.Layouts

// The host draws this over every plugin window to show transcoder.showMessage(): a short note at the bottom, with a
// dot in its status colour, that fades away on its own. The main window shows its own notes with it too.
// A plugin with a footer bar sets `messageInset` on its root item to that bar's height, so the note floats above it.
Rectangle {
    id: toast
    objectName: "pluginMessage"
    property var message: typeof transcoder !== "undefined" && transcoder ? transcoder.state.message || ({}) : ({}) // qmllint disable unqualified
    property int serial: 0
    z: 100000
    anchors.horizontalCenter: parent ? parent.horizontalCenter : undefined
    anchors.bottom: parent ? parent.bottom : undefined
    anchors.bottomMargin: 18 + (parent && typeof parent.messageInset === "number" ? Math.max(0, parent.messageInset) : 0)
    width: Math.min(row.implicitWidth + 28, (parent ? parent.width : 480) - 40)
    height: row.implicitHeight + 18
    radius: 10 * theme.corner
    color: theme.raised
    border.color: theme.border
    opacity: 0
    visible: opacity > 0
    Accessible.role: Accessible.AlertMessage
    Accessible.name: message.text || ""
    Behavior on opacity { NumberAnimation { duration: 180 } }

    onMessageChanged: {
        if (!message.serial || message.serial === serial)
            return
        serial = message.serial
        opacity = message.text ? 1 : 0
        hide.interval = Math.max(1500, message.milliseconds || 4000)
        hide.restart()
    }
    Timer {
        id: hide
        onTriggered: toast.opacity = 0
    }
    MouseArea {
        anchors.fill: parent
        onClicked: toast.opacity = 0
    }
    RowLayout {
        id: row
        anchors.centerIn: parent
        width: parent.width - 28
        spacing: 9
        StatusDot { level: toast.message.level || "info" }
        Text {
            Layout.fillWidth: true
            text: toast.message.text || ""
            color: theme.text
            font.pixelSize: 12
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
        }
    }
}
