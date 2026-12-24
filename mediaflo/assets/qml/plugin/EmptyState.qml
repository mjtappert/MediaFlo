import QtQuick
import QtQuick.Layouts
import ".."

// What a list or pane shows with nothing in it yet: an icon, a title, a one-line hint, and any buttons placed inside,
// centered in the space it fills. `busy` shows a moving bar instead of the icon while the contents load.
// `dropTarget` draws a dashed outline around it for a list that takes dropped files; while `dropping`, the outline
// lights up in `dropColor` and the title reads `dropTitle`. `linkText` adds a small link under the buttons, which
// emits `linkClicked`.
Item {
    id: empty
    property string iconName: ""
    property string title: ""
    property string hint: ""
    property bool busy: false
    property bool dropTarget: false
    property bool dropping: false
    property string dropTitle: ""
    property color dropColor: theme.accent
    property string linkText: ""
    signal linkClicked()
    default property alias actions: actionRow.data
    implicitWidth: column.implicitWidth
    implicitHeight: column.implicitHeight + 32
    Accessible.role: Accessible.StaticText
    Accessible.name: [title, hint].filter(Boolean).join(". ")

    Canvas {
        id: outline
        anchors.fill: parent
        visible: empty.dropTarget || empty.dropping
        opacity: empty.dropping ? 1 : 0.6
        property color stroke: empty.dropping ? empty.dropColor : theme.muted
        property real corner: 12 * theme.corner
        onStrokeChanged: requestPaint()
        onCornerChanged: requestPaint()
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        onVisibleChanged: requestPaint()
        onPaint: {
            const ctx = getContext("2d")
            ctx.reset()
            ctx.lineWidth = 2
            ctx.setLineDash([5, 4])
            ctx.strokeStyle = stroke
            ctx.beginPath()
            ctx.roundedRect(1, 1, width - 2, height - 2, corner, corner)
            if (empty.dropping) {
                ctx.fillStyle = Qt.rgba(stroke.r, stroke.g, stroke.b, 0.12)
                ctx.fill()
            }
            ctx.stroke()
        }
    }

    ColumnLayout {
        id: column
        anchors.centerIn: parent
        width: Math.min(parent.width - 48, 400)
        spacing: 8
        scale: empty.dropping ? 1.04 : 1
        Behavior on scale { NumberAnimation { duration: 180; easing.type: Easing.OutQuad } }
        Glyph {
            Layout.alignment: Qt.AlignHCenter
            visible: !empty.busy && drawing !== ""
            iconName: empty.dropping ? "add" : empty.iconName
            ink: empty.dropping ? empty.dropColor : theme.muted
            width: 32
            height: 32
        }
        MediaProgressBar {
            Layout.alignment: Qt.AlignHCenter
            Layout.preferredWidth: 140
            visible: empty.busy
            indeterminate: true
            Accessible.name: empty.title
        }
        Text {
            Layout.fillWidth: true
            visible: text !== ""
            text: empty.dropping && empty.dropTitle !== "" ? empty.dropTitle : empty.title
            horizontalAlignment: Text.AlignHCenter
            color: theme.text
            font.pixelSize: 16
            font.weight: Font.DemiBold
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
        }
        Text {
            Layout.fillWidth: true
            visible: empty.hint !== "" && !empty.dropping
            text: empty.hint
            horizontalAlignment: Text.AlignHCenter
            color: theme.muted
            font.pixelSize: 13
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
        }
        RowLayout {
            id: actionRow
            Layout.alignment: Qt.AlignHCenter
            Layout.topMargin: children.length ? 6 : 0
            visible: children.length > 0 && !empty.dropping
            spacing: 8
        }
        Text {
            id: link
            objectName: "emptyStateLink"
            Layout.fillWidth: true
            Layout.topMargin: 6
            visible: empty.linkText !== "" && !empty.dropping
            text: empty.linkText
            horizontalAlignment: Text.AlignHCenter
            color: theme.accent
            font.pixelSize: 13
            font.underline: linkMouse.containsMouse || activeFocus
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
            activeFocusOnTab: visible
            Accessible.role: Accessible.Link
            Accessible.name: text
            Accessible.onPressAction: empty.linkClicked()
            Keys.onReturnPressed: empty.linkClicked()
            Keys.onSpacePressed: empty.linkClicked()
            MouseArea {
                id: linkMouse
                anchors.centerIn: parent
                width: Math.min(parent.width, parent.contentWidth)
                height: parent.height
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: empty.linkClicked()
            }
        }
    }
}
