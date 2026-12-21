import QtQuick
import QtQuick.Controls

// The artwork chooser: a grid of thumbnails on the left and the selected image, at full resolution, on the right.
// Python fills `tiles` (path, size, language, thumb) and sets currentIndex, previewSource, and previewText.
Item {
    id: root
    signal picked(int index)
    signal activated(int index)
    property alias currentIndex: grid.currentIndex
    property string previewSource: ""
    property string previewText: ""

    Rectangle {
        id: gridPanel
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
        width: parent.width * 0.6
        radius: 12 * theme.corner
        color: theme.panel
        border.color: theme.border

        GridView {
            id: grid
            objectName: "grid"
            anchors.fill: parent
            anchors.margins: 10
            clip: true
            focus: true
            model: tiles
            currentIndex: -1
            keyNavigationEnabled: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: MediaScrollBar { id: artworkBar }
            readonly property real tileWidth: width - artworkBar.implicitWidth
            cellWidth: Math.floor(tileWidth / Math.max(1, Math.floor(tileWidth / 172)))
            cellHeight: 236
            highlightFollowsCurrentItem: false
            onCurrentIndexChanged: if (currentIndex >= 0) root.picked(currentIndex)

            delegate: Item {
                id: cell
                required property int index
                required property string path
                required property string size
                required property string language
                required property string thumb
                readonly property bool current: GridView.isCurrentItem
                width: grid.cellWidth
                height: grid.cellHeight

                Rectangle {
                    id: card
                    anchors.fill: parent
                    anchors.margins: 6
                    radius: 10 * theme.corner
                    color: cell.current ? theme.selected : (mouse.containsMouse ? theme.raised : "transparent")
                    border.width: cell.current ? 2 : 0
                    border.color: theme.accent
                    scale: mouse.pressed ? 0.97 : (mouse.containsMouse && !cell.current ? 1.03 : 1)
                    Behavior on scale { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
                    Behavior on color { ColorAnimation { duration: 120 } }

                    Rectangle {
                        id: frame
                        anchors { top: parent.top; horizontalCenter: parent.horizontalCenter; topMargin: 8 }
                        width: parent.width - 16
                        height: 150
                        radius: 8 * theme.corner
                        color: theme.raised
                        clip: true

                        // A soft pulse while the thumbnail downloads.
                        Rectangle {
                            anchors.fill: parent
                            radius: 8 * theme.corner
                            color: theme.border
                            visible: thumbImage.status !== Image.Ready
                            SequentialAnimation on opacity {
                                running: thumbImage.status !== Image.Ready
                                loops: Animation.Infinite
                                NumberAnimation { from: 0.25; to: 0.6; duration: 700; easing.type: Easing.InOutSine }
                                NumberAnimation { from: 0.6; to: 0.25; duration: 700; easing.type: Easing.InOutSine }
                            }
                        }
                        Image {
                            id: thumbImage
                            anchors.fill: parent
                            source: cell.thumb
                            fillMode: Image.PreserveAspectFit
                            asynchronous: true
                            cache: false
                            smooth: true
                            mipmap: true
                            opacity: status === Image.Ready ? 1 : 0
                            Behavior on opacity { NumberAnimation { duration: 220 } }
                        }
                    }
                    Text {
                        id: sizeText
                        anchors { top: frame.bottom; topMargin: 8; horizontalCenter: parent.horizontalCenter }
                        width: parent.width - 12
                        horizontalAlignment: Text.AlignHCenter
                        text: cell.size
                        color: theme.text
                        font.weight: cell.current ? Font.DemiBold : Font.Normal
                        elide: Text.ElideRight
                    }
                    Rectangle {
                        anchors { top: sizeText.bottom; topMargin: 5; horizontalCenter: parent.horizontalCenter }
                        height: languageText.implicitHeight + 4
                        width: languageText.implicitWidth + 14
                        radius: theme.corner > 0 ? height / 2 : 2
                        color: cell.current ? theme.accent : theme.raised
                        Text {
                            id: languageText
                            anchors.centerIn: parent
                            text: cell.language
                            color: cell.current ? theme.accentText : theme.muted
                            font.pixelSize: 11
                        }
                    }
                    MouseArea {
                        id: mouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: { grid.forceActiveFocus(); grid.currentIndex = cell.index }
                        onDoubleClicked: root.activated(cell.index)
                    }
                }
            }
        }

        // A thin scroll indicator; the grid scrolls with the wheel, the keyboard, or by dragging.
        Rectangle {
            anchors.right: parent.right
            anchors.rightMargin: 3
            width: 4
            radius: 2
            color: theme.muted
            opacity: grid.moving ? 0.7 : 0.3
            visible: grid.visibleArea.heightRatio < 1
            y: 10 + grid.visibleArea.yPosition * (parent.height - 20)
            height: grid.visibleArea.heightRatio * (parent.height - 20)
            Behavior on opacity { NumberAnimation { duration: 200 } }
        }
    }

    Rectangle {
        id: previewPanel
        anchors { left: gridPanel.right; leftMargin: 16; right: parent.right; top: parent.top; bottom: parent.bottom }
        radius: 12 * theme.corner
        color: theme.panel
        border.color: theme.border

        Image {
            id: preview
            objectName: "preview"
            anchors.fill: parent
            anchors.margins: 16
            source: root.previewSource
            fillMode: Image.PreserveAspectFit
            asynchronous: true
            cache: false
            smooth: true
            mipmap: true
            readonly property bool shown: status === Image.Ready && root.previewSource !== ""
            opacity: shown ? 1 : 0
            scale: shown ? 1 : 0.96
            Behavior on opacity { NumberAnimation { duration: 260; easing.type: Easing.OutCubic } }
            Behavior on scale { NumberAnimation { duration: 260; easing.type: Easing.OutCubic } }
        }
        Text {
            anchors.centerIn: parent
            width: parent.width - 40
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            text: root.previewText
            color: theme.muted
            visible: !preview.shown
        }
    }
}
