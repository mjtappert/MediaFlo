import QtQuick
import QtQuick.Controls

// The results for one file in the match review: "Leave unchanged" first, then each result as a card with its poster,
// title, source, overview, and how closely it matches. Python fills `results` (title, detail, overview, level, pill,
// poster, leave) and sets currentIndex; picked(index) reports the user's choice.
Item {
    id: root
    signal picked(int index)
    property alias currentIndex: list.currentIndex

    Rectangle {
        anchors.fill: parent
        radius: 12 * theme.corner
        color: theme.panel
        border.color: theme.border
    }

    ListView {
        id: list
        objectName: "results"
        anchors.fill: parent
        anchors.margins: 8
        clip: true
        focus: true
        spacing: 4
        model: results
        currentIndex: -1
        keyNavigationEnabled: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: MediaScrollBar { id: resultsBar }
        highlightMoveDuration: 180
        highlightResizeDuration: 180
        onCurrentIndexChanged: if (currentIndex >= 0) root.picked(currentIndex)

        // The selection slides from card to card.
        highlight: Rectangle {
            radius: 10 * theme.corner
            color: theme.selected
            border.width: 2
            border.color: theme.accent
        }

        delegate: Item {
            id: card
            required property int index
            required property string title
            required property string detail
            required property string overview
            required property string level
            required property string pill
            required property string poster
            required property bool leave
            readonly property bool current: ListView.isCurrentItem
            width: list.width - resultsBar.implicitWidth - 4
            height: leave ? 56 : 92

            Rectangle {
                anchors.fill: parent
                radius: 10 * theme.corner
                color: mouse.containsMouse && !card.current ? theme.raised : "transparent"
                Behavior on color { ColorAnimation { duration: 120 } }
            }

            Rectangle {
                id: frame
                anchors { left: parent.left; leftMargin: 10; verticalCenter: parent.verticalCenter }
                width: card.leave ? 36 : 52
                height: card.leave ? 36 : 78
                radius: 6 * theme.corner
                color: theme.raised
                clip: true
                Text {
                    anchors.centerIn: parent
                    text: card.leave ? "—" : card.title.charAt(0).toUpperCase()
                    color: theme.muted
                    font.pixelSize: card.leave ? 16 : 22
                    font.weight: Font.Bold
                    visible: posterImage.status !== Image.Ready
                }
                Image {
                    id: posterImage
                    anchors.fill: parent
                    source: card.poster
                    fillMode: Image.PreserveAspectCrop
                    asynchronous: true
                    cache: false
                    smooth: true
                    mipmap: true
                    opacity: status === Image.Ready ? 1 : 0
                    Behavior on opacity { NumberAnimation { duration: 240 } }
                }
            }

            Column {
                anchors { left: frame.right; leftMargin: 12; right: pillBox.left; rightMargin: 10; verticalCenter: parent.verticalCenter }
                spacing: 3
                Text {
                    width: parent.width
                    text: card.title
                    color: theme.text
                    font.weight: card.leave ? Font.Normal : Font.DemiBold
                    elide: Text.ElideRight
                }
                Text {
                    width: parent.width
                    text: card.detail
                    color: theme.muted
                    font.pixelSize: 11
                    elide: Text.ElideRight
                }
                Text {
                    width: parent.width
                    text: card.overview
                    color: theme.muted
                    font.pixelSize: 11
                    wrapMode: Text.WordWrap
                    maximumLineCount: 2
                    elide: Text.ElideRight
                    visible: text !== ""
                }
            }

            Rectangle {
                id: pillBox
                anchors { right: parent.right; rightMargin: 12; verticalCenter: parent.verticalCenter }
                visible: card.pill !== ""
                width: visible ? pillText.implicitWidth + 22 : 0
                height: pillText.implicitHeight + 6
                radius: theme.corner > 0 ? height / 2 : 2
                color: Qt.rgba(theme[card.level || "muted"].r, theme[card.level || "muted"].g, theme[card.level || "muted"].b, 0.18)
                border.color: Qt.rgba(theme[card.level || "muted"].r, theme[card.level || "muted"].g, theme[card.level || "muted"].b, 0.55)
                Rectangle {
                    anchors { left: parent.left; leftMargin: 8; verticalCenter: parent.verticalCenter }
                    width: 5; height: 5; radius: 2.5
                    color: theme[card.level || "muted"]
                }
                Text {
                    id: pillText
                    anchors { left: parent.left; leftMargin: 16; verticalCenter: parent.verticalCenter }
                    text: card.pill
                    color: theme.text
                    font.pixelSize: 11
                    font.weight: Font.DemiBold
                }
            }

            MouseArea {
                id: mouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: { list.forceActiveFocus(); list.currentIndex = card.index }
            }
        }
    }

    Rectangle {
        anchors.right: parent.right
        anchors.rightMargin: 3
        width: 4
        radius: 2
        color: theme.muted
        opacity: list.moving ? 0.7 : 0.3
        visible: list.visibleArea.heightRatio < 1
        y: 10 + list.visibleArea.yPosition * (parent.height - 20)
        height: list.visibleArea.heightRatio * (parent.height - 20)
        Behavior on opacity { NumberAnimation { duration: 200 } }
    }
}
